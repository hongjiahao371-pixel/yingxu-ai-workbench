"""Sample local sources by presentation time. Subject boxes indicate activity, not object masks."""
import math
from pathlib import Path
import cv2
import numpy as np
from . import local_clip
from .render_probe import inspect_render

def read_frames(path,start,end,hz,limit):
    import av
    if not all(math.isfinite(x) for x in (start,hz)) or start<0 or not 0<hz<=30 or not 1<=limit<=600:
        raise ValueError('抽样范围无效')
    f=Path(path)
    if not f.is_file():raise ValueError('需要可读的本地文件')
    with av.open(str(f),options={'protocol_whitelist':'file'}) as c:
        stream=c.streams.video[0];stream.thread_type='AUTO';stream.codec_context.thread_count=5
        length=float(stream.duration*stream.time_base) if stream.duration else (c.duration or 0)/1e6
        end=min(length,end) if length and end is not None else end or length
        if not math.isfinite(end) or end<=start:raise ValueError('没有可分析的时间范围')
        dt=max(1/hz,(end-start)/limit)
        frames=[];times=[];first=stream.start_time or 0
        if start>0:c.seek(int(start/stream.time_base)+first,stream=stream)
        at=start
        def stream_frames():
            if dt<=1.5:
                yield from c.decode(stream)
                return
            for i in range(limit):
                target=start+i*dt
                if target>=end:return
                c.seek(int(target/stream.time_base)+first,stream=stream)
                for frame in c.decode(stream):
                    if frame.pts is not None and float((frame.pts-first)*stream.time_base)+1e-5>=target:
                        yield frame
                        break
        for frame in stream_frames():
            if frame.pts is None:continue
            t=float((frame.pts-first)*stream.time_base)
            if t>=end:break
            if t+1e-5<at:continue
            ratio=384/max(frame.width,frame.height)
            img=frame.reformat(width=max(2,round(frame.width*ratio)),height=max(2,round(frame.height*ratio)),format='bgr24').to_ndarray()
            rot=int(getattr(frame,'rotation',0) or 0)
            if rot:img=np.ascontiguousarray(np.rot90(img,(rot//90)%4))
            times.append(round(t,4));frames.append(img)
            if len(times)>=limit:break
            at+=dt

        return frames,times,end

def features(prev,gray):
    h,w=gray.shape
    motion=drift=0.;box=[]
    if prev is not None and gray.shape==prev.shape:
        (x,y),conf=cv2.phaseCorrelate(prev.astype('float32'),gray.astype('float32'))
        if conf>.22 and abs(x)<w*.13 and abs(y)<h*.13:
            drift=math.hypot(x,y)/w
            prev=cv2.warpAffine(prev,np.float32([[1,0,x],[0,1,y]]),(w,h),borderMode=cv2.BORDER_REPLICATE)
        delta=cv2.absdiff(gray,prev)
        mask=cv2.morphologyEx((delta>18).astype('uint8'),cv2.MORPH_OPEN,np.ones((3,3),np.uint8))
        motion=float(mask.mean())
        if .002<motion<.55:
            groups=cv2.findContours(cv2.dilate(mask,np.ones((9,9),np.uint8)),cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[0]
            if groups:
                a,b,c,d=cv2.boundingRect(max(groups,key=cv2.contourArea))
                box=[round(v,3) for v in (a/w,b/h,c/w,d/h)]
    sharp=float(cv2.Laplacian(gray,cv2.CV_32F).std())
    clip=float(((gray<6)|(gray>249)).mean())
    return dict(motion=round(motion,4),drift=round(drift,4),subject=box,sharp=round(sharp,2),clipped=round(clip,3))

def _describe(scores):
    if not scores:return ''
    tags=[]
    for group,choices in scores.items():
        order=sorted(choices,key=choices.get,reverse=True)
        if len(order)<2:continue
        a,b=order[:2]
        if choices[a]<.245 or choices[a]-choices[b]<.013:continue
        if a=='摄像头' and choices[a]<.288:continue
        if group=='面部线索' and choices[a]-choices[b]<.019:continue
        if group in ('面部线索','猫的姿态'):
            things=scores.get('器材',{})
            if things.get('宠物',0)<max(.24,max(things.values(),default=0)-.005):continue
        tags.append((choices[a],a))
    return ' / '.join(x[1] for x in sorted(tags,reverse=True)[:2])

def summarize(rows,end):
    ref=max(1.,np.percentile([r['sharp'] for r in rows],75))
    for i,r in enumerate(rows):
        q=94-max(0,1-r['sharp']/ref)*49-min(20,r['drift']*380)-min(19,r['motion']*75)-min(38,r['clipped']*120)
        r['quality']=max(0,round(q))
        r['phase']='运动' if r['motion']>.019 else '落定' if i and rows[i-1]['motion']>.019 else '平稳'
    wins=[]
    for i,r in enumerate(rows):
        if i and r['t']-rows[i-1]['t']<.7 and r['t']-wins[-1]['start']<.79 and r['phase']!='落定':continue
        win=[x for x in rows[i:] if x['t']<r['t']+1.55]
        pick=max(win,key=lambda a:a['motion'])
        phase='落定' if r['phase']=='落定' else pick['phase']
        score=round(float(np.mean([x['quality'] for x in win])))
        focus='相对细节偏弱' if r['sharp']<.66*ref else '细节稳定' if score>80 else '检查运动与明暗'
        hint=_describe(win[len(win)//2].get('scores'))
        wins.append(dict(start=r['t'],end=round(min(end,r['t']+1.55),4),phase=phase,
                         quality=score,subject=pick['subject'],detail=focus+(' · 视觉候选 '+hint if hint else '')))
    return wins

def scan(path,start=0.,end=None,hz=6,limit=120,bank=None,semantic=True):
    notes=[]
    frames,times,stop=read_frames(path,start,end,hz,limit)
    if not times:return dict(samples=0,windows=[],notes=['未解码出可用样本'],rows=[])
    scores=[{} for _ in frames]
    if semantic:
        try:
            model=local_clip.get()
            if model:scores=model.classify(frames,bank)
            else:notes.append('未装本地视觉权重，仅做时序与画质分析')
        except Exception as ex:notes.append('视觉候选不可用，保留时序与画质分析 '+type(ex).__name__)
    prev=None;rows=[]
    for t,f,s in zip(times,frames,scores):
        gray=cv2.cvtColor(f,cv2.COLOR_BGR2GRAY)
        rows.append(dict(t=t,scores=s,**features(prev,gray)));prev=gray
    notes.append('方框表示主要变化区域。视觉候选按抽样画面比较，不能单独确认物体、表情或行为。')
    return dict(samples=len(times),semantic=bool(scores[0]),windows=summarize(rows,stop),notes=notes,rows=rows)
