from __future__ import annotations
import hashlib,json,math,os,shutil,subprocess
from pathlib import Path
import cv2,numpy as np,soundfile as sf
from PIL import Image,ImageDraw,ImageFont
from .core import *
from .media import run,probe,validate_plan,srt_text,FLAGS
from .overlay_video import OverlayVideo
from .reference import style_settings
from . import editorial,runtime,render_engine,cinematic,color_grade,shot_stabilizer

FONT=Path('C:/Windows/Fonts/msyhbd.ttc')
ENCODERS=None
def encoder(quality=18):
    return render_engine.arguments(quality=quality,codec=ENCODERS)

def _encode_args(quality=18):
    try:
        return encoder(quality)
    except TypeError:
        return encoder()

def _motion_oversample_size(p,s,a):
    w,h=int(p['width']),int(p['height'])
    motion=s.get('motion') or {}
    if not isinstance(motion,dict) or motion.get('kind','none')=='none':
        return w,h
    amt=float(motion.get('amount',0.15))
    factor=min(1.35,1.0+max(0.0,amt))
    if a.get('kind')!='image':
        sw=int(a.get('width') or 0);sh=int(a.get('height') or 0)
        if sw>0 and sh>0:
            max_factor=min(sw/max(w,1),sh/max(h,1))
            factor=min(factor,max(1.0,max_factor))
    if factor<=1.01:
        return w,h
    cw=max(w,int(round(w*factor/2))*2)
    ch=max(h,int(round(h*factor/2))*2)
    return cw,ch

@render_engine.render_session
def scene_cache(p,s,task):
    a=next(a for a in p['assets'] if a['id']==s['asset_id'])
    fit=s.get('fit') or p.get('fit_mode','contain')
    speed=float(s.get('speed',1.0))
    zoom=float(s.get('zoom',1.0))
    grade=color_grade.resolve_effective_grade(p,s,a)
    has_grade=color_grade.has_color_transform(grade)
    sharpen=float(grade.get('sharpen',0.0))
    cw,ch=_motion_oversample_size(p,s,a)
    cache_enc=_encode_args('cache')
    key_spec={
        'v':2,'asset':fingerprint(a['path']),'in':s['source_in'],'frames':s['frames'],'fps':p['fps'],
        'w':cw,'h':ch,'grade_fp':color_grade.grade_fingerprint(grade) if (has_grade or sharpen>1e-3) else '',
        'denoise':s.get('denoise'),'stabilize':s.get('stabilize'),
        'exposure':s.get('exposure',0),'saturation':s.get('saturation',1),'encoding':cache_enc,
    }
    if fit!='contain':key_spec['fit']=fit
    stabilize = s.get('stabilize') and a['kind']=='video'
    if stabilize:key_spec['stab_engine']=shot_stabilizer.ENGINE
    if abs(speed-1.0)>1e-4:key_spec.update(speed=round(speed,4),retime_origin=1)
    if zoom>1.0001:key_spec['zoom']=round(zoom,4)
    key=hashlib.sha256(dump(key_spec).encode()).hexdigest()[:24]
    folder=project_dir(p['id'])/'cache'/key;folder.mkdir(parents=True,exist_ok=True);out=folder/'clip.mp4'
    if out.exists():return out
    vf=[]
    if a['kind']!='image' and abs(speed-1.0)>1e-4:vf.append(f'setpts=(PTS-STARTPTS)/{speed:.6f}')
    if has_grade:
        color_grade.build_cube_lut(grade,folder/'grade.cube',size=33)
        # Grade in 16-bit RGB space to eliminate 8-bit banding on 10-bit Log footage.
        vf.extend(['format=rgb48le','lut3d=file=grade.cube:interp=tetrahedral'])
    if s.get('denoise'):vf.append('hqdn3d=1.2:1.2:2:2')
    exposure=float(s.get('exposure',0));sat=float(s.get('saturation',1))
    if not -1<=exposure<=1 or not .1<=sat<=2:raise ValueError('调色参数超出允许范围')
    if exposure or sat!=1:vf.append(f'eq=brightness={exposure*.2}:saturation={sat}')
    sflags='lanczos+accurate_rnd+full_chroma_int'
    if fit=='cover':
        vf.extend([f'scale={cw}:{ch}:force_original_aspect_ratio=increase:flags={sflags}',f'crop={cw}:{ch}'])
    else:
        vf.extend([f'scale={cw}:{ch}:force_original_aspect_ratio=decrease:flags={sflags}',f'pad={cw}:{ch}:(ow-iw)/2:(oh-ih)/2'])
    if zoom>1.0001:
        zw=max(cw,int(round(cw*zoom/2))*2);zh=max(ch,int(round(ch*zoom/2))*2)
        vf.extend([f'scale={zw}:{zh}:flags={sflags}',f'crop={cw}:{ch}'])
    if sharpen>1e-3:
        amt=round(min(1.5,sharpen*1.15),3)
        vf.append(f'unsharp=5:5:{amt}:3:3:0.0')
    vf.extend([f'fps={p["fps"]}','setsar=1'])
    args=['ffmpeg','-v','error','-y']
    if a['kind']=='image':args+=['-loop','1']
    else:args+=['-ss',str(s['source_in'])]
    args+=['-i',a['path']]
    encoding=['-frames:v',str(s['frames']),'-an',*cache_enc,'-pix_fmt','yuv420p','-color_range','tv','-color_primaries','bt709','-color_trc','bt709','-colorspace','bt709',str(folder/'pending.mp4')]
    if stabilize:
        shot_stabilizer.render(args,vf,s['frames'],p['fps'],cw,ch,encoding,folder,task)
    else:
        args+=['-vf',','.join(vf),*encoding]
        task.check();proc=subprocess.Popen(args,cwd=folder,stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=FLAGS);task.process=proc
        try:_,err=proc.communicate(timeout=600)
        except subprocess.TimeoutExpired:proc.kill();proc.communicate();raise ValueError('镜头渲染超时')
        finally:task.process=None
        task.check()
        if proc.returncode:raise ValueError(err.decode('utf8',errors='replace')[-1200:])
    checked=json.loads(run(['ffprobe','-v','error','-select_streams','v:0','-count_frames','-show_entries','stream=nb_read_frames','-of','json',folder/'pending.mp4']))
    if int(checked.get('streams',[{}])[0].get('nb_read_frames',0))!=s['frames']:raise ValueError('镜头实际解码帧数不足，不使用定格补足')
    (folder/'pending.mp4').replace(out);return out
def pixelate(frame,quad,block):
    q=np.asarray(quad,np.float32);x0=max(0,int(np.floor(q[:,0].min())));y0=max(0,int(np.floor(q[:,1].min())));x1=min(frame.shape[1],int(np.ceil(q[:,0].max())));y1=min(frame.shape[0],int(np.ceil(q[:,1].max())))
    if x1<=x0 or y1<=y0:return frame
    roi=frame[y0:y1,x0:x1];small=cv2.resize(roi,(max(1,round((x1-x0)/block)),max(1,round((y1-y0)/block))),interpolation=cv2.INTER_AREA);m=cv2.resize(small,(x1-x0,y1-y0),interpolation=cv2.INTER_NEAREST)
    mask=np.zeros(frame.shape[:2],np.uint8);cv2.fillConvexPoly(mask,np.round(q).astype(np.int32),255)
    out=frame.copy();sub=out[y0:y1,x0:x1];sub[mask[y0:y1,x0:x1]>0]=m[mask[y0:y1,x0:x1]>0];return out

@render_engine.render_session
def editorial_scene_cache(p,s,task):
    """Bake supported overlays for Concat; original structured labels stay in JSON."""
    base=scene_cache(p,s,task)
    layers=editorial.label_layers(p,s)
    if not layers:return base
    key=hashlib.sha256(dump({'base':fingerprint(base),'labels':s.get('labels'),'title':s.get('title'),'profile':p.get('editing_profile'),'style':editorial.style_for(p),'engine':'type-v1','encoding':encoder()}).encode()).hexdigest()[:24]
    folder=project_dir(p['id'])/'cache'/key;folder.mkdir(exist_ok=True)
    output=folder/'typed.mp4'
    if output.exists():return output
    cap=cv2.VideoCapture(str(base));log=(folder/'render.log').open('wb')
    process=subprocess.Popen(['ffmpeg','-v','error','-y','-f','rawvideo','-pixel_format','rgb24','-video_size',f'{p["width"]}x{p["height"]}','-framerate',str(p['fps']),'-i','-','-an',*encoder(),'-pix_fmt','yuv420p','-color_primaries','bt709','-color_trc','bt709','-colorspace','bt709',str(folder/'pending.mp4')],stdin=subprocess.PIPE,stderr=log,creationflags=FLAGS)
    task.process=process
    try:
        style=editorial.style_for(p)
        for n in range(s['frames']):
            task.check();ok,bgr=cap.read()
            if not ok:raise ValueError('标识镜头帧数不足')
            im=Image.fromarray(cv2.cvtColor(bgr,cv2.COLOR_BGR2RGB));im=editorial.paint_labels(im,layers,n/p['fps'],style)
            process.stdin.write(im.tobytes())
        process.stdin.close()
        if process.wait()!=0:raise ValueError('标识镜头编码失败')
        (folder/'pending.mp4').replace(output)
    except Exception:
        process.kill();process.wait();raise
    finally:cap.release();log.close();task.process=None
    return output
def read_audio(path,target,task,duration=None):
    args=['ffmpeg','-v','error','-y','-i',path]
    if duration:args+=['-t',str(duration)]
    args+=['-ar','48000','-ac','2','-c:a','pcm_f32le',str(target)];run(args,task,600)
    return sf.read(target,dtype='float32')[0]
def _atempo_chain(speed):
    s=float(speed)
    if abs(s-1.0)<=1e-4:return []
    parts=[]
    while s>2.0:parts.append('atempo=2.0');s/=2.0
    while s<0.5:parts.append('atempo=0.5');s/=0.5
    parts.append(f'atempo={s:.6f}')
    return parts

def _clip_audio_stem(p,count,task,folder):
    stem=np.zeros((count,2),np.float32)
    assets={a['id']:a for a in p['assets']}
    cursor=0;fps=p['fps']
    for i,s in enumerate(p['scenes']):
        frames=s['frames']
        if s.get('audio_enabled'):
            a=assets.get(s.get('asset_id'))
            if a and a.get('kind')=='video' and a.get('has_audio'):
                lo=round(cursor/fps*48000);hi=min(count,round((cursor+frames)/fps*48000));need=hi-lo
                if need>0:
                    speed=float(s.get('speed',1.0));src_dur=(need/48000.0)*speed+0.08
                    target=folder/f'clip_audio_{i}.wav'
                    af=_atempo_chain(speed)
                    if a.get('audio_channels')==1:af=['pan=stereo|c0=c0|c1=c0',*af]
                    args=['ffmpeg','-v','error','-y','-ss',str(s.get('source_in',0)),'-i',a['path'],'-t',f'{src_dur:.4f}']
                    if af:args+=['-af',','.join(af)]
                    args+=['-ar','48000','-ac','2','-c:a','pcm_f32le',str(target)]
                    run(args,task,300)
                    samples,_=sf.read(target,dtype='float32',always_2d=True)
                    if len(samples)<need:samples=np.pad(samples,((0,need-len(samples)),(0,0)))
                    else:samples=samples[:need]
                    gain=10**(float(s.get('audio_gain_db',0.0))/20)
                    samples=samples*gain
                    fade=min(240,len(samples)//4)
                    if fade>0:
                        samples[:fade]*=np.linspace(0,1,fade,dtype=np.float32)[:,None]
                        samples[-fade:]*=np.linspace(1,0,fade,dtype=np.float32)[:,None]
                    stem[lo:hi]+=samples
        scene_dur=frames/fps
        for oi,ov in enumerate(s.get('overlays') or []):
            if not ov.get('audio_enabled'):continue
            oa=assets.get(ov.get('asset_id'))
            if not oa or oa.get('kind')!='video' or not oa.get('has_audio'):continue
            ov_s=max(0.0,float(ov.get('start',0.0)));ov_e=min(scene_dur,float(ov.get('end',scene_dur)))
            if ov_e<=ov_s:continue
            lo=round((cursor/fps+ov_s)*48000);hi=min(count,round((cursor/fps+ov_e)*48000));need=hi-lo
            if need<=0:continue
            target=folder/f'overlay_audio_{i}_{oi}.wav'
            af=['pan=stereo|c0=c0|c1=c0'] if oa.get('audio_channels')==1 else []
            args=['ffmpeg','-v','error','-y','-ss',str(ov.get('source_in',0.0)),'-i',oa['path'],'-t',f'{need/48000.0+0.05:.4f}']
            if af:args+=['-af',','.join(af)]
            args+=['-ar','48000','-ac','2','-c:a','pcm_f32le',str(target)]
            run(args,task,300)
            samples,_=sf.read(target,dtype='float32',always_2d=True)
            if len(samples)<need:samples=np.pad(samples,((0,need-len(samples)),(0,0)))
            else:samples=samples[:need]
            samples=samples*10**(float(ov.get('audio_gain_db',0.0))/20)
            fade=min(240,len(samples)//4)
            if fade>0:
                samples[:fade]*=np.linspace(0,1,fade,dtype=np.float32)[:,None]
                samples[-fade:]*=np.linspace(1,0,fade,dtype=np.float32)[:,None]
            stem[lo:hi]+=samples
        cursor+=frames
    return stem

def audio_mix(p,task,folder):
    count=int(sum(s['frames'] for s in p['scenes'])*48000//p['fps']);duration=count/48000
    from .narration import audio_path
    mode=p.get('audio_mode','narration')
    source=p.get('mix_path') if mode=='mixed' else (audio_path(p) if mode=='narration' else '')
    if source:
        raw=read_audio(source,folder/'source_audio.wav',task)
        ranges=p.get('audio_ranges') or [[0,len(raw)/48000]]
        if len(ranges)>1:
            chunks=[]
            for a,b in ranges:
                seg=raw[round(a*48000):round(b*48000)].copy()
                ef=min(240,len(seg)//4)
                if ef>0:
                    seg[:ef]*=np.linspace(0,1,ef,dtype=np.float32)[:,None]
                    seg[-ef:]*=np.linspace(1,0,ef,dtype=np.float32)[:,None]
                chunks.append(seg)
            voice=np.concatenate(chunks)
        else:
            voice=np.concatenate([raw[round(a*48000):round(b*48000)] for a,b in ranges])
        if len(voice)<count-4800:raise ValueError('口播音轨短于时间线，请重新对齐口播')
        voice=voice[:count]
        if len(voice)<count:voice=np.pad(voice,((0,count-len(voice)),(0,0)))
    else:voice=np.zeros((count,2),np.float32)
    if mode=='mixed':
        sf.write(folder/'mix.wav',voice,48000,subtype='PCM_24');return folder/'mix.wav'
    windows=[(round(x['start']*48000),round(x['end']*48000)) for x in p.get('listening',[])]
    for a,b in windows:voice[a:b]=0
    clip_stem=_clip_audio_stem(p,count,task,folder)
    for a,b in windows:clip_stem[a:b]=0
    speech_bus=voice+clip_stem
    mix=speech_bus.copy();music_stem=np.zeros_like(voice);sfx_stem=np.zeros_like(voice)
    from .sound_design import current_design,add_cues,sound_scenes
    design=current_design(p)
    if p.get('sound_design') and not design:raise ValueError('声音方案过期，请重新编排后混音')
    music_plan=(design or {}).get('music',{'mode':'selected'})
    if music_plan['mode']=='segments':
        assets={a['id']:a for a in p['assets']};music=np.zeros_like(voice)
        for i,item in enumerate(music_plan['segments']):
            lo=round(item['start']*48000);hi=min(count,round(item['end']*48000));target=folder/f'music_segment_{i}.wav'
            run(['ffmpeg','-v','error','-y','-ss',item['source_in'],'-i',assets[item['asset_id']]['path'],'-t',(hi-lo)/48000,'-ar','48000','-ac','2','-c:a','pcm_f32le',target],task,300)
            samples,_=sf.read(target,dtype='float32',always_2d=True)
            if len(samples)<hi-lo:raise ValueError('实际解码配乐不足，请调整选段')
            samples=samples[:hi-lo]*10**(item['gain_db']/20)
            fi=min(len(samples),round(item['fade_in']*48000));fo=min(len(samples),round(item['fade_out']*48000))
            if fi:samples[:fi]*=np.linspace(0,1,fi)[:,None]
            if fo:samples[-fo:]*=np.linspace(1,0,fo)[:,None]
            music[lo:hi]+=samples
    elif music_plan['mode']=='selected' and p.get('music'):
        music=read_audio(p['music'],folder/'music_source.wav',task,duration=duration)
        if len(music):
            # Loop at a short equal-power overlap, with the same final duration.
            parts=[music];length=len(music);fade=min(24000,len(music)//4)
            while length<count:
                tail=parts.pop();n=min(fade,len(tail),len(music));w=np.linspace(0,1,n,dtype=np.float32)[:,None]
                joined=np.concatenate([tail[:-n],tail[-n:]*(1-w)+music[:n]*w,music[n:]]) if n else np.concatenate([tail,music])
                parts.append(joined);length=len(joined)
            music=parts[0][:count]
            n=min(48000,count//2);music[:n]*=np.linspace(0,1,n)[:,None];music[-n:]*=np.linspace(1,0,n)[:,None]
    else:music=np.zeros_like(voice)
    if len(music):
        step=960;blocks=math.ceil(count/step);v=np.pad(np.mean(speech_bus**2,axis=1),(0,blocks*step-count));rms=np.sqrt(v.reshape(blocks,step).mean(axis=1))
        duck=np.where(rms>.015,.35,1.0);duck=np.convolve(np.pad(duck,(8,8),mode='edge'),np.ones(17)/17,mode='valid');env=np.repeat(duck,step)[:count,None]
        music*=10**(p['music_db']/20)*env
        if (design or {}).get('ducking')=='voice_priority':
            from .voice_ducking import envelope
            music*=envelope(speech_bus,music)
        if p.get('score_automation'):
            from .score_mix import attenuate
            attenuate(p,music)
        for a,b in windows:music[a:b]=0
        music_stem=music;mix+=music
    if p.get('auto_sfx',True) and not design:
        rng=np.random.default_rng(12);offset=0
        for s in sound_scenes(p):
            if s.get('title') or s.get('labels'):
                n=7200;t=np.arange(n)/48000;fx=(np.sin(2*np.pi*(720*t-500*t*t))*.45+rng.normal(0,.04,n))*np.exp(-t*38)*np.minimum(t/.004,1)*10**(p['sfx_db']/20)
                lo=round(offset/p['fps']*48000);hi=min(count,lo+n)
                if hi>lo:sfx_stem[lo:hi]+=fx[:hi-lo,None]
            offset+=s['frames']
    if design:add_cues(sfx_stem,p)
    for a,b in windows:sfx_stem[a:b]=0
    mix+=sfx_stem
    for role,stem in [('voice',voice),('clip',clip_stem),('music',music_stem),('sfx',sfx_stem)]:sf.write(folder/f'stem_{role}.wav',stem,48000,subtype='FLOAT')
    sf.write(folder/'premix.wav',mix,48000,subtype='FLOAT')
    # Some FFmpeg builds turn all-zero loudnorm input into full-scale DC.
    # There is no meaningful loudness to normalize in a silent stem.
    if not np.any(mix):sf.write(folder/'mix.wav',mix,48000,subtype='PCM_24')
    else:run(['ffmpeg','-v','error','-y','-i',folder/'premix.wav','-af','loudnorm=I=-16:TP=-1.8:LRA=8','-ar','48000','-c:a','pcm_s24le',folder/'mix.wav'],task,300)
    if windows:
        normalized,sr=sf.read(folder/'mix.wav',dtype='float32',always_2d=True)
        if len(normalized)<count:normalized=np.pad(normalized,((0,count-len(normalized)),(0,0)))
        normalized=normalized[:count];listening_stem=np.zeros_like(voice)
        assets={a['id']:a for a in p['assets']}
        for i,(item,(lo,hi)) in enumerate(zip(p['listening'],windows)):
            target=folder/f'listening_{i}.wav';source=assets[item['asset_id']]['path']
            # Duplicate mono without the default -3 dB upmix attenuation.
            pan=['-af','pan=stereo|c0=c0|c1=c0'] if probe(source).get('audio_channels')==1 else []
            run(['ffmpeg','-v','error','-y','-ss',item['source_in'],'-i',source,'-t',(hi-lo)/48000,*pan,'-ar','48000','-ac','2','-c:a','pcm_f32le',target],task,300)
            recording,_=sf.read(target,dtype='float32',always_2d=True)
            if len(recording)<hi-lo:raise ValueError(f'试听 {i+1} 实际解码音频不足')
            recording=recording[:hi-lo]*10**(item.get('gain_db',0)/20)
            fade=min(144,len(recording)//2)
            if fade:recording[:fade]*=np.linspace(0,1,fade)[:,None];recording[-fade:]*=np.linspace(1,0,fade)[:,None]
            if np.max(np.abs(recording),initial=0)>=1:raise ValueError(f'试听 {i+1} 增益导致削波，请按同组标准降低增益')
            normalized[lo:hi]=recording;listening_stem[lo:hi]=recording
        sf.write(folder/'stem_listening.wav',listening_stem,48000,subtype='FLOAT')
        sf.write(folder/'mix.wav',normalized,48000,subtype='PCM_24')
    write_json(folder/'audio_checks.json',{'listening_windows':len(windows),'other_stems_silent':all(not np.any(stem[a:b]) for stem in (voice,music_stem,sfx_stem) for a,b in windows),'recording_processing':'48kHz stereo, scalar gain, 3ms edge fades; no EQ/compression/denoise','actual_listening_review':False})
    return folder/'mix.wav'
def title_overlay(im,label,font,local,duration,tuning):
    w,h=im.size;scale=w/1920;entry=min(1,max(0,local/.32));ease=1-(1-entry)**3
    opacity=max(0,min(1,local/.18,(duration-local)/.16));animation=tuning.get('title_animation','slide')
    accent=tuning.get('accent','#C2F470');rgb=tuple(int(accent[i:i+2],16) for i in (1,3,5))
    draw=ImageDraw.Draw(im);label=label[:28]
    while label and draw.textlength(label,font=font)>w*.85-48*scale:label=label[:-1]
    tw=draw.textlength(label,font=font);bw=round(tw+48*scale);bh=round(76*scale)
    badge=Image.new('RGBA',(max(1,bw),max(1,bh)));d=ImageDraw.Draw(badge)
    d.rounded_rectangle((0,0,bw-1,bh-1),radius=round(12*scale),fill=(14,19,24,round(232*opacity)))
    d.rounded_rectangle((0,0,max(2,round(5*scale)),bh-1),radius=2,fill=(*rgb,round(255*opacity)))
    d.text((24*scale,12*scale),label,font=font,fill=(248,249,250,round(255*opacity)))
    left=round(w*.055);top=round(h*.09)
    if animation=='scale':
        factor=.88+.12*ease;badge=badge.resize((max(1,round(bw*factor)),max(1,round(bh*factor))),Image.Resampling.LANCZOS);left+=round((bw-badge.width)/2);top+=round((bh-badge.height)/2)
    elif animation=='wipe':badge=badge.crop((0,0,max(1,round(bw*ease)),bh))
    else:top+=round((1-ease)*24*scale)
    layer=Image.new('RGBA',im.size);layer.alpha_composite(badge,(left,top))
    return Image.alpha_composite(im.convert('RGBA'),layer).convert('RGB')

def _hex_rgb(code,default=(255,255,255)):
    if not isinstance(code,str) or len(code)!=7 or not code.startswith('#'):return default
    try:return tuple(int(code[i:i+2],16) for i in (1,3,5))
    except ValueError:return default

def _apply_border(layer,bw,color,opacity):
    bw=min(int(round(bw)),(min(layer.size)+1)//2)
    if bw<=0:return layer
    out=layer.copy();d=ImageDraw.Draw(out)
    rgb=_hex_rgb(color,(255,255,255));a=round(255*opacity)
    for k in range(bw):
        d.rectangle((k,k,out.width-1-k,out.height-1-k),outline=(*rgb,a))
    return out

def _prepare_overlay(layer,ov):
    """Resize the straight RGBA source in premultiplied space, then apply opacity."""
    if not ov['border_width'] and layer.getbbox() is None:
        return None
    size=(ov['w'],ov['h'])
    if layer.size!=size:
        # Pillow resamples RGBA as RGBa to keep hidden RGB from bleeding into edges.
        layer=layer.resize(size,Image.Resampling.LANCZOS)
    opacity=ov['opacity']
    if opacity<1:
        layer.putalpha(layer.getchannel('A').point(lambda a:round(a*opacity)))
    return _apply_border(layer,ov['border_width'],ov['border_color'],opacity)

def _open_overlays(p,s,w,h):
    items=[]
    raw=s.get('overlays') or []
    if not raw:return items
    assets={a['id']:a for a in p['assets']}
    scene_dur=s['frames']/p['fps']
    for ov in raw:
        a=assets.get(ov.get('asset_id'))
        if not a:continue
        pw=max(2,round(float(ov.get('w',0.3))*w));ph=max(2,round(float(ov.get('h',0.3))*h))
        px=round(float(ov.get('x',0.05))*w);py=round(float(ov.get('y',0.05))*h)
        opacity=float(ov.get('opacity',1.0))
        bw=float(ov.get('border_width',0));bc=ov.get('border_color','#FFFFFF')
        entry={'x':px,'y':py,'w':pw,'h':ph,'start':float(ov.get('start',0.0)),
               'end':float(ov.get('end',scene_dur)),'opacity':opacity,
               'source_in':float(ov.get('source_in',0.0)),
               'border_width':bw,'border_color':bc,'img':None,'reader':None}
        if a['kind']=='image':
            with Image.open(a['path']) as image:
                entry['img']=_prepare_overlay(image.convert('RGBA'),entry)
        elif a['kind']=='video':
            entry['reader']=OverlayVideo(a)
        items.append(entry)
    return items

def _paint_overlays(im,items,local_t):
    if not items:return im
    base=None
    for ov in items:
        if not (ov['start']<=local_t<ov['end']):continue
        layer=ov['img']
        if ov['reader'] is not None:
            src_t=ov['source_in']+(local_t-ov['start'])
            layer=_prepare_overlay(ov['reader'].read_at(src_t),ov)
        if layer is not None:
            if base is None:base=im.convert('RGB')
            # The destination is opaque. Clip the resized layer at the canvas edge.
            base.paste(layer,(ov['x'],ov['y']),layer)
    return base if base is not None else im

def _close_overlays(items):
    for ov in items:
        if ov.get('reader') is not None:ov['reader'].close()

def _apply_motion(rgb,motion,n,total_frames,target_w=None,target_h=None):
    h,w=rgb.shape[:2]
    tw=int(target_w or w);th=int(target_h or h)
    kind=(motion or {}).get('kind','none')
    if kind=='none' or total_frames<=1:
        if w!=tw or h!=th:
            interp=cv2.INTER_AREA if w>tw else cv2.INTER_CUBIC
            return cv2.resize(rgb,(tw,th),interpolation=interp)
        return rgb
    amt=float(motion.get('amount',0.15))
    prog=min(1.0,max(0.0,n/max(1,total_frames-1)))
    ease=0.5-0.5*math.cos(math.pi*prog)
    if kind in ('zoom_in','zoom_out'):
        scale=(1.0+amt*ease) if kind=='zoom_in' else (1.0+amt*(1.0-ease))
        cw=max(2,min(w,int(round(w/scale))));ch=max(2,min(h,int(round(h/scale))))
        x0=(w-cw)//2;y0=(h-ch)//2
    else:
        scale=1.0+amt
        cw=max(2,min(w,int(round(w/scale))));ch=max(2,min(h,int(round(h/scale))))
        max_x=max(0,w-cw);y0=(h-ch)//2
        x0=int(round(max_x*ease)) if kind=='pan_right' else int(round(max_x*(1.0-ease)))
    crop=rgb[y0:y0+ch,x0:x0+cw]
    interp=cv2.INTER_AREA if cw>=tw else cv2.INTER_CUBIC
    return cv2.resize(crop,(tw,th),interpolation=interp)

def _apply_transition_in(rgb,prev_rgb,trans_type,alpha):
    if prev_rgb is None or prev_rgb.shape!=rgb.shape or trans_type=='fade_black':
        return np.clip(np.round(rgb*alpha),0,255).astype(np.uint8)
    if trans_type=='dissolve':
        return np.clip(np.round(prev_rgb*(1.0-alpha)+rgb*alpha),0,255).astype(np.uint8)
    h,w=rgb.shape[:2]
    cut=max(1,min(w-1,int(round(w*alpha))))
    if trans_type=='wipe_left':
        out=prev_rgb.copy();out[:,w-cut:]=rgb[:,w-cut:];return out
    if trans_type=='slide_left':
        out=np.empty_like(rgb);out[:,:w-cut]=prev_rgb[:,cut:];out[:,w-cut:]=rgb[:,:cut];return out
    return rgb

def _draw_caption(im,text,font,w,h,scale_ref,cstyle,caption_size=48):
    cstyle=cstyle or {}
    if cstyle.get('fixed_baseline'):
        from .caption_fixed import Settings, layer
        cfg=Settings.from_project(dict(width=w,height=h,caption_size=caption_size,caption_style=cstyle))
        result=layer(text,cfg)
        if result:
            plate,top=result
            im.paste(plate,((w-plate.width)//2,top),plate)
        return im
    preset=cstyle.get('preset','classic')
    if preset=='clean':
        return cinematic.draw_clean_caption(im,text,w,h,scale_ref,cstyle)
    text=cinematic.format_caption_text(text,bool(cstyle.get('strip_punctuation',False)))
    if not text:return im
    pos_map={'bottom':0.925,'lower_third':0.80,'center':0.50,'top':0.15}
    y_ratio=float(cstyle['y']) if 'y' in cstyle else pos_map.get(cstyle.get('position','bottom'),0.925)
    draw=ImageDraw.Draw(im)
    lines=[];line=''
    for char in text:
        if char=='\n' or draw.textlength(line+char,font=font)>w*.86:lines.append(line);line=char if char!='\n' else ''
        else:line+=char
    if line:lines.append(line)
    wrapped='\n'.join(lines)
    cx=w/2;cy=h*y_ratio
    if preset=='card':
        bbox=draw.multiline_textbbox((cx,cy),wrapped,font=font,anchor='ms',align='center',spacing=7)
        pad_x=round(22*scale_ref);pad_y=round(12*scale_ref);rad=round(14*scale_ref)
        alpha=round(255*float(cstyle.get('bg_opacity',0.72)))
        layer=Image.new('RGBA',im.size);ld=ImageDraw.Draw(layer)
        ld.rounded_rectangle((bbox[0]-pad_x,bbox[1]-pad_y,bbox[2]+pad_x,bbox[3]+pad_y),radius=rad,fill=(12,15,20,alpha))
        im=Image.alpha_composite(im.convert('RGBA'),layer).convert('RGB')
        draw=ImageDraw.Draw(im)
        fill=_hex_rgb(cstyle.get('color'), (252,253,255))
        draw.multiline_text((cx,cy),wrapped,font=font,fill=fill,anchor='ms',align='center',spacing=7)
        return im
    if preset=='highlight':
        fill=_hex_rgb(cstyle.get('color'), (255,228,94))
        draw.multiline_text((cx,cy),wrapped,font=font,fill=fill,anchor='ms',align='center',spacing=7,stroke_width=max(2,round(4*scale_ref)),stroke_fill=(10,12,16))
        return im
    fill=_hex_rgb(cstyle.get('color'), (250,250,251))
    draw.multiline_text((cx,cy),wrapped,font=font,fill=fill,anchor='ms',align='center',spacing=7,stroke_width=max(1,round(2*scale_ref)),stroke_fill=(8,10,13))
    return im

@render_engine.render_session
def render_project(pid,task,start=0,seconds=None,rebuild_bases=False,quality=None,*,layer_plate=None):
    # Layer preparation draws a clean snapshot. It must never publish a silent
    # intermediary as a regular export or overwrite the original timeline.
    p=layer_plate[0] if layer_plate is not None else get_project(pid)
    if p.get('suspended_sound_design'):raise ValueError('声音方案仍在暂存，请先恢复或明确替换声音方案后再导出')
    if p.get('production'):
        if any(s.get('overlays') for s in p['scenes']):
            raise ValueError('精剪计划不支持画中画或透明叠层，请返回普通时间线预览或导出')
        from .production_render import render
        return render(pid,task,start,seconds,rebuild_bases)
    if rebuild_bases:raise ValueError('重新制作底片仅适用于已接入精剪制作计划的工程')
    issues=validate_plan(p);tuning=style_settings(p)
    if any(a['kind']=='graphic' and any(s['asset_id']==a['id'] for s in p['scenes']) for a in p['assets']) or any(s.get('redactions') for s in p['scenes']):raise ValueError('示意动画与处理后遮挡需要先准备精剪制作，再生成预览或成片')
    errors=[x for x in issues if x['severity']=='error']
    if errors:raise ValueError(errors[0]['text'])
    export_quality=quality or p.get('export_quality') or ('draft' if seconds else 'standard')
    final_enc=_encode_args(export_quality)
    total=sum(s['frames'] for s in p['scenes']);fps=p['fps'];lo=max(0,round(start*fps));hi=min(total,lo+round(seconds*fps)) if seconds else total
    if hi<=lo:raise ValueError('预览时间范围无效')
    export_id=uid();folder=layer_plate[1] if layer_plate is not None else project_dir(pid)/'renders'/export_id;folder.mkdir(parents=True,exist_ok=layer_plate is not None)
    relevant=[];pos=0
    for s in p['scenes']:
        if pos<hi and pos+s['frames']>lo:relevant.append((s,pos))
        pos+=s['frames']
    clips={}
    for i,(s,_) in enumerate(relevant):
        task.update(2+i/max(1,len(relevant))*32,f'准备镜头 {i+1}/{len(relevant)}');clips[s['id']]=scene_cache(p,s,task)
    w,h=p['width'],p['height'];scale_ref=min(w,h)/1080
    font=ImageFont.truetype(str(FONT),max(16,int(round(p.get('caption_size',48)*scale_ref))));titlefont=ImageFont.truetype(str(FONT),max(16,round(46*scale_ref)))
    log=(folder/'render.log').open('wb');picture=folder/'picture.mp4'
    proc=subprocess.Popen(['ffmpeg','-v','warning','-y','-f','rawvideo','-pixel_format','rgb24','-video_size',f'{w}x{h}','-framerate',str(fps),'-i','-','-an',*final_enc,'-pix_fmt','yuv420p','-color_range','tv','-color_primaries','bt709','-color_trc','bt709','-colorspace','bt709',str(picture)],stdin=subprocess.PIPE,stderr=log,creationflags=FLAGS);task.process=proc
    rendered=0;prev_last_rgb=None;mask_cache_dir=project_dir(pid)/'subject_masks';mask_memo={}
    try:
        for si,(s,pos) in enumerate(relevant):
            type_layers=editorial.label_layers(p,s);type_style=editorial.style_for(p)
            overlays=_open_overlays(p,s,w,h)
            motion=s.get('motion') or {}
            lighting=s.get('lighting') or {}
            hero_titles=s.get('hero_titles') or []
            scene_dur=s['frames']/fps
            trans=s.get('transition_in') or {}
            trans_type=trans.get('type','none')
            trans_frames=max(1,round(float(trans.get('duration',0.5))*fps)) if trans_type in ('fade_black','dissolve','wipe_left','slide_left') else 0
            tout=s.get('transition_out') or {}
            tout_type=tout.get('type','none')
            tout_frames=max(1,round(float(tout.get('duration',0.5))*fps)) if tout_type=='fade_black' else 0
            cap=cv2.VideoCapture(str(clips[s['id']]));n0=max(lo-pos,0);n1=min(hi-pos,s['frames']);mask=s.get('mosaic');reference=None;kp0=None;desc0=None;quad=None;sift=None
            try:
                if mask:
                    ok,reference=cap.read();assert ok
                    x,y,mw,mh=[float(mask[k]) for k in ['x','y','w','h']];quad=np.float32([[x*w,y*h],[(x+mw)*w,y*h],[(x+mw)*w,(y+mh)*h],[x*w,(y+mh)*h]])
                    if mask.get('track',True):sift=cv2.SIFT_create(nfeatures=1800);kp0,desc0=sift.detectAndCompute(cv2.cvtColor(reference,cv2.COLOR_BGR2GRAY),None)
                cap.set(cv2.CAP_PROP_POS_FRAMES,n0)
                last_rgb=None
                for n in range(n0,n1):
                    task.check();ok,bgr=cap.read()
                    if not ok:raise ValueError(f'镜头 {si+1} 解码帧数不足，已停止导出')
                    if mask:
                        q=quad.copy()
                        if sift and n>0:
                            kp,desc=sift.detectAndCompute(cv2.cvtColor(bgr,cv2.COLOR_BGR2GRAY),None)
                            good=[] if desc is None or desc0 is None else [a for pair in cv2.BFMatcher().knnMatch(desc0,desc,k=2) if len(pair)==2 for a,b in [pair] if a.distance<.7*b.distance]
                            if len(good)<15:raise ValueError('马赛克跟踪信心不足，已停止导出。请缩短镜头或关闭跟踪后扩大遮挡范围')
                            a=np.float32([kp0[m.queryIdx].pt for m in good]);b=np.float32([kp[m.trainIdx].pt for m in good]);H,valid=cv2.findHomography(a,b,cv2.RANSAC,2.5)
                            if H is None or valid.sum()<12:raise ValueError('马赛克跟踪丢失，请调整遮挡区域')
                            q=cv2.perspectiveTransform(quad.reshape(-1,1,2),H).reshape(-1,2)
                        bgr=pixelate(bgr,q,max(12,round(float(mask.get('block',28))*scale_ref)))
                    rgb=cv2.cvtColor(bgr,cv2.COLOR_BGR2RGB)
                    local_t=n/fps
                    if motion or rgb.shape[1]!=w or rgb.shape[0]!=h:
                        rgb=_apply_motion(rgb,motion,n,s['frames'],w,h)
                    if lighting:rgb=cinematic.apply_lighting(rgb,lighting,local_t)
                    if trans_frames and n<trans_frames:
                        rgb=_apply_transition_in(rgb,prev_last_rgb,trans_type,(n+1)/(trans_frames+1))
                    if tout_frames and n>=s['frames']-tout_frames:
                        rem=s['frames']-n
                        rgb=np.clip(np.round(rgb*(rem/(tout_frames+1))),0,255).astype(np.uint8)
                    last_rgb=rgb
                    im=Image.fromarray(rgb)
                    if hero_titles:
                        im=cinematic.paint_hero_titles(im,hero_titles,local_t,scene_dur,scale_ref,mask_cache_dir=mask_cache_dir,scene_id=s['id'],frame_index=n,mask_memo=mask_memo)
                    if overlays:im=_paint_overlays(im,overlays,local_t)
                    global_t=(pos+n)/fps
                    if type_layers:
                        im=editorial.paint_labels(im,type_layers,local_t,type_style)
                    elif s.get('title'):
                        im=title_overlay(im,s['title'],titlefont,local_t,scene_dur,tuning)
                    if not any(a<=global_t<b for a,b in p.get('caption_suppression',[])):
                        c=next((c for c in p['captions'] if c['start']<=global_t<c['end']),None)
                        if c:im=_draw_caption(im,c['text'],font,w,h,scale_ref,p.get('caption_style'),p.get('caption_size',48))
                    proc.stdin.write(im.tobytes());rendered+=1
                    if rendered%90==0:task.update(36+rendered/(hi-lo)*40,f'合成画面 {rendered}/{hi-lo} 帧')
                prev_last_rgb=last_rgb
            finally:
                cap.release();_close_overlays(overlays)
        proc.stdin.close();assert proc.wait()==0
    except Exception:
        proc.kill();proc.wait();raise
    finally:log.close();task.process=None
    if rendered!=hi-lo:raise ValueError('渲染长度与时间线不一致')
    if layer_plate is not None:
        return picture
    task.update(78,'合成口播、配乐和音效');mix=audio_mix(p,task,folder)
    name=f'{re.sub(r"[^\w\u4e00-\u9fff-]","_",p["name"])[:50]}_r{p["revision"]}_{"预览" if seconds else "成片"}.mp4';out=folder/name
    run(['ffmpeg','-v','error','-y','-i',picture,'-ss',lo/fps,'-t',(hi-lo)/fps,'-i',mix,'-map','0:v:0','-map','1:a:0','-c:v','copy','-c:a','aac','-b:a','256k','-ar','48000','-movflags','+faststart',out],task,300)
    task.update(93,'检查导出文件与字幕时间');meta=probe(out)
    if abs(meta['duration']-(hi-lo)/fps)>.08:raise ValueError('导出时长校验失败')
    check=run(['ffmpeg','-v','error','-i',out,'-f','null','-'],task,600)
    (folder/'captions.srt').write_text(srt_text(p['captions']),encoding='utf8')
    write_json(folder/'timeline.json',p)
    with out.open('rb') as f:checksum=hashlib.file_digest(f,'sha256').hexdigest()
    write_json(folder/'quality.json',{'encoding':final_enc,'quality_profile':export_quality,'frames':rendered,'duration':meta['duration'],'full_decode':True,'speed':1,'issues':issues,'rendered_from_revision':p['revision'],'renderer_build':runtime.BUILD_ID,'audio_mode':p['audio_mode'],'sha256':checksum})
    task.check();latest=get_project(pid)
    if latest['revision']!=p['revision']:raise ValueError('导出过程中工程已变化，结果未登记')
    entry={'id':export_id,'path':str(out),'name':name,'created':now(),'revision':p['revision'],'kind':'片段预览' if seconds else '完整成片','start':lo/fps,'duration':(hi-lo)/fps,'sha256':checksum,'quality':str(folder/'quality.json')};latest['exports'].append(entry);latest['status']='预览已生成' if seconds else '成片已导出';save_project(latest)
    return entry
