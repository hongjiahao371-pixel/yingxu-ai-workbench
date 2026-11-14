from __future__ import annotations
import json,math,os,re,shutil,subprocess,threading
from pathlib import Path
import cv2,numpy as np
from PIL import Image,ImageDraw
from .core import *

VIDEO={'.mp4','.mov','.mkv','.avi','.m4v','.webm','.mts','.m2ts'}
IMAGE={'.jpg','.jpeg','.png','.webp','.bmp'}
AUDIO={'.wav','.mp3','.m4a','.aac','.flac','.ogg'}
FLAGS=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
def run(args,task=None,timeout=300):
    if task:task.check()
    process=subprocess.Popen([str(a) for a in args],stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=FLAGS)
    if task:task.process=process
    try:out,err=process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill();process.communicate();raise ValueError('媒体处理超时，请缩短素材或检查网络路径')
    finally:
        if task and task.process is process:task.process=None
    if task:task.check()
    if process.returncode:raise ValueError(err.decode('utf8',errors='replace')[-1800:] or '媒体处理失败')
    return out
def probe(path):
    data=json.loads(run(['ffprobe','-v','error','-show_format','-show_streams','-of','json',path],timeout=45))
    vs=next((s for s in data.get('streams',[]) if s['codec_type']=='video'),None)
    au=next((s for s in data.get('streams',[]) if s['codec_type']=='audio'),None)
    duration=float((vs or {}).get('duration') or data.get('format',{}).get('duration') or (au or {}).get('duration') or 0)
    fps=0
    if vs:
        n,d=vs.get('avg_frame_rate','0/1').split('/');fps=float(n)/max(float(d),1)
    tags=json.dumps(data.get('format',{}).get('tags',{}),ensure_ascii=False)+' '+json.dumps((vs or {}).get('tags',{}),ensure_ascii=False)
    profile='dlog2' if re.search(r'd[-_ ]?log\s*2',tags,re.I) else 'dlog' if re.search(r'd[-_ ]?log',tags,re.I) else 'unknown'
    return {'duration':duration,'width':(vs or {}).get('width',0),'height':(vs or {}).get('height',0),'fps':fps,'codec':(vs or au or {}).get('codec_name'),'has_audio':bool(au),'audio_channels':(au or {}).get('channels',0),'color_space':(vs or {}).get('color_space','unknown'),'color_transfer':(vs or {}).get('color_transfer','unknown'),'log_profile':profile,'size':int(data.get('format',{}).get('size',0))}
def read_frame(path,seconds,width=640):
    if Path(path).suffix.lower() in IMAGE:
        im=Image.open(path).convert('RGB');im.thumbnail((width,width));return np.asarray(im)
    raw=run(['ffmpeg','-v','error','-ss',max(0,seconds),'-i',path,'-frames:v','1','-vf',f'scale={width}:-2','-f','image2pipe','-vcodec','mjpeg','-'],timeout=40)
    x=cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_COLOR)
    if x is None:raise ValueError('不能读取这一帧')
    return cv2.cvtColor(x,cv2.COLOR_BGR2RGB)
def thumbnails(pid,asset):
    if asset['kind']=='audio':return
    folder=project_dir(pid)/'thumbs';folder.mkdir(exist_ok=True)
    duration=asset['duration'];times=[0] if asset['kind']=='image' else [min(duration*.15,2),duration*.5,max(0,duration*.85)]
    frames=[]
    for i,t in enumerate(times):
        im=Image.fromarray(read_frame(asset['path'],t,640));dest=folder/f'{asset["id"]}_{i}.jpg';im.save(dest,quality=85);frames.append(str(dest))
    asset['thumbnail']=frames[0];asset['frames']=frames;asset['frame_times']=times
def inspect_motion(asset,task=None):
    if asset['kind']!='video' or asset['duration']<.6:return
    duration=min(12,asset['duration']);rate=8
    raw=run(['ffmpeg','-v','error','-i',asset['path'],'-t',duration,'-vf',f'fps={rate},scale=320:180:force_original_aspect_ratio=decrease,pad=320:180:(ow-iw)/2:(oh-ih)/2','-pix_fmt','gray','-f','rawvideo','-'],task,100)
    frames=np.frombuffer(raw,np.uint8).reshape(-1,180,320)
    measures=[]
    for i in range(1,len(frames)):
        if task:task.check()
        flow=cv2.calcOpticalFlowFarneback(frames[i-1],frames[i],None,.5,3,15,2,5,1.2,0)
        dx=np.median(flow[20:-20,20:-20,0]);dy=np.median(flow[20:-20,20:-20,1]);measures.append(float(np.hypot(dx,dy)))
    motion=0.;confidence='low'
    for i in range(1,max(1,len(measures)-3)):
        if all(x>.22 for x in measures[i:i+3]) and np.median(measures[:i])<.13:
            motion=max(0,(i-1)/rate);confidence='medium';break
    asset['motion_start']=round(motion,3);asset['motion_confidence']=confidence
    asset['motion_samples']=[round(x,4) for x in measures]
    asset['analysis_note']='前 12 秒按 8 fps 检测全局运动，仅作为选片建议；需要时可调整入点。'
    if len(frames):asset['sharpness']=round(float(cv2.Laplacian(frames[len(frames)//2],cv2.CV_64F).var()),1)
def scan_project(pid,task):
    p=get_project(pid);previous={a['path']:a for a in p['assets']};files=[]
    for root in p['roots']:
        folder=Path(root)
        if not folder.is_dir():raise ValueError(f'素材文件夹不可访问：{root}')
        for f in folder.rglob('*'):
            if f.is_file() and f.suffix.lower() in VIDEO|IMAGE|AUDIO:files.append(f)
    files=sorted(set(files));assets=[a for a in p['assets'] if (a.get('generated_by')=='workbench' and a.get('kind')=='graphic') or a.get('generated_by')=='library'];failures=[]
    if not files and not assets:raise ValueError('所选文件夹里没有找到可用的视频、图片或音频')
    for i,path in enumerate(files):
        task.update(i/len(files)*95,f'扫描素材 {i+1}/{len(files)} · {path.name}')
        try:
            fp=fingerprint(path);prior=previous.get(str(path))
            if prior and prior.get('fingerprint')==fp:assets.append(prior);continue
            kind='video' if path.suffix.lower() in VIDEO else 'image' if path.suffix.lower() in IMAGE else 'audio'
            meta=probe(path) if kind!='image' else {'duration':0,'width':Image.open(path).width,'height':Image.open(path).height,'fps':0,'log_profile':'unknown'}
            asset={'id':prior['id'] if prior else uid(),'path':str(path),'name':path.name,'kind':kind,'fingerprint':fp,'tags':[],'description':'','excluded':False,'lut':'','grade':'none',**meta}
            thumbnails(pid,asset);inspect_motion(asset,task);assets.append(asset)
        except Cancelled:raise
        except Exception as e:failures.append({'file':path.name,'error':str(e)[:300]})
    task.check();p['assets']=assets;p['scan_errors']=failures;p['status']='素材已就绪';save_project(p)
    return {'assets':len(assets),'errors':failures}
WHISPER_LOCK=threading.Lock();WHISPER=None;SPEECH_MODEL='large-v3';WHISPER_ENGINE={};DLL_HANDLES=[]

def speech_backend():
    # Windows wheels place CUDA libraries outside the ordinary DLL search path.
    if os.name=='nt' and not DLL_HANDLES:
        import site
        for base in site.getsitepackages():
            for package in ('cublas','cudnn'):
                folder=Path(base)/'nvidia'/package/'bin'
                if folder.is_dir():
                    DLL_HANDLES.append(os.add_dll_directory(str(folder)))
                    os.environ['PATH']=str(folder)+os.pathsep+os.environ.get('PATH','')
    import ctranslate2
    requested=os.environ.get('AICUT_WHISPER_DEVICE','auto')
    if requested not in ('auto','cpu','cuda'):raise ValueError('AICUT_WHISPER_DEVICE 只能是 auto/cpu/cuda')
    device=('cuda' if ctranslate2.get_cuda_device_count()>0 else 'cpu') if requested=='auto' else requested
    return {'model':SPEECH_MODEL,'device':device,'compute_type':'int8_float16' if device=='cuda' else 'int8'}

def recognize_file(voice,task):
    global WHISPER
    if not voice or not Path(voice).is_file():raise ValueError('请先选择口播文件')
    task.update(5,'加载本地 large-v3 语音识别模型')
    with WHISPER_LOCK:
        from faster_whisper import WhisperModel
        if WHISPER is None:
            engine=speech_backend()
            WHISPER=WhisperModel(engine['model'],device=engine['device'],compute_type=engine['compute_type'],cpu_threads=6)
            WHISPER_ENGINE.update(engine)
        segments,info=WHISPER.transcribe(voice,language='zh',beam_size=5,word_timestamps=True,vad_filter=True)
        caps=[]
        for seg in segments:
            task.check();caps.append({'start':seg.start,'end':seg.end,'text':seg.text.strip(),'words':[{'start':w.start,'end':w.end,'text':w.word} for w in (seg.words or [])]})
            task.update(10+min(85,seg.end/max(info.duration,1)*85),f'识别口播 {int(seg.end)} / {int(info.duration)} 秒')
    return caps,info

def transcribe(pid,task):
    p=get_project(pid);voice=p.get('narration')
    caps,info=recognize_file(voice,task)
    from .narration import source_record
    snapshot(p,'识别口播');p['source_transcript']=source_record(voice,caps)
    p['source_transcript']['engine']=dict(WHISPER_ENGINE)
    if not p.get('voice_compilation'):
        p['captions']=caps;p['voice_duration']=info.duration;p['audio_ranges']=[[0,info.duration]];p['audio_mode']='narration';p['status']='口播已对齐'
    from difflib import SequenceMatcher
    issues=[]
    for i,a in enumerate(caps):
        for b in caps[i+1:i+4]:
            clean=lambda t:re.sub(r'[^\w\u4e00-\u9fff]','',t)
            aa,bb=clean(a['text']),clean(b['text'])
            if len(aa)>7 and SequenceMatcher(None,aa,bb).ratio()>.84:issues.append({'kind':'duplicate','start':a['start'],'end':b['end'],'text':'疑似重录，请试听后决定保留哪一遍','severity':'review'})
    p['issues']=issues;save_project(p);return {'captions':len(caps),'duration':info.duration,'issues':issues}
def parse_srt(text):
    cues=[]
    for block in re.split(r'\n\s*\n',text.strip().replace('\r','')):
        lines=block.splitlines();line=next((x for x in lines if '-->' in x),None)
        if not line:continue
        def sec(x):
            parts=x.strip().replace(',','.').split(':');return float(parts[-1])+int(parts[-2])*60+(int(parts[-3])*3600 if len(parts)>2 else 0)
        a,b=line.split('-->');cues.append({'start':sec(a),'end':sec(b.split()[0]),'text':'\n'.join(lines[lines.index(line)+1:])})
    return cues
def import_edit_project(folder,name=None):
    source=Path(folder).resolve();timeline=json.loads((source/'timeline.json').read_text(encoding='utf8'))
    caps=json.loads((source/'captions.json').read_text(encoding='utf8'))
    p=create_project(name or source.name,status='可继续精修',fps=timeline['fps'],width=timeline.get('width',1920),height=timeline.get('height',1080),captions=caps,voice_duration=timeline['frames']/timeline['fps'],audio_mode='mixed',mix_path=str(source/'audio/mix.wav'),narration=str(source/'audio/voice.wav'),audio_ranges=[[0,timeline['frames']/timeline['fps']]],roots=[str(source/'media')],script='\n'.join(c['text'] for c in caps),caption_suppression=json.loads((source/'caption_suppression.json').read_text()) if (source/'caption_suppression.json').exists() else [],imported_from=str(source))
    assets=[];scenes=[]
    for shot in timeline['shots']:
        path=(source/shot['media']).resolve();aid=f'shot_{shot["id"]:03}';duration=shot['duration_frames']/p['fps']
        asset={'id':aid,'path':str(path),'name':f'{shot["id"]:03} · {shot.get("asset",shot["kind"])}','kind':'video','duration':duration,'width':p['width'],'height':p['height'],'fps':p['fps'],'description':' / '.join(c['text'] for c in caps if c['start']<shot['end']/p['fps'] and c['end']>shot['start']/p['fps']),'tags':['已精修选片'],'excluded':False,'lut':'','grade':'none','log_profile':'rec709','fingerprint':fingerprint(path),'motion_start':0}
        thumbnails(p['id'],asset);assets.append(asset)
        scenes.append({'id':uid(),'asset_id':aid,'source_in':0,'frames':shot['duration_frames'],'title':'','subtitle':asset['description'],'note':shot.get('note',''),'locked':False,'denoise':False,'stabilize':False,'exposure':0,'saturation':1,'mosaic':None,'origin_shot':shot['id']})
    p['assets']=assets;p['scenes']=scenes
    parent=source.parent
    videos=[x for x in parent.glob('*.mp4') if '_V7_' in x.name and '完整片' in x.name]
    if videos:p['exports']=[{'id':uid(),'path':str(videos[0]),'name':videos[0].name,'created':now(),'revision':0,'kind':'导入成片','duration':p['voice_duration']}]
    p['notes']=['保持原口播语速','年份字幕按 2024 年','结尾优先真实产品素材','未经指示不要改变已确认内容']
    save_project(p);return p
def srt_text(caps):
    def ts(t):
        ms=round(t*1000);h,ms=divmod(ms,3600000);m,ms=divmod(ms,60000);s,ms=divmod(ms,1000);return f'{h:02}:{m:02}:{s:02},{ms:03}'
    return '\n\n'.join(f'{i+1}\n{ts(c["start"])} --> {ts(c["end"])}\n{c["text"]}' for i,c in enumerate(caps))+'\n'
def available_video_frames(asset, source_in, fps):
    """Estimate the renderer's fps round=near EOF quantization, without padding.

    Rendering still verifies actual decoded frame counts. A rounded container
    duration is not permission to loop, time stretch or freeze a short source.
    """
    remaining=max(0.,float(asset['duration'])-float(source_in))
    return max(0,math.floor(remaining*fps+.5+1e-6))

def validate_plan(p):
    assets={a['id']:a for a in p['assets']};issues=[];total=0
    for i,s in enumerate(p['scenes']):
        a=assets.get(s.get('asset_id'));frames=int(s.get('frames',0));start=float(s.get('source_in',0));total+=frames
        if not a:issues.append({'severity':'error','text':f'镜头 {i+1} 缺少素材'})
        elif not Path(a['path']).is_file():issues.append({'severity':'error','text':f'镜头 {i+1} 原文件不可访问'})
        elif a['kind']=='audio':issues.append({'severity':'error','text':f'镜头 {i+1} 不能使用纯音频'})
        elif a['kind'] in ('video','graphic') and frames>available_video_frames(a,start,p['fps']):issues.append({'severity':'error','text':f'镜头 {i+1} 超出素材可用帧数'})
        elif a['kind']=='image' and start!=0:issues.append({'severity':'error','text':f'镜头 {i+1} 图片入点必须是 0'})
        if frames<=0 or not math.isfinite(start) or start<0:issues.append({'severity':'error','text':f'镜头 {i+1} 时间范围无效'})
        if not -1<=float(s.get('exposure',0))<=1 or not .1<=float(s.get('saturation',1))<=2:issues.append({'severity':'error','text':f'镜头 {i+1} 调色参数超出范围'})
        if len(str(s.get('title','')))>28:issues.append({'severity':'error','text':f'镜头 {i+1} 标题应在 28 字以内'})
        if a and a.get('log_profile') in ['dlog','dlog2'] and not a.get('lut'):issues.append({'severity':'review','text':f'镜头 {i+1} 是 Log 素材，尚未指定还原 LUT'})
    duration=total/p['fps']
    if p['voice_duration'] and abs(duration-p['voice_duration'])>.1:issues.append({'severity':'error','text':f'画面 {duration:.2f} 秒与口播 {p["voice_duration"]:.2f} 秒不一致'})
    if not p['scenes']:issues.append({'severity':'error','text':'时间线为空，请先生成剪辑方案'})
    if p.get('sound_design') and p.get('audio_mode')!='mixed':
        from .sound_design import current_design
        if not current_design(p):issues.append({'severity':'error','text':'已应用的音效方案已过期，请重新生成并应用，或先停用音效方案'})
    for c in p['captions']:
        if not all(math.isfinite(float(c[k])) for k in ['start','end']) or c['end']<=c['start'] or c['end']>duration+.1 or c['start']<0:issues.append({'severity':'error','text':'字幕时间无效或超出时间线'});break
    from .editorial import editorial_issues
    issues.extend(editorial_issues(p))
    from .narration import compilation_issues
    if p.get('audio_mode')!='mixed':issues.extend(compilation_issues(p))
    draft=p.get('narration_draft')
    if draft and p.get('audio_mode')!='mixed':
        if draft.get('ready_to_compile') is False:
            issues.append({'severity':'error','code':'narration_draft_incomplete','text':'口播仍是分批草案；完成全篇选段并 finalize 后再编译导出。'})
        elif (p.get('voice_compilation') or {}).get('plan_id')!=draft['id']:
            issues.append({'severity':'error','code':'narration_draft_uncompiled','text':'当前口播方案尚未生成音轨，请执行 narration_compile；不能沿用旧音轨导出新选段。'})
    return issues
