"""Frame-accurate export of the native layered timeline.

All clip in/out points are integers in the project clock. An export window
uses that same clock, including its phase relative to 48 kHz audio.
Only named audio items may supply samples, never the video decoder.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import render_engine, layer_motion
from .media import run

SR = 48000


def _rate(fps):
    if type(fps) not in (int, float) or not 1 <= fps <= 240:
        raise ValueError('无效的工程帧率')
    return Fraction(fps).limit_denominator(100000)


@lru_cache(maxsize=48)
def _font(size):
    fonts = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
    for name in ('HarmonyOS_Sans_SC_Bold.ttf', 'msyhbd.ttc', 'simhei.ttf',
                 '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc', 'DejaVuSans-Bold.ttf'):
        try:
            return ImageFont.truetype(str(fonts / name) if name != 'DejaVuSans-Bold.ttf' else name, size)
        except OSError:
            pass
    raise ValueError('未找到可用的字幕字体')


def _colors(item, font, image, x, y, caption):
    text = item['text']
    size = font.size
    stroke = max(1, round(size * .09)) if caption else 0
    # One baseline for the complete string, even when a word has its own color.
    bounds = font.getbbox(text, anchor='lm')
    y -= round((bounds[3] + bounds[1]) / 2)
    if caption:
        # Keep the shadow local to the text, even on a 4K canvas.
        pad = max(2, round(size*.4))
        shadow = Image.new('RGBA', (bounds[2]-bounds[0]+pad*2, bounds[3]-bounds[1]+pad*2))
        ImageDraw.Draw(shadow).text((pad-bounds[0],pad-bounds[1]), text,
                                    font=font, fill=(0,0,0,160), anchor='lm', stroke_width=stroke)
        image.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(size*.06)),
                              (x+bounds[0]-pad, y+bounds[1]-pad+round(size*.07)))
    draw = ImageDraw.Draw(image)
    draw.text((x, y), text, font=font, fill=item['color'], anchor='lm',
              stroke_width=stroke, stroke_fill='#080f12')
    focus = [s for s in item.get('focus', []) if s and s in text]
    if focus:
        # Highlight the union of matches, including repeated and overlapping words.
        marks = ''.join('1' if any(word in text[max(0,i-len(word)+1):i+len(word)]
                                 for word in focus) else '0' for i in range(len(text)))
        for match in re.finditer('1+', marks):
            left = x + font.getlength(text[:match.start()])
            draw.text((left, y), text[match.start():match.end()],
                      font=font, fill=item['accent'], anchor='lm')


def _draw(image, item):
    w, h = image.size
    x, y = round(item['x']), round(item['y'])
    size = max(1, round(item['size']))
    if item['kind'] == 'ring':
        rw, rh = round(item['w']), round(item['h'])
        # Supersample smaller rings; bound temporary storage for large canvases.
        scale = 2 if rw*rh <= 3_000_000 else 1
        a, b = round(x-rw/2), round(y-rh/2)
        ring = Image.new('RGBA', (rw*scale, rh*scale))
        p = ImageDraw.Draw(ring)
        p.ellipse((0, 0, rw*scale-1, rh*scale-1), outline=item['color'], width=scale*size)
        if scale > 1:
            ring = ring.resize((rw,rh), Image.Resampling.LANCZOS)
        image.alpha_composite(ring, (a,b))
        return
    caption = item['kind'] == 'caption'
    text = item['text']
    if not text:
        return
    font = _font(size)
    tw = font.getlength(text)
    pad_x, pad_y = max(1, round(24*h/1080)), max(1, round(14*h/1080))
    max_width = .94*w - (0 if caption else 2*pad_x)
    if tw > max_width:
        size = max(1, int(size*max_width/tw))
        font = _font(size)
        tw = font.getlength(text)
    if not caption:
        width, height = math.ceil(tw)+pad_x*2, size+pad_y*2
        card = Image.new('RGBA', (width, height))
        draw = ImageDraw.Draw(card)
        r = max(1, round(16*h/1080))
        stripe = max(1, round(6*h/1080))
        draw.rounded_rectangle((0, 0, width-1, height-1), radius=r, fill=item.get('background','#0B171E')+'E8')
        edge = Image.new('RGBA', card.size, item['accent'])
        mask = card.getchannel('A').point(lambda a: 255 if a else 0)
        mask.paste(0, (stripe,0,width,height))
        card.paste(edge,(0,0),mask)
        image.alpha_composite(card, (round(x-width/2), round(y-height/2)))
    _colors(item, font, image, round(x-tw/2), y, caption)


def _graphics(rows, start, end, rate, size, folder):
    """One transparent PNG per visible change, not one per frame."""
    order = {'ring':0, 'label':1, 'caption':2}
    rows = sorted((x for x in rows if x['kind'] in order and not x.get('track') and not x.get('arcs') and not x.get('rotation') and
                   x['start'] < end and x['end'] > start), key=lambda x: order[x['kind']])
    if not rows:
        return None
    # Crop the usually empty top and bottom bands for subtitle-heavy UHD edits.
    w,h = size
    def radius(row):
        if row['kind']=='ring':
            return row['h']*.5 + 4
        return row['size']*1.5 + h*.04 + 8
    top = min(max(0, math.floor((x['y']-radius(x))/2)*2) for x in rows)
    bot = max(min(h, math.ceil((x['y']+radius(x))/2)*2) for x in rows)
    events = {start: [], end: []}
    for i, row in enumerate(rows):
        events.setdefault(max(start,row['start']), []).append((True, i))
        events.setdefault(min(end,row['end']), []).append((False, i))
    times = sorted(events)
    lines = ['ffconcat version 1.0']
    active = set()
    num, den = rate.numerator, rate.denominator
    for n, (a, b) in enumerate(zip(times, times[1:])):
        for show, i in events[a]:
            (active.add if show else active.discard)(i)
        name = f'sprite{n}.png'
        image = Image.new('RGBA', size)
        for i in sorted(active):
            _draw(image, rows[i])
        image.crop((0,top,w,bot)).save(folder/name, compress_level=1)
        # Round absolute boundaries, not every interval. The concat demuxer
        # internally uses microseconds and independent rounding would drift.
        micros = round((b-start)*1_000_000/rate) - round((a-start)*1_000_000/rate)
        lines.extend([f'file {name}', f'option framerate {num}/{den}', f'duration {micros/1e6:.6f}'])
    path = folder/'graphics.ffconcat'
    path.write_text('\n'.join(lines)+'\n', encoding='ascii')
    return path, top


def _mix(rows, files, start, end, rate, dst):
    """Mix on the absolute sample grid, so splitting a clip never moves a sample."""
    def sample(frame):
        return round(frame*SR/rate)
    first, last = sample(start), sample(end)
    clips = []
    for row in rows:
        if row['kind'] not in ('voice','music','fx'):
            continue
        begin, finish = sample(max(start,row['start'])), sample(min(end,row['end']))
        zero = sample(row['start']-row.get('offset',0))
        clips.append((begin, finish, zero, files[row['source']], 10**(row.get('gain',0)/20)))
    peak = 0.
    with sf.SoundFile(dst,'w',SR,2,subtype='PCM_24') as out:
        for pos in range(first,last,SR*3):
            limit = min(pos+SR*3,last)
            mixed = np.zeros((limit-pos,2),np.float64)
            for a,b,zero,path,gain in clips:
                lo,hi = max(pos,a),min(limit,b)
                if lo>=hi:
                    continue
                with sf.SoundFile(path) as audio:
                    if audio.samplerate!=SR or audio.channels not in (1,2):
                        raise ValueError('分轨需要 48 kHz 单声道或立体声 WAV')
                    offset = lo-zero
                    if offset<0 or hi-zero>len(audio)+1:
                        raise ValueError('分轨实际长度不足，请重新生成底片与分轨')
                    audio.seek(offset)
                    data = audio.read(hi-lo, dtype='float32', always_2d=True)
                # Rounding a whole clip and its absolute endpoints can differ
                # by one sample at a fractional frame rate. Leave it silent.
                mixed[lo-pos:lo-pos+len(data)] += data*gain
            if not np.isfinite(mixed).all():
                raise ValueError('分轨有无效音频采样')
            peak = max(peak,float(np.max(np.abs(mixed))))
            out.write(mixed.clip(-1, 1))
    return peak


def _video(rows, start, end):
    """Collapse adjacent pieces of one plate and explicitly fill cuts to black."""
    cursor = start
    spans = []
    for item in sorted((x for x in rows if x['kind']=='video'), key=lambda s:s['start']):
        a,b = max(start,item['start']), min(end,item['end'])
        if a < cursor:
            raise ValueError('主视频轨存在重叠镜头')
        if a>cursor:
            spans.append((None,0,cursor,a,()))
        src = item['source']
        offset = item.get('offset',0)+a-item['start']
        crop=tuple(item.get('crop') or ())
        if crop and (len(crop)!=4 or any(type(n) is not int or n<0 for n in crop) or min(crop[2:])<1):
            raise ValueError('原片裁切参数无效')
        if spans and spans[-1][4]==crop and spans[-1][0]==src and (spans[-1][1]+a-spans[-1][2])==offset:
            spans[-1] = (*spans[-1][:3],b,crop)
        else:
            spans.append((src,offset,a,b,crop))
        cursor=b
    if cursor<end:
        spans.append((None,0,cursor,end,()))
    return spans



def _input(args, path, info, offset, count, rate):
    """Return filter steps for the *same* source sample in full and range renders.

    At timeline index n the browser displays the last frame whose PTS <= n/fps.
    When rates differ, use an integral clock to avoid accumulating a 1-frame
    phase error after a trim or export cut.
    """
    clock = f'{rate.numerator}/{rate.denominator}'
    period = f'{rate.denominator}/{rate.numerator}'
    steps = []
    if info.get('kind') == 'image':
        args += ['-loop','1','-framerate',clock]
    else:
        native = Fraction(info['fps']).limit_denominator(100000) if info.get('fps') else rate
        if (native>=48 and info.get('width',0)>=1920 and
                render_engine.selected()['codec']=='h264_nvenc'):
            args += ['-hwaccel','cuda']
        if abs(native-rate) < .0001:
            native = rate
        ratio = rate/native
        src = int(offset/ratio)
        if src:
            # FFmpeg discards pre-roll samples for input -ss. Seek a quarter
            # frame early so a rounding step cannot discard the requested one.
            args += ['-ss',f'{(src-.25)/float(native):.9f}']
        if native != rate:
            # Represent both frame intervals exactly whenever possible.
            unit = Fraction(1,rate.numerator*ratio.denominator)
            source_step = ratio.numerator*rate.denominator
            phase = (src*ratio.numerator-offset*ratio.denominator)*rate.denominator
            if unit.denominator <= 2_147_483_647:
                steps += [f'settb=1/{unit.denominator}',f'setpts=N*{source_step}+({phase})']
            else:
                steps += ['settb=AVTB',f'setpts=floor((N*{source_step}+({phase}))*1000000/{unit.denominator})']
            steps += [f'fps={clock}:start_time=0:round=up']
    args += ['-threads','2','-i',path]
    return steps + [f'trim=end_frame={count}', 'setsar=1',f'settb={period}','setpts=N']


def _fit(meta,size):
    w,h=size
    if (meta.get('width'),meta.get('height'))==size:
        return []
    if meta.get('fit')=='contain':
        return [f'scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2:out_color_matrix=bt709',
                f'pad={w}:{h}:(ow-iw)/2:(oh-ih)/2']
    return [f'scale={w}:{h}:force_original_aspect_ratio=increase:force_divisible_by=2:out_color_matrix=bt709',
            f'crop={w}:{h}']


def _grade(row, first, last, depth=8):
    """CSS brightness, contrast, saturate composition in legal-range BT.709."""
    brightness = 1 + row['brightness']
    contrast, saturation = row['contrast'], row['saturation']
    factor = brightness*contrast
    chroma = factor*saturation
    shift = 109.5*(1-contrast)
    if factor==1 and shift==0 and chroma==1:
        return None
    begin, end = max(row['start'],first)-first, min(row['end'],last)-first
    scale = 1 << (depth-8)
    chroma_lut = f'clip((val-{128*scale})*{chroma}+{128*scale+.5},{16*scale},{240*scale})'
    luma_lut = f'clip((val-{16*scale})*{factor}+({shift*scale})+{16*scale+.5},{16*scale},{235*scale})'
    return (f"lutyuv=y='{luma_lut}':u='{chroma_lut}':v='{chroma_lut}'"
            f":enable='between(n,{begin},{end-1})'")


def _placed(args, row, files, metadata, a, b, first, rate, folder, size, number, depth=8):
    """Bind a local visual layer to its own source, transform and time interval."""
    alpha_fmt = "yuva420p10le" if depth==10 else "yuva420p"
    src = row.get('source')
    start = a - row['start']
    count = b - a
    d,n = rate.denominator,rate.numerator
    info = metadata.get(src,{})
    phase = b-row['start']
    ins, outs = row.get('fadeIn',0),row.get('fadeOut',0)
    length = row['end'] - row['start']
    # FFmpeg fade cannot start at a negative frame. Preserve partial-window
    # fades by applying their gain on the original clip clock.
    sliced = (0<start<ins or (outs and start>length-1-outs) or ins+outs>=length)
    if row['kind']=='ring' or row.get('panel') or row.get('keyframes') or row.get('track') or (sliced and (ins or outs)):
        path = folder/(f'motion{number}.mkv' if depth==10 else f'motion{number}.mov')
        at = layer_motion.render(row,a,b,size,rate,path,files.get(src),info,high=depth==10)
        if at is None:
            return None
        x,y = at
        steps = _input(args,path,{},0,count,rate)
    else:
        if row.get('opacity',1)==0:
            return None
        steps = _input(args,files[src],info,row.get('offset',0)+start,count,rate)
        width,height = max(1,round(row['w'])),max(1,round(row['h']))
        angle = math.radians(row.get('rotation',0))
        if angle or ins or outs or row.get('opacity',1)!=1:
            # rotate does not accept rgba64. If given that format, FFmpeg
            # silently negotiates 8-bit ARGB. Planar YUVA carries all 16 bits.
            if depth==10:
                steps += [f'scale={width}:{height}:flags=bicubic:out_color_matrix=bt709:out_range=tv',
                          'format=yuva444p16le']
            else:
                steps += [f'scale={width}:{height}:flags=bicubic','format=rgba']
            if angle:
                rw = math.ceil(abs(math.cos(angle))*width+abs(math.sin(angle))*height-1e-9)
                rh = math.ceil(abs(math.sin(angle))*width+abs(math.cos(angle))*height-1e-9)
                steps.append(f'rotate={angle}:ow={rw}:oh={rh}:c=none')
                width,height=rw,rh
            if row.get('opacity',1)!=1:
                steps.append(f"lutyuv=a=val*{row['opacity']}" if depth==10 else f"colorchannelmixer=aa={row['opacity']}")
            if ins and start==0:
                steps.append(f'fade=t=in:s=0:n={ins}:alpha=1')
            if outs and phase>length-1-outs:
                steps.append(f'fade=t=out:s={length-1-outs-start}:n={outs}:alpha=1')
        else:
            steps += [f'scale={width}:{height}:flags=bilinear:out_color_matrix=bt709',f'format={alpha_fmt}']
        x,y = round(row['x']-width/2),round(row['y']-height/2)
    steps += ['scale=out_color_matrix=bt709:flags=bilinear',f'format={alpha_fmt}','setsar=1',
              f'settb={d}/{n}',f'setpts=N+{a-first}']
    return steps,x,y


def _main10_args(codec, quality):
    q = render_engine.resolve_quality(quality)
    if codec=='hevc_nvenc':
        preset = ['-preset','p6','-cq',str(q-1),'-b:v','0']
        fmt='p010le'
    elif codec=='libx265':
        preset = ['-preset','fast','-crf',str(q),'-x265-params','pools=4:log-level=error:frame-threads=2']
        fmt='yuv420p10le'
    else:
        raise ValueError('无效的 10 位 HEVC 编码器')
    return ['-c:v',codec,*preset,'-profile:v','main10','-tag:v','hvc1','-pix_fmt',fmt]


def _main10_encoder(size):
    """Pin a tested HEVC encoder for all batches, including the final splice."""
    engine=render_engine.selected()
    choices=[]
    if engine['codec']=='h264_nvenc' and min(size)>=160:choices.append('hevc_nvenc')
    if engine['mode']!='nvenc':choices.append('libx265')
    for codec in choices:
        ok,_=render_engine.command(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i',
            f'color=black:s={size[0]}x{size[1]}:r=30,format=yuv420p10le','-frames:v','2',
            '-an',*_main10_args(codec,'high'),'-f','null','-'],30)
        if ok:return codec
    raise ValueError('10 位 HEVC 编码实测失败，请检查 FFmpeg 和显卡驱动或切换 CPU 编码')


def _picture(spans, rows, files, size, rate, folder, quality, joining=False, metadata=None, depth=8, codec=None):
    """Render one bounded batch. Main 10 keeps base and overlay filters at 10 bits."""
    pixel_fmt = 'yuv420p10le' if depth==10 else 'yuv420p'
    alpha_fmt = 'yuva420p10le' if depth==10 else 'yuva420p'
    overlay_fmt = 'yuv420p10' if depth==10 else 'yuv420'
    output_args = (_main10_args(codec,quality) if depth==10 else
                   [*render_engine.arguments(quality),'-pix_fmt','yuv420p'])
    folder.mkdir()
    metadata = metadata or {}
    first, last = spans[0][2], spans[-1][3]
    rows = [r for r in rows if r['start'] < last and r['end'] > first]
    n, d = rate.numerator, rate.denominator
    width, height = size
    args = ['ffmpeg','-nostdin','-xerror','-v','error','-filter_complex_threads','4']
    chains = []
    for index,(src,offset,a,b,crop) in enumerate(spans):
        if src is None:
            args += ['-f','lavfi','-i',f'color=black:s={width}x{height}:r={n}/{d}']
            steps = [f'trim=end_frame={b-a}']
        else:
            info = metadata.get(src,{})
            steps = _input(args,files[src],info,offset,b-a,rate)
            if crop:
                x,y,w,h = crop
                steps.append(f'crop={w}:{h}:{x}:{y}:exact=1')
                info = dict(info,width=w,height=h)
            fit = _fit(info,size)
            if depth==10:
                # Explicitly convert RGB, full-range or tagged 601 sources
                # even when no spatial resize is required.
                if not fit:fit = ['scale=out_color_matrix=bt709']
                fit[0] += ':out_range=tv'
            steps += fit
        steps += [f'format={pixel_fmt}','setsar=1',f'settb={d}/{n}','setpts=N']
        chains.append(f'[{index}:v:0]'+','.join(steps)+f'[c{index}]')
    parts = ''.join(f'[c{i}]' for i in range(len(spans)))
    grades = [_grade(r,first,last,depth) for r in rows if r['kind']=='grade']
    base = [f'concat=n={len(spans)}:v=1:a=0',f'settb={d}/{n}','setpts=N']
    chains.append(parts+','.join(base + [g for g in grades if g])+'[base]')
    target = 'base'
    number = len(spans)
    overlays = sorted((r for r in rows if r['kind']=='overlay'), key=lambda r:r.get('z',0))
    overlays += [r for r in rows if r['kind']=='ring' and (r.get('track') or r.get('arcs') or r.get('rotation'))]
    for row in overlays:
        a,b = max(first,row['start']),min(last,row['end'])
        result = _placed(args,row,files,metadata,a,b,first,rate,folder,size,number,depth)
        if result is None:
            continue
        steps,x,y = result
        chains.append(f'[{number}:v:0]'+','.join(steps)+f'[pip{number}]')
        chains.append(f'[{target}][pip{number}]overlay=x={x}:y={y}:alpha=straight:format={overlay_fmt}'
                      f":enable='between(n,{a-first},{b-first-1})'[comp{number}]")
        target = f'comp{number}'
        number += 1
    sprites = _graphics(rows,first,last,rate,size,folder)
    if sprites:
        location, top = sprites
        args += ['-f','concat','-safe','0','-threads','1','-i',location]
        chains += [f'[{number}:v:0]settb={d}/{n},scale=out_color_matrix=bt709,format={alpha_fmt}[sprites]',
                   f'[{target}][sprites]overlay=y={top}:alpha=straight:eof_action=repeat:repeatlast=1:format={overlay_fmt}[picture]']
        target='picture'
    if depth==10:
        # A mixed batch can contain untagged sources. Concat and overlay may
        # discard primaries/TRC even when the encoder output options are set.
        chains.append(f'[{target}]setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709[final10]')
        target='final10'
    # Keep long filter expressions out of the Win32 command line.
    graph = folder/'layers.ffgraph'
    expression = ';'.join(chains)
    graph_args = ['-filter_complex',expression]
    if len(expression)>12000:
        graph.write_text(expression,encoding='ascii')
        graph_args = ['-/filter_complex',graph]
    path = folder/'picture.mp4'
    # A last group two frames long has no B-frame reorder delay. Do not
    # splice it onto a different encoder delay, which skews DTS at the join.
    join_args = ['-bf', '0', '-video_track_timescale', str(n), '-movie_timescale', str(n)] if joining else []
    args += [*graph_args,'-an','-map',f'[{target}]',
             '-fps_mode','cfr','-r',f'{n}/{d}',*output_args,*join_args,
             '-color_range','tv','-color_primaries','bt709',
             '-color_trc','bt709','-colorspace','bt709',path]
    timeout=max(180,round((last-first)/rate*12))
    try:
        run(args,timeout=timeout)
    except ValueError:
        if '-hwaccel' not in args:
            raise
        # Driver support for NVENC does not imply NVDEC support for the
        # original camera stream. Retry only this newly created batch.
        while '-hwaccel' in args:
            at=args.index('-hwaccel')
            del args[at:at+2]
        args.insert(1,'-y')
        run(args,timeout=timeout)
    return path


def _batches(spans, rows):
    # A single long take can carry hundreds of timed stickers. Slice before
    # introducing too many independent decoders, preserving the source clock.
    stickers=sorted((r for r in rows if r['kind'] in ('overlay','ring')), key=lambda r:r['start'])
    group=[]
    for src,offset,start,end,crop in spans:
        pos=start
        while pos<end:
            first=group[0][2] if group else pos
            active=[r for r in stickers if r['start']<end and r['end']>first]
            edge=end
            if len(active)>12:
                cut=active[12]['start']
                if cut<=pos and group:
                    yield group
                    group=[]
                    continue
                if cut>pos:
                    edge=cut
                else:
                    edge=next((r['start'] for r in active if r['start']>pos),end)
            group.append((src,offset+pos-start,pos,edge,crop))
            pos=edge
            if pos<end or len(group)==8:
                yield group
                group=[]
    if group:
        yield group


def _mux(clips, audio, folder, count, size, rate, depth=8):
    movie = folder/'final.mp4'
    timeout = max(180, round(count/rate*3))
    if len(clips)==1:
        inputs=['-i',clips[0]]
    else:
        concat = folder/'pictures.ffconcat'
        concat.write_text('ffconcat version 1.0\n'+''.join(
            f'file {p.parent.name}/{p.name}\n' for p in clips),encoding='ascii')
        inputs=['-f','concat','-i',concat]
    run(['ffmpeg','-nostdin','-v','error','-xerror',*inputs,'-i',audio,
         '-map','0:v:0','-map','1:a:0','-map_metadata','-1','-c:v','copy',
         *(['-tag:v','hvc1'] if depth==10 else []),'-c:a','aac','-b:a','256k','-movflags','+faststart',movie],timeout=timeout)
    streams = json.loads(run(['ffprobe','-v','error','-count_frames','-show_entries',
        'stream=codec_type,width,height,nb_read_frames,duration,sample_rate,channels,avg_frame_rate,'
        'codec_name,profile,codec_tag_string,pix_fmt,color_range,color_space,color_transfer,color_primaries',
        '-of','json',movie],timeout=timeout))['streams']
    if len(streams)!=2:
        raise ValueError('分层导出声画轨数有误')
    video, sound = streams
    if depth==10:
        expected={'codec_name':'hevc','profile':'Main 10','codec_tag_string':'hvc1','pix_fmt':'yuv420p10le',
                  'color_range':'tv','color_space':'bt709','color_transfer':'bt709','color_primaries':'bt709'}
        if any(video.get(k)!=v for k,v in expected.items()):
            raise ValueError('成片编码信息未通过 HEVC Main 10 / BT.709 校验')
    if ((video.get('width'),video.get('height'))!=size or
            int(video.get('nb_read_frames',0))!=count or
            abs(float(Fraction(video['avg_frame_rate'])-rate))>.003 or
            abs(float(video.get('duration',0))-float(count/rate))>.5/float(rate)):
        raise ValueError('分层导出帧数、分辨率或时长不符，请检查底片')
    if (sound.get('channels')!=2 or int(sound.get('sample_rate',0))!=SR or
            abs(float(sound.get('duration',0))-float(count/rate))>.025):
        raise ValueError('分层导出音频长度或格式异常')
    return movie


@render_engine.render_session
def render(doc, sources, out, start=0, end=None, progress=None, depth=8, gpu=False):
    """Render [start,end) using only the host's trusted media map. Commit atomically."""
    if type(gpu)!=bool:raise ValueError('GPU 合成开关无效')
    if type(depth)!=int or depth not in (8,10):
        raise ValueError('导出位深只支持 8 或 10')
    frames = doc['frames']
    end = frames if end is None else end
    if type(start)!=int or type(end)!=int or not 0<=start<end<=frames:
        raise ValueError('导出范围必须是工程内的非空帧区间')
    rate = _rate(doc['fps'])
    size = doc['width'],doc['height']
    if any(type(x)!=int or x<=0 or x%2 for x in size):
        raise ValueError('画布宽高需为偶数')
    output = Path(out).resolve()
    rows = [x for x in doc['items'] if not x.get('hidden') and x['start']<end and x['end']>start]
    active = {r['source'] for r in rows if 'source' in r}
    files = {k:Path(v).resolve() for k,v in sources.items() if k in active}
    if output in files.values() or any(os.path.abspath(v)==str(output) for v in sources.values()):
        raise ValueError('导出不能覆盖源媒体或音频分轨')
    for item in rows:
        if item['kind'] not in ('video','overlay','voice','music','fx') or item.get('panel'):
            continue
        source = item['source']
        if source not in files or not files[source].is_file():
            raise ValueError('导出所需素材不在工程中')
        if type(item.get('offset',0))!=int or item.get('offset',0)<0:
            raise ValueError('素材入点必须是非负帧数')
        meta=doc.get('media',{}).get(source,{})
        if meta.get('kind')!='image' and meta.get('frames') and item.get('offset',0)+min(end,item['end'])-item['start']>meta['frames']:
            raise ValueError('素材入点或可用时长不足')
    notify = progress or (lambda progress:None)
    if depth==10:
        from .layer_depth import check_sdr_file
        for path in {files[r['source']] for r in rows if r['kind'] in ('video','overlay')
                     and not r.get('panel') and doc.get('media',{}).get(r['source'],{}).get('kind')!='image'}:
            check_sdr_file(path)
    codec = _main10_encoder(size) if depth==10 else render_engine.selected()['codec']
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='layer51-',dir=output.parent) as temp:
        folder=Path(temp)
        audio=folder/'mix.wav'
        notify(3)
        peak = _mix(rows, files, start,end,rate,audio)
        notify(10)
        spans=_video(rows,start,end)
        clips=[]
        stats={}
        pipeline='FFmpeg'
        if gpu:
            from . import layer_gpu
            composite=folder/'gl.mp4'
            try:
                stats=layer_gpu.composite(spans,rows,files,doc.get('media',{}),size,rate,
                                           composite,depth,codec,notify)
            except Exception as exc:
                from .core import Cancelled
                if isinstance(exc,Cancelled):raise
                # A cancelled export stays cancelled. Discard the incomplete track,
                # then restart with the same bit depth and source-frame mapping.
                notify(10)
                pipeline='FFmpeg · GPU 回退（'+type(exc).__name__+'）'
            else:
                clips.append(composite)
                pipeline='GPU · OpenGL 浮点合成'
        groups=[] if clips else list(_batches(spans,rows))
        for i,group in enumerate(groups):
            clips.append(_picture(group,rows,files,size,rate,folder/f'batch{i}', 'high', len(groups)>1, doc.get('media'), depth,codec))
            notify(10+int(76*(group[-1][3]-start)/(end-start)))
        movie = _mux(clips,audio,folder,end-start,size,rate,depth)
        notify(96)
        with movie.open('rb') as fp:
            digest=hashlib.file_digest(fp,'sha256').hexdigest()
        os.replace(movie,output)
    notify(100)
    return dict(frames=end-start, duration=float((end-start)/rate), sha256=digest,
                peak=peak, clipped=peak>1, encoder=codec, depth=depth,pipeline=pipeline,composition=stats)
