"""Prefer settled intervals in an explicitly interchangeable screen recording."""
from copy import deepcopy
import math
from statistics import median

def detail(bgr, region):
    import cv2, numpy as np
    x,y,r,b=region
    if not (0<=x<r<=1 and 0<=y<b<=1):
        raise ValueError('阅读区域必须位于画面内')
    h,w=bgr.shape[:2]
    window=bgr[round(h*y):round(h*b),round(w*x):round(w*r)]
    if min(window.shape[:2])<12:return None
    gray=cv2.cvtColor(cv2.resize(window,(72,96),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY)
    if gray.std()<2:return None
    return round(float(np.mean(np.abs(cv2.Laplacian(gray,cv2.CV_32F)))),3)

def index(path,region,start,end,step=.1):
    import av
    from pathlib import Path
    if not 0<=start<end or not .04<=step<=.5:raise ValueError('需指定有效的源片区间和采样周期')
    values=[]
    with av.open(str(Path(path).resolve(strict=True)),options={'protocol_whitelist':'file'}) as media:
        stream=media.streams.video[0]
        origin=stream.start_time or 0
        media.seek(int(start/float(stream.time_base))+origin,stream=stream)
        at=start
        for frame in media.decode(stream):
            if frame.pts is None:continue
            t=(frame.pts-origin)*float(stream.time_base)
            if t>=end:break
            if t<at:continue
            d=detail(frame.to_ndarray(format='bgr24'),region)
            values.append([round(t,4),d])
            at+=step
    return dict(region=region,step=step,samples=values)

def quality(record,at,length):
    if length<.45:return None
    end=at+length
    frames=[(t,d) for t,d in record['samples'] if at<=t<end and d is not None and math.isfinite(d)]
    if len(frames)<max(4,.70*length/record['step']):return None
    tail=[d for t,d in frames if t>=end-min(length*.65,.65)]
    if len(tail)<3:return None
    ordered=sorted(d for _,d in frames)
    return round(.4*ordered[len(ordered)//4]+.35*median(tail)+.25*min(tail),3)

def refine(cfg,u,seg):
    from . import auto_director as ad, editorial_balance as eb
    out=deepcopy(seg);logs=[]
    if u.get('locked') or u.get('preserve_shots') or seg.get('locked') or u.get('events'):return out,logs
    for i,(l,r,x) in enumerate(ad.spans(seg['shots'])):
        asset=cfg['assets'][x[0]]
        record=asset.get('screen_detail')
        if not record or not asset.get('screen') or asset.get('locked') or not asset.get('settle_ok'):continue
        if asset.get('still') or asset.get('role_bounds') or asset.get('moments'):continue
        if any(y[0]==x[0] for j,y in enumerate(out['shots']) if j!=i):continue
        d=x[2]*x[3]/cfg['fps']
        a,b=asset.get('subject_range',[asset['start'],asset['end']])
        old=quality(record,x[1],d)
        if old is None:continue
        pool=[]
        for t,_ in record['samples']:
            if not max(a,asset['start'])<=t<=min(b,asset['end'])-d:continue
            q=quality(record,t,d)
            if q is not None and q>old*1.2 and q>old+.65:pool.append((q,-abs(x[1]-t),t))
        for q,_,t in sorted(pool,reverse=True)[:4]:
            trial=deepcopy(out);trial['shots'][i][1]=t
            if eb.safe(cfg,u,out,trial):
                logs.append(dict(kind='屏幕细节',action='apply',frame=l,text=f'同一屏幕源片从 {x[1]:.2f} 秒移至 {t:.2f} 秒，阅读区细节指标 {old:g} → {q:g}。正文仍需回看'))
                out=trial
                break
    return out,logs
