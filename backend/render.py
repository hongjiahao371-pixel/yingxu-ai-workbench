from __future__ import annotations
import hashlib,json,math,os,shutil,subprocess
from pathlib import Path
import cv2,numpy as np,soundfile as sf
from PIL import Image,ImageDraw,ImageFont
from .core import *
from .media import run,probe,validate_plan,srt_text,FLAGS
from .reference import style_settings
from . import editorial,runtime

FONT=Path('C:/Windows/Fonts/msyhbd.ttc')
ENCODERS=None
def encoder():
    global ENCODERS
    if ENCODERS is None:
        try:ENCODERS='h264_nvenc' if b'h264_nvenc' in run(['ffmpeg','-hide_banner','-encoders']) and shutil.which('nvidia-smi') else 'libx264'
        except Exception:ENCODERS='libx264'
    return ['-c:v','h264_nvenc','-preset','p5','-cq','18','-b:v','0'] if ENCODERS=='h264_nvenc' else ['-c:v','libx264','-preset','fast','-crf','18']
def scene_cache(p,s,task):
    a=next(a for a in p['assets'] if a['id']==s['asset_id'])
    key=hashlib.sha256(dump({'asset':fingerprint(a['path']),'in':s['source_in'],'frames':s['frames'],'fps':p['fps'],'w':p['width'],'h':p['height'],'lut':a.get('lut'),'lut_fp':fingerprint(a['lut']) if a.get('lut') else '', 'denoise':s.get('denoise'),'stabilize':s.get('stabilize'),'exposure':s.get('exposure',0),'saturation':s.get('saturation',1)}).encode()).hexdigest()[:24]
    folder=project_dir(p['id'])/'cache'/key;folder.mkdir(parents=True,exist_ok=True);out=folder/'clip.mp4'
    if out.exists():return out
    vf=[]
    if a.get('lut'):
        lut=Path(a['lut'])
        if not lut.is_file():raise ValueError('指定的 LUT 文件不存在')
        shutil.copy2(lut,folder/'look.cube');vf.append("lut3d=file=look.cube:interp=tetrahedral")
    if s.get('denoise'):vf.append('hqdn3d=1.2:1.2:2:2')
    if s.get('stabilize'):vf.append('deshake=rx=16:ry=16:edge=mirror')
    exposure=float(s.get('exposure',0));sat=float(s.get('saturation',1))
    if not -1<=exposure<=1 or not .1<=sat<=2:raise ValueError('调色参数超出允许范围')
    if exposure or sat!=1:vf.append(f'eq=brightness={exposure*.2}:saturation={sat}')
    w,h=p['width'],p['height'];vf.extend([f'scale={w}:{h}:force_original_aspect_ratio=decrease',f'pad={w}:{h}:(ow-iw)/2:(oh-ih)/2',f'fps={p["fps"]}','setsar=1'])
    args=['ffmpeg','-v','error','-y']
    if a['kind']=='image':args+=['-loop','1']
    else:args+=['-ss',str(s['source_in'])]
    args+=['-i',a['path'],'-vf',','.join(vf),'-frames:v',str(s['frames']),'-an',*encoder(),'-pix_fmt','yuv420p','-color_primaries','bt709','-color_trc','bt709','-colorspace','bt709',str(folder/'pending.mp4')]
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

def editorial_scene_cache(p,s,task):
    """Bake supported overlays for Concat; original structured labels stay in JSON."""
    base=scene_cache(p,s,task)
    layers=editorial.label_layers(p,s)
    if not layers:return base
    key=hashlib.sha256(dump({'base':fingerprint(base),'labels':s.get('labels'),'title':s.get('title'),'profile':p.get('editing_profile'),'style':editorial.style_for(p),'engine':'type-v1'}).encode()).hexdigest()[:24]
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
def audio_mix(p,task,folder):
    count=sum(s['frames'] for s in p['scenes'])*48000//p['fps'];duration=count/48000
    from .narration import audio_path
    source=p.get('mix_path') if p['audio_mode']=='mixed' else audio_path(p)
    if source:
        raw=read_audio(source,folder/'source_audio.wav',task)
        ranges=p.get('audio_ranges') or [[0,len(raw)/48000]]
        voice=np.concatenate([raw[round(a*48000):round(b*48000)] for a,b in ranges])
        if len(voice)<count-4800:raise ValueError('口播音轨短于时间线，请重新对齐口播')
        voice=voice[:count]
        if len(voice)<count:voice=np.pad(voice,((0,count-len(voice)),(0,0)))
    else:voice=np.zeros((count,2),np.float32)
    if p['audio_mode']=='mixed':
        sf.write(folder/'mix.wav',voice,48000,subtype='PCM_24');return folder/'mix.wav'
    windows=[(round(x['start']*48000),round(x['end']*48000)) for x in p.get('listening',[])]
    for a,b in windows:voice[a:b]=0
    mix=voice.copy();music_stem=np.zeros_like(voice);sfx_stem=np.zeros_like(voice)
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
        step=960;blocks=math.ceil(count/step);v=np.pad(np.mean(voice**2,axis=1),(0,blocks*step-count));rms=np.sqrt(v.reshape(blocks,step).mean(axis=1))
        duck=np.where(rms>.015,.35,1.0);duck=np.convolve(np.pad(duck,(8,8),mode='edge'),np.ones(17)/17,mode='valid');env=np.repeat(duck,step)[:count,None]
        music*=10**(p['music_db']/20)*env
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
    for role,stem in [('voice',voice),('music',music_stem),('sfx',sfx_stem)]:sf.write(folder/f'stem_{role}.wav',stem,48000,subtype='FLOAT')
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

def render_project(pid,task,start=0,seconds=None,rebuild_bases=False):
    if get_project(pid).get('suspended_sound_design'):raise ValueError('声音方案仍在暂存，请先恢复或明确替换声音方案后再导出')
    if get_project(pid).get('production'):
        from .production_render import render
        return render(pid,task,start,seconds,rebuild_bases)
    if rebuild_bases:raise ValueError('重新制作底片仅适用于已接入精剪制作计划的工程')
    p=get_project(pid);issues=validate_plan(p);tuning=style_settings(p)
    if any(a['kind']=='graphic' and any(s['asset_id']==a['id'] for s in p['scenes']) for a in p['assets']) or any(s.get('redactions') for s in p['scenes']):raise ValueError('示意动画与处理后遮挡需要先准备精剪制作，再生成预览或成片')
    errors=[x for x in issues if x['severity']=='error']
    if errors:raise ValueError(errors[0]['text'])
    total=sum(s['frames'] for s in p['scenes']);fps=p['fps'];lo=max(0,round(start*fps));hi=min(total,lo+round(seconds*fps)) if seconds else total
    if hi<=lo:raise ValueError('预览时间范围无效')
    export_id=uid();folder=project_dir(pid)/'renders'/export_id;folder.mkdir(parents=True)
    relevant=[];pos=0
    for s in p['scenes']:
        if pos<hi and pos+s['frames']>lo:relevant.append((s,pos))
        pos+=s['frames']
    clips={}
    for i,(s,_) in enumerate(relevant):
        task.update(2+i/max(1,len(relevant))*32,f'准备镜头 {i+1}/{len(relevant)}');clips[s['id']]=scene_cache(p,s,task)
    w,h=p['width'],p['height'];font=ImageFont.truetype(str(FONT),int(p.get('caption_size',48))*w//1920);titlefont=ImageFont.truetype(str(FONT),round(46*w/1920))
    log=(folder/'render.log').open('wb');picture=folder/'picture.mp4'
    proc=subprocess.Popen(['ffmpeg','-v','warning','-y','-f','rawvideo','-pixel_format','rgb24','-video_size',f'{w}x{h}','-framerate',str(fps),'-i','-','-an',*encoder(),'-pix_fmt','yuv420p','-color_primaries','bt709','-color_trc','bt709','-colorspace','bt709',str(picture)],stdin=subprocess.PIPE,stderr=log,creationflags=FLAGS);task.process=proc
    rendered=0
    try:
        for si,(s,pos) in enumerate(relevant):
            type_layers=editorial.label_layers(p,s);type_style=editorial.style_for(p)
            cap=cv2.VideoCapture(str(clips[s['id']]));n0=max(lo-pos,0);n1=min(hi-pos,s['frames']);mask=s.get('mosaic');reference=None;kp0=None;desc0=None;quad=None;sift=None
            if mask:
                ok,reference=cap.read();assert ok
                x,y,mw,mh=[float(mask[k]) for k in ['x','y','w','h']];quad=np.float32([[x*w,y*h],[(x+mw)*w,y*h],[(x+mw)*w,(y+mh)*h],[x*w,(y+mh)*h]])
                if mask.get('track',True):sift=cv2.SIFT_create(nfeatures=1800);kp0,desc0=sift.detectAndCompute(cv2.cvtColor(reference,cv2.COLOR_BGR2GRAY),None)
            cap.set(cv2.CAP_PROP_POS_FRAMES,n0)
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
                    bgr=pixelate(bgr,q,max(12,round(float(mask.get('block',28))*w/1920)))
                im=Image.fromarray(cv2.cvtColor(bgr,cv2.COLOR_BGR2RGB));draw=ImageDraw.Draw(im);global_t=(pos+n)/fps
                if type_layers:
                    im=editorial.paint_labels(im,type_layers,n/fps,type_style);draw=ImageDraw.Draw(im)
                elif s.get('title'):
                    im=title_overlay(im,s['title'],titlefont,n/fps,s['frames']/fps,tuning);draw=ImageDraw.Draw(im)
                if not any(a<=global_t<b for a,b in p.get('caption_suppression',[])):
                    c=next((c for c in p['captions'] if c['start']<=global_t<c['end']),None)
                    if c:
                        text=c['text'];lines=[];line=''
                        for char in text:
                            if char=='\n' or draw.textlength(line+char,font=font)>w*.86:lines.append(line);line=char if char!='\n' else ''
                            else:line+=char
                        if line:lines.append(line)
                        text='\n'.join(lines);draw.multiline_text((w/2,h*.925),text,font=font,fill=(250,250,251),anchor='ms',align='center',spacing=7,stroke_width=max(1,w//800),stroke_fill=(8,10,13))
                proc.stdin.write(im.tobytes());rendered+=1
                if rendered%90==0:task.update(36+rendered/(hi-lo)*40,f'合成画面 {rendered}/{hi-lo} 帧')
            cap.release()
        proc.stdin.close();assert proc.wait()==0
    except Exception:
        proc.kill();proc.wait();raise
    finally:log.close();task.process=None
    if rendered!=hi-lo:raise ValueError('渲染长度与时间线不一致')
    task.update(78,'合成口播、配乐和音效');mix=audio_mix(p,task,folder)
    name=f'{re.sub(r"[^\w\u4e00-\u9fff-]","_",p["name"])[:50]}_r{p["revision"]}_{"预览" if seconds else "成片"}.mp4';out=folder/name
    run(['ffmpeg','-v','error','-y','-i',picture,'-ss',lo/fps,'-t',(hi-lo)/fps,'-i',mix,'-map','0:v:0','-map','1:a:0','-c:v','copy','-c:a','aac','-b:a','256k','-ar','48000','-movflags','+faststart',out],task,300)
    task.update(93,'检查导出文件与字幕时间');meta=probe(out)
    if abs(meta['duration']-(hi-lo)/fps)>.08:raise ValueError('导出时长校验失败')
    check=run(['ffmpeg','-v','error','-i',out,'-f','null','-'],task,600)
    (folder/'captions.srt').write_text(srt_text(p['captions']),encoding='utf8')
    write_json(folder/'timeline.json',p)
    with out.open('rb') as f:checksum=hashlib.file_digest(f,'sha256').hexdigest()
    write_json(folder/'quality.json',{'frames':rendered,'duration':meta['duration'],'full_decode':True,'speed':1,'issues':issues,'rendered_from_revision':p['revision'],'renderer_build':runtime.BUILD_ID,'audio_mode':p['audio_mode'],'sha256':checksum})
    task.check();latest=get_project(pid)
    if latest['revision']!=p['revision']:raise ValueError('导出过程中工程已变化，结果未登记')
    entry={'id':export_id,'path':str(out),'name':name,'created':now(),'revision':p['revision'],'kind':'片段预览' if seconds else '完整成片','start':lo/fps,'duration':(hi-lo)/fps,'sha256':checksum,'quality':str(folder/'quality.json')};latest['exports'].append(entry);latest['status']='预览已生成' if seconds else '成片已导出';save_project(latest)
    return entry
