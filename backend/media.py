from __future__ import annotations
import json,math,os,re,shutil,subprocess,threading
from pathlib import Path
import cv2,numpy as np
from PIL import Image,ImageDraw
from .core import *
from .media_reuse61 import InspectionBatch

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
    if re.search(r's[-_ ]?log\s*3',tags,re.I):profile='slog3'
    elif re.search(r'd[-_ ]?log\s*m',tags,re.I):profile='dlog_m'
    elif re.search(r'd[-_ ]?log\s*2',tags,re.I):profile='dlog2'
    elif re.search(r'd[-_ ]?log',tags,re.I):profile='dlog'
    elif re.search(r'apple[-_ ]?log',tags,re.I):profile='apple_log'
    else:profile='unknown'
    return {
        'duration':duration,'width':(vs or {}).get('width',0),'height':(vs or {}).get('height',0),'fps':fps,
        'codec':(vs or au or {}).get('codec_name'),'has_audio':bool(au),'audio_channels':(au or {}).get('channels',0),
        'pix_fmt':(vs or {}).get('pix_fmt','unknown'),'color_range':(vs or {}).get('color_range','unknown'),
        'color_primaries':(vs or {}).get('color_primaries','unknown'),
        'color_space':(vs or {}).get('color_space','unknown'),'color_transfer':(vs or {}).get('color_transfer','unknown'),
        'log_profile':profile,'size':int(data.get('format',{}).get('size',0)),
    }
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
def _inspect_local(pid,path,task,fast_scan,analyze_motion):
    kind='video' if path.suffix.lower() in VIDEO else 'image' if path.suffix.lower() in IMAGE else 'audio'
    if kind=='image':
        with Image.open(path) as im:meta={'duration':0,'width':im.width,'height':im.height,'fps':0,'has_audio':False,'audio_channels':0,'log_profile':'unknown'}
    else:
        meta=probe(path)
    if not fast_scan:
        # A fresh cache key keeps a later replacement of one original from
        # overwriting the thumbnails shared by its byte-identical siblings.
        inspected=dict(meta,id=uid(),kind=kind,path=str(path))
        thumbnails(pid,inspected)
        if analyze_motion and kind=='video':inspect_motion(inspected,task)
        meta={k:v for k,v in inspected.items() if k not in ('id','path','kind')}
    return kind,meta

def scan_project(pid,task):
    p=get_project(pid);previous={a['path']:a for a in p['assets']};files=[]
    for root in p['roots']:
        folder=Path(root)
        if not folder.is_dir():raise ValueError(f'素材文件夹不可访问：{root}')
        for f in folder.rglob('*'):
            if f.is_file() and f.suffix.lower() in VIDEO|IMAGE|AUDIO:files.append(f)
    files=sorted(set(files));assets=[a for a in p['assets'] if (a.get('generated_by')=='workbench' and a.get('kind')=='graphic') or a.get('generated_by')=='library'];failures=[]
    if not files and not assets:raise ValueError('所选文件夹里没有找到可用的视频、图片或音频')
    batch=InspectionBatch(files)
    for i,path in enumerate(files):
        task.update(i/len(files)*95,f'扫描素材 {i+1}/{len(files)} · {path.name}')
        try:
            fp=fingerprint(path);prior=previous.get(str(path))
            if prior and prior.get('fingerprint')==fp:assets.append(prior);continue
            fp,(kind,meta)=batch.inspect(path,lambda f:_inspect_local(pid,f,task,False,True))
            asset={'id':prior['id'] if prior else uid(),'path':str(path),'name':path.name,'kind':kind,'fingerprint':fp,'tags':[],'description':'','excluded':False,'lut':'','grade':'none',**meta}
            assets.append(asset)
        except Cancelled:raise
        except Exception as e:failures.append({'file':path.name,'error':str(e)[:300]})
    task.check();p['assets']=assets;p['scan_errors']=failures;p['status']='素材已就绪';save_project(p)
    return {'assets':len(assets),'errors':failures,'analysis_reused':batch.reused}

def import_media_paths(pid,paths,task=None,analyze_motion=True,fast_scan=False):
    """Incrementally probe and import local files or folders into a project."""
    from concurrent.futures import ThreadPoolExecutor
    p=get_project(pid)
    if not isinstance(paths,list) or not paths:raise ValueError('请提供至少一个本地文件或文件夹路径')
    resolved_files=[];added_roots=[]
    for raw in paths:
        if not isinstance(raw,str) or not raw.strip():raise ValueError('路径格式无效')
        item=Path(raw.strip()).resolve()
        if item.is_dir():
            added_roots.append(str(item))
            for f in item.rglob('*'):
                if f.is_file() and f.suffix.lower() in VIDEO|IMAGE|AUDIO:resolved_files.append(f)
        elif item.is_file():
            if item.suffix.lower() not in VIDEO|IMAGE|AUDIO:raise ValueError(f'不支持的媒体格式：{item.name}')
            resolved_files.append(item)
        else:
            raise ValueError(f'路径不存在或不可访问：{raw}')
    resolved_files=sorted(set(resolved_files))
    if not resolved_files:raise ValueError('指定路径中没有找到可用的视频、图片或音频文件')
    q=copy.deepcopy(p)
    by_path={str(Path(a['path']).resolve()):i for i,a in enumerate(q['assets']) if a.get('path')}
    imported=[];updated=[];skipped=[];failures=[]

    def _probe_one(path):
        fp,(kind,meta)=batch.inspect(path,lambda f:_inspect_local(pid,f,task,fast_scan,analyze_motion))
        return fp,kind,meta

    to_process=[]
    for path in resolved_files:
        key=str(path)
        existing_idx=by_path.get(key)
        try:
            fp=fingerprint(path)
            if existing_idx is not None and q['assets'][existing_idx].get('fingerprint')==fp:
                skipped.append(q['assets'][existing_idx]['id']);continue
            to_process.append((path,existing_idx))
        except Exception as exc:
            failures.append({'file':path.name,'path':str(path),'error':str(exc)[:300]})

    batch=InspectionBatch(path for path,_ in to_process)
    if fast_scan and len(to_process)>1:
        def _fast_worker(item):
            path,existing_idx=item
            try:
                fp,kind,meta=_probe_one(path)
                return (path,existing_idx,fp,kind,meta,None)
            except Exception as exc:
                return (path,existing_idx,None,None,None,str(exc)[:300])
        with ThreadPoolExecutor(max_workers=min(6,len(to_process))) as pool:
            results=list(pool.map(_fast_worker,to_process))
        for path,existing_idx,fp,kind,meta,err in results:
            if err:
                failures.append({'file':path.name,'path':str(path),'error':err});continue
            asset_id=q['assets'][existing_idx]['id'] if existing_idx is not None else uid()
            asset={'id':asset_id,'path':str(path),'name':path.name,'kind':kind,'fingerprint':fp,'tags':[],'description':'','excluded':False,'lut':'','grade':'none',**meta}
            if existing_idx is not None:
                for keep in ('tags','description','excluded','lut','grade'):
                    if keep in q['assets'][existing_idx]:asset[keep]=q['assets'][existing_idx][keep]
                q['assets'][existing_idx]=asset;updated.append(asset_id)
            else:
                by_path[str(path)]=len(q['assets']);q['assets'].append(asset);imported.append(asset_id)
    else:
        for i,(path,existing_idx) in enumerate(to_process):
            if task:task.update(i/max(1,len(to_process))*95,f'导入素材 {i+1}/{len(to_process)} · {path.name}')
            try:
                fp,kind,meta=_probe_one(path)
                asset_id=q['assets'][existing_idx]['id'] if existing_idx is not None else uid()
                asset={'id':asset_id,'path':str(path),'name':path.name,'kind':kind,'fingerprint':fp,'tags':[],'description':'','excluded':False,'lut':'','grade':'none',**meta}
                if existing_idx is not None:
                    for keep in ('tags','description','excluded','lut','grade'):
                        if keep in q['assets'][existing_idx]:asset[keep]=q['assets'][existing_idx][keep]
                if existing_idx is not None:
                    q['assets'][existing_idx]=asset;updated.append(asset_id)
                else:
                    by_path[str(path)]=len(q['assets']);q['assets'].append(asset);imported.append(asset_id)
            except Cancelled:raise
            except Exception as exc:
                failures.append({'file':path.name,'path':str(path),'error':str(exc)[:300]})

    if added_roots:
        q['roots']=list(dict.fromkeys(list(q.get('roots',[]))+added_roots))
    if imported or updated or q.get('roots',[])!=p.get('roots',[]):
        q['status']='素材已就绪' if q.get('status')=='待导入' else q.get('status','素材已就绪')
        q['scan_errors']=failures
        saved=commit_change(p,q,f'导入素材 {len(imported)} 新增 / {len(updated)} 更新')
        revision=saved['revision']
    else:
        revision=p['revision']
    asset_map={a['id']:a for a in q['assets']}
    summary=[{'id':aid,'name':asset_map[aid]['name'],'kind':asset_map[aid]['kind'],'duration':round(float(asset_map[aid].get('duration',0)),3),'width':asset_map[aid].get('width',0),'height':asset_map[aid].get('height',0),'fps':round(float(asset_map[aid].get('fps',0)),3),'has_audio':bool(asset_map[aid].get('has_audio'))} for aid in imported+updated+skipped if aid in asset_map]
    return {'revision':revision,'imported':len(imported),'updated':len(updated),'reused':len(skipped),'analysis_reused':batch.reused,'total_assets':len(q['assets']),'assets':summary,'errors':failures}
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
def available_video_frames(asset, source_in, fps, speed=1.0):
    """Estimate the renderer's fps round=near EOF quantization, without padding.

    Rendering still verifies actual decoded frame counts. A rounded container
    duration is not permission to loop, time stretch or freeze a short source.
    """
    speed=float(speed)
    if not math.isfinite(speed) or speed<=0:return 0
    remaining=max(0.,float(asset['duration'])-float(source_in))
    return max(0,math.floor((remaining/speed)*fps+.5+1e-6))

def validate_plan(p):
    assets={a['id']:a for a in p['assets']};issues=[];total=0
    if p.get('score_automation'):
        from .score_mix import valid
        if not valid(p):
            issues.append({'severity':'review','code':'score_stale','text':'配乐或剪辑节奏已变化，本次不沿用旧分段音量，请去剪辑判断重新预检。'})
    width,height,fps=p.get('width',1920),p.get('height',1080),p.get('fps',30)
    valid_size=type(width) is int and type(height) is int and 160<=width<=7680 and 160<=height<=4320 and width%2==0 and height%2==0
    if not valid_size:
        issues.append({'severity':'error','text':'工程分辨率需为 160–7680 内的偶数宽高'})
    if type(fps) not in (int,float) or not math.isfinite(fps) or not 1<=fps<=120:
        issues.append({'severity':'error','text':'工程帧率需在 1 到 120 fps 之间'})
    if p.get('fit_mode','contain') not in ('contain','cover'):
        issues.append({'severity':'error','text':'工程默认画面适配模式仅支持 contain 或 cover'})
    if p.get('audio_mode','narration') not in ('narration','timeline','mixed'):
        issues.append({'severity':'error','text':'工程音轨模式仅支持 narration、timeline 或 mixed'})
    if p.get('color_grade') is not None:
        from .color_grade import validate_color_grade
        issues.extend(validate_color_grade(p.get('color_grade'),'工程全局调色'))
    cstyle=p.get('caption_style')
    if cstyle is not None:
        from . import caption_layout
        if caption_layout.fixed(p) and valid_size:
            from . import caption_fixed
            issues.extend(caption_fixed.check(p,p.get('captions',[])))
        else:
            issues.extend(caption_layout.style_issues(cstyle))
    prev_frames=0
    for i,s in enumerate(p['scenes']):
        a=assets.get(s.get('asset_id'));frames=int(s.get('frames',0));start=float(s.get('source_in',0));total+=frames
        speed=s.get('speed',1.0)
        if type(speed) not in (int,float) or not math.isfinite(speed) or not .25<=float(speed)<=4.0:
            issues.append({'severity':'error','text':f'镜头 {i+1} 变速倍率需在 0.25 到 4.0 之间'})
            speed=1.0
        else:
            speed=float(speed)
        if not a:issues.append({'severity':'error','text':f'镜头 {i+1} 缺少素材'})
        elif not Path(a['path']).is_file():issues.append({'severity':'error','text':f'镜头 {i+1} 原文件不可访问'})
        elif a['kind']=='audio':issues.append({'severity':'error','text':f'镜头 {i+1} 不能使用纯音频'})
        elif a['kind'] in ('video','graphic') and frames>available_video_frames(a,start,p['fps'],speed):issues.append({'severity':'error','text':f'镜头 {i+1} 超出素材可用帧数'})
        elif a['kind']=='image' and start!=0:issues.append({'severity':'error','text':f'镜头 {i+1} 图片入点必须是 0'})
        if frames<=0 or not math.isfinite(start) or start<0:issues.append({'severity':'error','text':f'镜头 {i+1} 时间范围无效'})
        if not -1<=float(s.get('exposure',0))<=1 or not .1<=float(s.get('saturation',1))<=2:issues.append({'severity':'error','text':f'镜头 {i+1} 调色参数超出范围'})
        if len(str(s.get('title','')))>28:issues.append({'severity':'error','text':f'镜头 {i+1} 标题应在 28 字以内'})
        fit=s.get('fit')
        if fit is not None and fit not in ('contain','cover'):issues.append({'severity':'error','text':f'镜头 {i+1} 画面适配模式无效'})
        zoom=s.get('zoom',1.0)
        if type(zoom) not in (int,float) or not math.isfinite(zoom) or not 1.0<=float(zoom)<=4.0:issues.append({'severity':'error','text':f'镜头 {i+1} 缩放倍率需在 1.0 到 4.0 之间'})
        if 'audio_enabled' in s and type(s['audio_enabled']) is not bool:issues.append({'severity':'error','text':f'镜头 {i+1} 原声开关必须是布尔值'})
        gain=s.get('audio_gain_db',0.0)
        if type(gain) not in (int,float) or not math.isfinite(gain) or not -60<=float(gain)<=12:issues.append({'severity':'error','text':f'镜头 {i+1} 原声音量需在 -60 到 12 dB 之间'})
        trans=s.get('transition_in')
        if trans is not None:
            if not isinstance(trans,dict) or trans.get('type','none') not in ('none','dissolve','fade_black','wipe_left','slide_left'):
                issues.append({'severity':'error','text':f'镜头 {i+1} 转场类型仅支持 none、dissolve、fade_black、wipe_left、slide_left'})
            elif trans.get('type','none')!='none':
                tdur=trans.get('duration',0.5)
                if type(tdur) not in (int,float) or not math.isfinite(tdur) or not 0.05<=float(tdur)<=2.0:
                    issues.append({'severity':'error','text':f'镜头 {i+1} 转场时长需在 0.05 到 2.0 秒之间'})
                elif frames>0 and round(float(tdur)*fps)>max(1,frames//2):
                    issues.append({'severity':'error','text':f'镜头 {i+1} 转场时长不能超过本镜头时长的一半'})
                elif trans.get('type') in ('dissolve','wipe_left','slide_left') and i>0 and prev_frames>0 and round(float(tdur)*fps)>max(1,prev_frames):
                    issues.append({'severity':'error','text':f'镜头 {i+1} 转场时长超出前一镜头可用帧数'})
        tout=s.get('transition_out')
        if tout is not None:
            if not isinstance(tout,dict) or tout.get('type','none') not in ('none','fade_black'):
                issues.append({'severity':'error','text':f'镜头 {i+1} 出画转场仅支持 none 或 fade_black'})
            elif tout.get('type','none')!='none':
                tdur=tout.get('duration',0.5)
                if type(tdur) not in (int,float) or not math.isfinite(tdur) or not 0.05<=float(tdur)<=2.0:
                    issues.append({'severity':'error','text':f'镜头 {i+1} 出画转场时长需在 0.05 到 2.0 秒之间'})
                elif frames>0 and round(float(tdur)*fps)>max(1,frames//2):
                    issues.append({'severity':'error','text':f'镜头 {i+1} 出画转场时长不能超过本镜头时长的一半'})
        motion=s.get('motion')
        if motion is not None:
            if not isinstance(motion,dict) or motion.get('kind','none') not in ('none','zoom_in','zoom_out','pan_left','pan_right'):
                issues.append({'severity':'error','text':f'镜头 {i+1} 运镜类型仅支持 none、zoom_in、zoom_out、pan_left、pan_right'})
            elif motion.get('kind','none')!='none':
                amt=motion.get('amount',0.15)
                if type(amt) not in (int,float) or not math.isfinite(amt) or not 0.02<=float(amt)<=0.5:
                    issues.append({'severity':'error','text':f'镜头 {i+1} 运镜幅度需在 0.02 到 0.5 之间'})
        overlays=s.get('overlays')
        if overlays is not None:
            if not isinstance(overlays,list) or len(overlays)>8:
                issues.append({'severity':'error','text':f'镜头 {i+1} 画中画/贴纸叠层最多 8 项'})
            else:
                scene_dur=frames/max(fps,1)
                for oi,ov in enumerate(overlays):
                    if not isinstance(ov,dict):
                        issues.append({'severity':'error','text':f'镜头 {i+1} 叠层 {oi+1} 格式无效'});continue
                    oa=assets.get(ov.get('asset_id'))
                    if not oa or oa['kind'] not in ('image','video') or not Path(oa['path']).is_file():
                        issues.append({'severity':'error','text':f'镜头 {i+1} 叠层 {oi+1} 引用的图片或视频素材不可用'});continue
                    ox,oy,ow,oh=ov.get('x',0),ov.get('y',0),ov.get('w',0.3),ov.get('h',0.3)
                    op=ov.get('opacity',1.0)
                    os0=ov.get('start',0.0);os1=ov.get('end',scene_dur)
                    oin=ov.get('source_in',0.0)
                    if not all(type(v) in (int,float) and math.isfinite(v) for v in (ox,oy,ow,oh,op,os0,os1,oin)):
                        issues.append({'severity':'error','text':f'镜头 {i+1} 叠层 {oi+1} 坐标或时间参数无效'});continue
                    if not (0<=ox<1 and 0<=oy<1 and 0<ow<=1 and 0<oh<=1 and 0<op<=1):
                        issues.append({'severity':'error','text':f'镜头 {i+1} 叠层 {oi+1} 位置、尺寸或透明度超出范围'});continue
                    if not (0<=os0<os1<=scene_dur+0.05) or oin<0:
                        issues.append({'severity':'error','text':f'镜头 {i+1} 叠层 {oi+1} 显示时间超出本镜头'});continue
                    if oa['kind']=='video' and oin+(os1-os0)>oa.get('duration',0)+0.05:
                        issues.append({'severity':'error','text':f'镜头 {i+1} 叠层 {oi+1} 超出视频素材时长'});continue
                    if 'audio_enabled' in ov and type(ov['audio_enabled']) is not bool:
                        issues.append({'severity':'error','text':f'镜头 {i+1} 叠层 {oi+1} 原声开关必须是布尔值'});continue
                    ogain=ov.get('audio_gain_db',0.0)
                    if type(ogain) not in (int,float) or not math.isfinite(ogain) or not -60<=float(ogain)<=12:
                        issues.append({'severity':'error','text':f'镜头 {i+1} 叠层 {oi+1} 原声音量需在 -60 到 12 dB 之间'});continue
                    bw=ov.get('border_width',0)
                    if type(bw) not in (int,float) or not 0<=float(bw)<=20:
                        issues.append({'severity':'error','text':f'镜头 {i+1} 叠层 {oi+1} 边框宽度需在 0 到 20 之间'});continue
                    bc=ov.get('border_color')
                    if bc is not None and (not isinstance(bc,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',bc)):
                        issues.append({'severity':'error','text':f'镜头 {i+1} 叠层 {oi+1} 边框颜色需为 #RRGGBB'});continue
        if s.get('color_grade') is not None:
            from .color_grade import validate_color_grade
            issues.extend(validate_color_grade(s.get('color_grade'),f'镜头 {i+1} 调色'))
        has_log_fix=bool(a and a.get('lut')) or bool((s.get('color_grade') or {}).get('lut')) or bool((p.get('color_grade') or {}).get('lut')) or ((s.get('color_grade') or {}).get('log_profile','none') not in ('','none')) or ((p.get('color_grade') or {}).get('log_profile','none') not in ('','none'))
        if a and a.get('log_profile') in ['dlog','dlog2','dlog_m','slog3','apple_log'] and not has_log_fix:issues.append({'severity':'review','text':f'镜头 {i+1} 是 Log 素材，尚未指定还原 LUT 或 log_profile'})
        prev_frames=frames
    duration=total/p['fps'] if p.get('fps',30)>0 else 0
    if p.get('audio_mode','narration')!='timeline' and p['voice_duration'] and abs(duration-p['voice_duration'])>.1:issues.append({'severity':'error','text':f'画面 {duration:.2f} 秒与口播 {p["voice_duration"]:.2f} 秒不一致'})
    if not p['scenes']:issues.append({'severity':'error','text':'时间线为空，请先生成剪辑方案'})
    if p.get('sound_design') and p.get('audio_mode')!='mixed':
        from .sound_design import current_design
        if not current_design(p):issues.append({'severity':'error','text':'已应用的音效方案已过期，请重新生成并应用，或先停用音效方案'})
    for c in p['captions']:
        if not all(math.isfinite(float(c[k])) for k in ['start','end']) or c['end']<=c['start'] or c['end']>duration+.1 or c['start']<0:issues.append({'severity':'error','text':'字幕时间无效或超出时间线'});break
    from .editorial import editorial_issues
    issues.extend(editorial_issues(p))
    from .narration import compilation_issues
    if p.get('audio_mode','narration')=='narration':issues.extend(compilation_issues(p))
    draft=p.get('narration_draft')
    if draft and p.get('audio_mode','narration')=='narration':
        if draft.get('ready_to_compile') is False:
            issues.append({'severity':'error','code':'narration_draft_incomplete','text':'口播仍是分批草案；完成全篇选段并 finalize 后再编译导出。'})
        elif (p.get('voice_compilation') or {}).get('plan_id')!=draft['id']:
            issues.append({'severity':'error','code':'narration_draft_uncompiled','text':'当前口播方案尚未生成音轨，请执行 narration_compile；不能沿用旧音轨导出新选段。'})
    return issues
