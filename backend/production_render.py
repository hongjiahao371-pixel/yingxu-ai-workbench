"""Workbench-owned finishing engine. No subprocess executes project source code."""
from __future__ import annotations
import copy,json,re,subprocess
from pathlib import Path
from fractions import Fraction
from collections import Counter
import cv2,numpy as np
from scipy.ndimage import gaussian_filter1d
from . import core,media,production as pr,production_graphics as graphics,runtime,render_engine,render_identity

def sources(m):
    groups={g['id']:g for g in m.get('continuity_groups',[])};result={}
    for s in m['scenes']:
        k=s.get('base_group',s['index'])
        if k in result:continue
        row=copy.deepcopy(s)
        if k in groups:
            g=groups[k];row.update(index=k,source_in=g['source_in'],start_frame=g['start_frame'],end_frame=g['end_frame'])
        result[k]=row
    return result

def base_key(m,s):
    a=m['assets'][s['asset']]
    d=next(x for x in m['dependencies'] if x['path']==str(Path(a['path']).resolve()))
    lut=a.get('lut') or m.get('lut')
    data={'engine':pr.ENGINE,'source':d,'asset':a,'source_in':s['source_in'],'frames':s['end_frame']-s['start_frame'],'crop':s.get('crop'),'lut':next(x for x in m['dependencies'] if x['path']==str(Path(lut).resolve())) if lut else None}
    if 'fit' in s:data['fit']=s['fit']
    if a.get('kind')=='image':data['still_compositor']=1
    data['visual_renderer']=render_identity.signature()
    data['encoding']=render_engine.profile(18 if a.get('kind')=='graphic' else 15)
    return pr.digest(data)

def verify_clip(path,n):
    data=json.loads(media.run(['ffprobe','-v','error','-select_streams','v:0','-show_streams','-of','json',path],timeout=60));s=data['streams'][0]
    # Concat demuxer rounds segment timestamps to microseconds, then MP4 to
    # 1/15360. This changes the average rational by one tick, not a frame.
    tick=float(Fraction(s.get('time_base','1/15360')))
    if (s['width'],s['height'],int(s.get('nb_frames',-1)))!=(1920,1080,n) or abs(float(Fraction(s.get('avg_frame_rate','0/1')))-30)>.0001 or abs(float(s.get('duration',0))-n/30)>max(2*tick,.002):raise ValueError('底片/导出的帧数、尺寸或帧率不一致：'+str(path))

def grade_filter(g,lut):
    if g['profile']=='neutral':
        filters=[]
        if lut:
            path=Path(lut).as_posix().replace(':',r'\:').replace("'",r"'\''")
            filters.append(f"lut3d=file='{path}':interp=tetrahedral")
        if g.get('denoise'):filters.append('hqdn3d=1.2:1.2:2:2')
        r,green,b=g['rgb_gains'];filters.append(f'colorchannelmixer=rr={r}:gg={green}:bb={b}')
        delta=g['midtone_delta']
        if delta:
            points=' '.join(f'{x}/{max(0,min(1,x+delta*4*x*(1-x))):.6f}' for x in [0,.05,.12,.25,.5,.75,.9,1])
            filters.append(f"curves=all='{points}'")
        filters.append(f"eq=brightness={g.get('brightness',0)}:saturation={g['saturation']}")
        return ','.join(filters)
    if g['profile']=='dlog2':
        # FFmpeg filter quoting, not shell quoting. No shell is used.
        path=Path(lut).as_posix().replace('\\','/').replace(':',r'\:').replace("'",r"'\''")
        base=f"lut3d=file='{path}':interp=tetrahedral,colorchannelmixer=rr=1.012:gg=1.0:bb=1.018,curves=all='0/0 0.05/0.058 0.12/0.165 0.25/0.34 0.5/0.62 0.75/0.84 1/0.99',eq=saturation=0.95"
    elif g['profile']=='test':base="curves=all='0/0 0.10/0.12 0.25/0.29 0.5/0.56 0.75/0.81 1/0.99',eq=saturation=0.96"
    else:base="curves=all='0/0 0.05/0.055 0.12/0.15 0.25/0.30 0.5/0.575 0.75/0.82 1/0.99',eq=saturation=0.98"
    r,gain,b=g['rgb_gains'];delta=g['midtone_delta']
    points=' '.join(f'{x:.3f}/{max(0,min(.995,x+delta*4*x*(1-x))):.5f}' for x in [0,.05,.12,.25,.5,.75,.9,1])
    return base+f",colorchannelmixer=rr={r}:gg={gain}:bb={b},curves=all='{points}',eq=saturation={g['saturation']}"

COLOR=['-color_range','tv','-colorspace','bt709','-color_trc','bt709','-color_primaries','bt709','-bsf:v','h264_metadata=video_full_range_flag=0:colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1','-video_track_timescale','15360']

@render_engine.render_session
def pipe_frames(out,frames,n,task,fmt='rgb24',quality=18):
    args=['ffmpeg','-hide_banner','-v','error','-y','-threads','2','-filter_threads','2','-f','rawvideo','-pixel_format',fmt,'-video_size','1920x1080','-framerate','30','-i','pipe:0','-an','-frames:v',str(n),'-vf','scale=out_color_matrix=bt709:out_range=tv,format=yuv420p',*render_engine.arguments(quality),'-g','60','-pix_fmt','yuv420p',*COLOR,'-movflags','+faststart',str(out)]
    with out.with_suffix('.log').open('wb') as log:
        proc=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=log,creationflags=media.FLAGS);task.process=proc;count=0
        try:
            for frame in frames:
                task.check();proc.stdin.write(frame.tobytes());count+=1
            proc.stdin.close();code=proc.wait();task.check()
            if code or count!=n:raise ValueError('精剪画面编码失败或缺帧')
        except BaseException:
            proc.kill();proc.wait();raise
        finally:
            try:
                if not proc.stdin.closed:proc.stdin.close()
            except OSError:pass
            if task.process is proc:task.process=None

def subpixel(src,out,task):
    cap=cv2.VideoCapture(str(src));n=int(cap.get(cv2.CAP_PROP_FRAME_COUNT));prev=None;vel=[]
    try:
        for _ in range(n):
            task.check();ok,im=cap.read()
            if not ok:raise ValueError('亚像素增稳分析缺帧')
            g=cv2.cvtColor(cv2.resize(im,(512,288)),cv2.COLOR_BGR2GRAY)
            if prev is not None:
                pts=cv2.goodFeaturesToTrack(prev,240,.012,8,blockSize=7);vec=np.zeros(3)
                if pts is not None and len(pts)>12:
                    nxt,st,err=cv2.calcOpticalFlowPyrLK(prev,g,pts,None,winSize=(15,15),maxLevel=3,criteria=(3,20,.02));mask=(st.ravel()==1)&(err.ravel()<25)
                    if mask.sum()>12:
                        mat,ins=cv2.estimateAffinePartial2D(pts[mask],nxt[mask],method=cv2.RANSAC,ransacReprojThreshold=1.6,maxIters=300)
                        if mat is not None and ins.mean()>.6:vec[:2]=mat@np.array([256,144,1])-np.array([256,144]);vec[2]=np.arctan2(mat[1,0],mat[0,0])
                vel.append(vec)
            prev=g
    finally:cap.release()
    path=np.vstack([np.zeros(3),np.cumsum(vel,axis=0)]) if vel else np.zeros((1,3));corr=gaussian_filter1d(path,sigma=7,axis=0,mode='nearest')-path
    corr[:,:2]=np.clip(corr[:,:2]*3.75,-20,20);corr[:,2]=np.clip(corr[:,2],-.018,.018)
    def frames():
        cap=cv2.VideoCapture(str(src));center=np.array([960.,540.]);scale=1.035
        try:
            for dx,dy,angle in corr:
                task.check();ok,im=cap.read()
                if not ok:raise ValueError('亚像素增稳输出缺帧')
                mat=np.array([[np.cos(angle),-np.sin(angle)],[np.sin(angle),np.cos(angle)]])*scale
                yield cv2.warpAffine(im,np.column_stack([mat,center-mat@center+np.array([dx,dy])*scale]),(1920,1080),flags=cv2.INTER_CUBIC,borderMode=cv2.BORDER_REFLECT_101)
        finally:cap.release()
    pipe_frames(out,frames(),n,task,'bgr24',15)

@render_engine.render_session
def make_base(m,s,folder,task):
    key=base_key(m,s);cache=folder/key;cache.mkdir(parents=True,exist_ok=True);out=cache/'base.mp4';receipt=cache/'verified.json';n=s['end_frame']-s['start_frame']
    if out.exists() and receipt.exists():
        r=json.loads(receipt.read_text('utf8'))
        if r['sha256']==pr.sha(out):return out,'cache'
    reused=m.get('reused_bases',{}).get(str(s['index']))
    if reused and reused['key']==key:
        if pr.stamp(reused['path'])!={k:reused[k] for k in ('path','size','mtime_ns')} or pr.sha(reused['path'])!=reused['sha256']:raise ValueError('已接入的调色底片发生变化，请重新接入或关闭沿用底片')
        verify_clip(reused['path'],n);return Path(reused['path']),'existing_base'
    a=m['assets'][s['asset']];mode=a['grade']['stabilization'];raw=cache/'grading.mp4';tmp=cache/'base.pending.mp4'
    if a.get('kind')=='graphic':
        from .generated_graphics import Renderer
        renderer=Renderer(a['graphic_spec']);first=round(s['source_in']*30)
        pipe_frames(tmp,(renderer.frame(first+i) for i in range(n)),n,task)
        verify_clip(tmp,n);task.check();tmp.replace(out);core.write_json(receipt,{'key':key,'sha256':pr.sha(out),'frames':n})
        return out,'built_from_graphic'
    src=['-ss',str(s['source_in']),'-i',a['path']]
    if a.get('kind')=='image':
        # Dropping an alpha channel in FFmpeg reveals RGB stored in fully
        # transparent pixels. Flatten explicitly against the video matte.
        from PIL import Image
        with Image.open(a['path']) as image:
            image=image.convert('RGBA');matte=Image.new('RGBA',image.size,(0,0,0,255))
            Image.alpha_composite(matte,image).convert('RGB').save(cache/'still.png')
        src=['-loop','1','-framerate','30','-i',str(cache/'still.png')]
    crop=('crop='+':'.join(map(str,s['crop']))+',') if s.get('crop') else ''
    scale='scale=1920:1080:flags=lanczos'
    if s.get('fit')=='contain':scale+=':force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2'
    vf='setpts=PTS-STARTPTS,fps=30,'+crop+scale+',setsar=1'
    prefix=['ffmpeg','-nostdin','-y','-hide_banner','-v','error','-threads','2','-filter_threads','2']
    if mode=='vidstab':
        trf=(cache/'motion.trf').as_posix().replace(':',r'\:').replace("'",r"'\''")
        media.run(prefix+src+['-vf',vf+f",vidstabdetect=shakiness=5:accuracy=12:stepsize=8:mincontrast=0.07:result='{trf}'",'-frames:v',str(n),'-an','-f','null','-'],task,1800)
        vf+=f",vidstabtransform=input='{trf}':smoothing=24:optalgo=gauss:maxshift=90:maxangle=0.035:crop=black:optzoom=1:zoom=1.5:interpol=bicubic"
    vf+=','+grade_filter(a['grade'],a.get('lut') or m.get('lut'))+',scale=out_color_matrix=bt709:out_range=tv,format=yuv420p'
    media.run(prefix+src+['-vf',vf,'-frames:v',str(n),'-an',*render_engine.arguments(15),'-pix_fmt','yuv420p','-colorspace','bt709','-color_trc','bt709','-color_primaries','bt709','-video_track_timescale','15360',raw if mode=='subpixel' else tmp],task,1800)
    if mode=='subpixel':subpixel(raw,tmp,task)
    verify_clip(tmp,n);task.check();tmp.replace(out);core.write_json(receipt,{'key':key,'sha256':pr.sha(out),'frames':n})
    return out,'built_from_source'

@render_engine.render_session
def render(pid,task,start=0,seconds=None,rebuild_bases=False):
    p=core.get_project(pid);check=pr.status(p,True)
    if p.get('suspended_sound_design'):raise ValueError('声音方案仍在暂存，请先恢复或明确替换声音方案后再导出')
    if not check.get('ready'):raise ValueError('精剪计划不能导出：'+'；'.join(check.get('issues',[])))
    m=copy.deepcopy(p['production']['plan']);pr.validate(m,p)
    check_project=copy.deepcopy(p);check_project['audio_mode']='mixed';check_project['mix_path']=m['audio']
    errors=[x for x in media.validate_plan(check_project) if x['severity']=='error']
    if errors:raise ValueError(errors[0]['text'])
    if rebuild_bases:m.pop('reused_bases',None)
    total=m['total_frames'];lo=max(0,round(start*30));hi=min(total,lo+round(seconds*30)) if seconds is not None else total
    if lo>=hi:raise ValueError('预览范围无效')
    eid=core.uid();folder=core.project_dir(pid)/'renders'/eid;folder.mkdir(parents=True)
    cache=core.project_dir(pid)/'production_cache'
    if rebuild_bases:cache=folder/'fresh_bases'
    bases=sources(m);selected=[s for s in m['scenes'] if s['start_frame']<hi and s['end_frame']>lo];clips=[];records=[]
    from . import render_resume
    chunks=folder/'fresh_chunks' if rebuild_bases else core.project_dir(pid)/'composition_cache'
    base_hashes={}
    for i,s in enumerate(selected):
        task.check();task.update(2+80*i/len(selected),f'精剪镜头 {i+1}/{len(selected)}：调色、增稳与标识')
        b=bases[s.get('base_group',s['index'])];base,origin=make_base(m,b,cache,task)
        a0=max(0,lo-s['start_frame']);a1=min(s['end_frame'],hi)-s['start_frame'];out=folder/f'{s["index"]:03}.mp4'
        def frames():
            cap=cv2.VideoCapture(str(base));cap.set(cv2.CAP_PROP_POS_FRAMES,s.get('base_start_frame',0)+a0)
            layout=graphics.prepare(s,m['captions'],m.get('caption_suppression',[]),m.get('label_style'),m.get('caption_size',42),m.get('caption_style'))
            try:
                for fi in range(a0,a1):yield graphics.frame(s,layout,cap,fi,len(m['scenes']))
            finally:cap.release()
        from .production_privacy import binding
        if str(base) not in base_hashes:base_hashes[str(base)]=pr.sha(base)
        identity=render_resume.key(m,s,a0,a1,base_hashes[str(base)])
        out,reused=render_resume.chunk(chunks,identity,a1-a0,lambda dest:pipe_frames(dest,frames(),a1-a0,task),verify_clip,task)
        clips.append((out,a1-a0));records.append({'scene':s['index'],'composition_reused':reused,'composition_key':identity,'base_origin':origin,'base_key':base_key(m,b),'frames':a1-a0,'redactions':len((s.get('redactions') or {}).get('regions',[])),'privacy_binding':binding(m,s)})
    task.update(85,'复制已确认声音并合成成片')
    def concat_path(path):return path.resolve().as_posix().replace("'", "'\\''")
    listing=folder/'concat.txt';listing.write_text('\n'.join(f"file '{concat_path(c)}'\nduration {n/30:.9f}" for c,n in clips),'utf8')
    name=f'{re.sub(r"[^\w\u4e00-\u9fff-]","_",p["name"])[:50]}_r{p["revision"]}_{"预览" if seconds is not None else "成片"}.mp4';out=folder/name
    # Arbitrary previews require sample-accurate trimming; full exports copy AAC.
    audio=['-i',m['audio']] if lo==0 and hi==total else ['-ss',str(lo/30),'-i',m['audio']]
    codec=['-c:a','copy'] if lo==0 and hi==total else ['-c:a','aac','-b:a','320k','-ar','48000']
    media.run(['ffmpeg','-v','error','-y','-f','concat','-safe','0','-i',listing,*audio,'-map','0:v:0','-map','1:a:0','-c:v','copy',*codec,'-t',(hi-lo)/30,'-map_metadata','-1','-metadata','comment='+m.get('credit',''),'-movflags','+faststart',out],task,600)
    task.update(92,'检查全部视频帧、声音和文件完整性');verify_clip(out,hi-lo)
    media.run(['ffmpeg','-v','error','-xerror','-i',out,'-f','null','-'],task,1800)
    audio_equal=None
    if lo==0 and hi==total:
        def audio_hash(path):return pr.hashlib.sha256(media.run(['ffmpeg','-v','error','-i',path,'-map','0:a:0','-c:a','copy','-f','adts','-'],task,120)).hexdigest()
        audio_equal=audio_hash(out)==audio_hash(m['audio'])
        if not audio_equal:raise ValueError('声音逐包复制校验失败')
    if pr.dependency_check(m):raise ValueError('导出过程中制作依赖发生变化，结果未登记')
    task.check();latest=core.get_project(pid)
    if latest['revision']!=p['revision']:raise ValueError('导出过程中项目版本变化，结果未登记')
    report={'encoding':render_engine.profile(),'engine':pr.ENGINE,'renderer_build':runtime.BUILD_ID,'rendered_from_revision':p['revision'],'plan_digest':p['production']['plan_digest'],'frames':hi-lo,'full_decode':True,'audio_bitstream_identical':audio_equal,'records':records,'limits':'自动技术检查与真实抽帧；不代表完整耳听或审美验收','sha256':pr.sha(out)}
    core.write_json(folder/'production.json',m);core.write_json(folder/'quality.json',report)
    entry={'id':eid,'path':str(out),'name':name,'created':core.now(),'revision':p['revision'],'kind':'片段预览' if seconds is not None else '完整成片','start':lo/30,'duration':(hi-lo)/30,'engine':pr.ENGINE,'quality':str(folder/'quality.json'),'sha256':report['sha256'],
        'checks':{'video_encoder':render_engine.selected()['codec'],'frames':hi-lo,'full_decode':True,'audio_bitstream_identical':audio_equal,'composition_reused':sum(r['composition_reused'] for r in records),'composition_total':len(records),'base_sources':dict(Counter(r['base_origin'] for r in records))}}
    latest['exports'].append(entry);latest['status']='精剪预览已生成' if seconds is not None else '精剪成片已导出';core.save_project(latest);return entry
