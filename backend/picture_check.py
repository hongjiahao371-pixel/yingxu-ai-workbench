"""Non-destructive, timecode-based review of real exports and source media."""
from __future__ import annotations
import bisect
import hashlib
import json
from pathlib import Path
import numpy as np

from . import core, media, picture_metrics

VERSION=1
SCOPE=('逐帧解码，按视频时间戳定位。在缩小的画面上避开大部分底部字幕，检查清晰度变化、'
       '机位抖动、停顿、同机位景别突跳和闪帧。主动推拉、定格、转场和浅景深也可能触发提示，'
       '请回放确认。不会自动改片。')


def _groups(mask):
    """Maximal runs of true values, exclusive right bound."""
    edges=np.flatnonzero(np.diff(np.r_[False,mask,False]))
    return zip(edges[::2],edges[1::2])


def detect(metrics,pts,fps,duration,boundaries=()):
    if not len(pts) or len(pts)!=len(metrics):
        raise ValueError('没有完整的视频帧记录')
    delta,active,back,clarity,texture,x,y,fit,scale=metrics.T
    n=len(pts)
    events=[]
    def add(kind,i,j,peak,detail,score):
        events.append(dict(kind=kind,start=round(float(pts[i]),5),
                           end=round(float(pts[j]) if j<n else duration,5),
                           peak=round(float(pts[peak]),5),frame=int(peak),detail=detail,
                           score=min(100,max(1,round(float(score))))))
    # First check both sides of hard cuts. A single stray frame and an
    # accidental scale change must remain discoverable even at an edit point.
    flash=np.zeros(n,dtype=bool)
    for i in np.flatnonzero((delta[1:-1]>18)&(delta[2:]>18))+1:
        if back[i+1]<.24*min(delta[i],delta[i+1]):
            flash[i]=True
            add('flash',i,i+1,i,'单帧突变后回到原画面，逐帧确认是否夹入了其他镜头。',94)
    for i in np.flatnonzero(scale):
        if i==0 or i+1>=n or flash[i-1:i+2].any():
            continue
        if max(delta[i-1],delta[i+1])>delta[i]*.52:
            continue
        direction='放大' if scale[i]>0 else '缩小'
        add('stutter',i-1,i+1,i,f'同机位画面在相邻帧突然{direction}约 {abs(scale[i])*100:.1f}%，核对剪点两侧的景别和动作。',92)
    edits=np.zeros(n,dtype=bool)
    edits[0]=True
    edits[(delta>19)&((fit<.45)|(delta>31))]=True
    edits[scale!=0]=True
    for seconds in boundaries:
        index=int(np.searchsorted(pts,seconds-.35/fps))
        if 0<index<n:
            edits[index]=True
    starts=np.flatnonzero(edits)
    win=max(8,round(fps*.9))
    # Only compare acceleration between frames with broadly supported tracks.
    valid=(fit>=.53)&(np.roll(fit,1)>=.53)&~edits&~np.roll(edits,1)
    accel=np.hypot(np.diff(x,prepend=x[0]),np.diff(y,prepend=y[0]))
    accel[~valid]=0
    for left,right in zip(starts,np.r_[starts[1:],n]):
        left,right=int(left),int(right)
        if right-left<max(6,round(fps*.25)):
            continue
        # Compare to this scene's own crisp frames, never to a neighbouring
        # screen recording. Require some underlying structure and sustained loss.
        sl=slice(left,right)
        q=clarity[sl]
        ref=float(np.percentile(q,85))
        soft=(q<max(.238,min(.345,ref*.74)))&(texture[sl]>.85)
        for i,j in _groups(soft):
            if j-i<max(4,round(fps*.33)):
                continue
            peak=left+i+int(np.argmin(q[i:j]))
            drop=1-float(np.median(q[i:j]))/max(.01,ref)
            text=(f'同一镜头边缘清晰度下降约 {drop*100:.0f}%，检查主体是否脱焦或运动拖影。'
                  if drop>.23 else '画面边缘细节持续偏少，核对焦点和景深。')
            add('soft',left+i,left+j,peak,text,50+50*drop)
        # Ignore static graphics. A freeze needs action on BOTH sides. A repeated
        # cadence of very similar frames may be an intended low-frame-rate shot.
        hold=(delta[sl]<.18)&(active[sl]<.75)
        hold[0]=False
        moving=(active[sl]>4.)&(delta[sl]>.5)
        stalls=[]
        for i,j in _groups(hold):
            if not moving[max(0,i-3):i].any() or not moving[j:j+3].any():
                continue
            if j-i>=max(2,round(fps*.10)):
                add('stutter',left+i-1,left+j,left+i,f'运动中间出现约 {j-i+1} 帧近似静止，核对是否有意停顿。',83)
            elif j-i<=2:
                stalls.append((i,j))
        groups=[]
        for i,j in stalls:
            if not groups or i-groups[-1][-1][1]>max(3,round(.18*fps)):
                groups.append([])
            groups[-1].append((i,j))
        for group in groups:
            if len(group)>=4:
                add('stutter',left+group[0][0]-1,left+group[-1][1],left+group[0][0],
                    f'动作中有 {len(group)} 处间歇性重复帧，核对慢放倍率与素材帧率。',78)
        # Overlapping windows, with edits excluded. Suppress smooth pans,
        # foreground-only movement and one-off bumps at shot boundaries.
        windows=[]
        for i in range(left+2,right-max(6,win//2)+1,max(3,win//3)):
            j=min(i+win,right)
            if valid[i:j].mean()<.72:
                continue
            a=accel[i:j]
            p80,p95=np.percentile(a,[80,95])
            if p80<.086 or p95<.14 or (a>.105).sum()<max(3,len(a)*.14):
                continue
            reliable=fit[i:j]>=.53
            vx,vy=x[i:j][reliable],y[i:j][reliable]
            distance=np.hypot(vx,vy)
            # Don't surface subpixel codec noise or sustained, same-direction
            # travel without substantial variation in the velocity vector.
            if (np.percentile(distance,90)<.29 or
                    np.hypot(vx.sum(),vy.sum())>.958*distance.sum() or
                    np.median(np.hypot(vx-np.median(vx),vy-np.median(vy)))<.09):
                continue
            windows.append((i,j,int(np.argmax(a))+i,p95))
        merged=[]
        for i,j,k,p95 in windows:
            if not merged or i>merged[-1][1]+win//3:
                merged.append([i,j,k,p95])
            else:
                merged[-1][1]=j
                if p95>merged[-1][3]:
                    merged[-1][2:]=[k,p95]
        for i,j,k,p95 in merged:
            if j-i<fps*.78 and p95<.46:
                continue
            add('shake',i,j,k,'多处背景特征同步变速，核对机位是否抖动。横移跟拍和刻意运镜可以保留。',53+min(35,80*p95))
    return sorted(events,key=lambda r:(r['start'],r['peak'],r['kind']))


def target(p,source,ident):
    if source not in ('asset','export') or not isinstance(ident,str) or not ident:
        raise ValueError('请选择工程内的视频素材或导出记录')
    items=p.get('assets' if source=='asset' else 'exports',[])
    item=next((x for x in items if x.get('id')==ident),None)
    if not item or (source=='asset' and item.get('kind')!='video'):
        raise ValueError('该视频不在当前工程中')
    if not item.get('path') or not Path(item['path']).is_file():
        raise ValueError('体检视频不可访问，请检查文件位置')
    return item


def _file(pid,source,ident):
    key=hashlib.sha256(core.dump([source,ident]).encode()).hexdigest()
    return core.project_dir(pid)/'picture_checks'/(key+'.json')


def _bind(p,result,item):
    """Only current exports have a safe correspondence to editable scenes."""
    export=result['source']=='export'
    stale=export and (item.get('revision')!=p.get('revision') or
                      item.get('revision')!=result.get('export_revision'))
    result['stale']=stale
    offset=float(item.get('start') or 0) if export else 0.
    result['offset']=offset
    scene_ends=np.cumsum([s['frames'] for s in p.get('scenes',[])])/float(p['fps'])
    for r in result['candidates']:
        idx=bisect.bisect_right(scene_ends,r['peak']+offset+.25/p['fps'])
        known=export and not stale and idx<len(scene_ends)
        r['scene_id']=p['scenes'][idx]['id'] if known else ''
        r['scene_index']=idx if known else None
    return result


def scan(pid,source,ident,task):
    p=core.get_project(pid)
    item=target(p,source,ident)
    filename=item['path']
    stamp=core.fingerprint(filename)
    task.update(1,'读取视频与时间码')
    meta=media.probe(filename)
    metrics,pts=picture_metrics.decode(filename,meta,task)
    task.update(92,'核对相邻帧与镜头边界')
    cuts=[]
    if source=='export' and item.get('revision')==p['revision']:
        cuts=np.cumsum([s['frames'] for s in p['scenes']])/p['fps']-float(item.get('start') or 0)
    candidates=detect(metrics,pts,meta['fps'],meta['duration'],cuts)
    task.update(98,'整理逐帧检查记录')
    if core.fingerprint(filename)!=stamp:
        raise ValueError('扫描期间视频有变化，结果未保存，请重新体检')
    result=dict(available=True,source=source,id=ident,version=VERSION,name=item.get('name') or Path(filename).name,
                scan_id=core.uid(),fps=meta['fps'],duration=meta['duration'],frames_scanned=len(pts),created=core.now(),
                scope=SCOPE,fingerprint=stamp,export_revision=item.get('revision'),candidates=candidates,
                variable_timing=bool(len(pts)>1 and np.any(abs(np.diff(pts)*meta['fps']-1)>.18)))
    task.check()
    core.write_json(_file(pid,source,ident),result)
    return {'id':ident,'source':source,'scan_id':result['scan_id'],'frames_scanned':len(pts),
            'total':len(candidates),'scope':SCOPE}


def read(pid,source,ident,offset=None,limit=50):
    p=core.get_project(pid)
    item=target(p,source,ident)
    file=_file(pid,source,ident)
    unavailable={'available':False,'source':source,'id':ident,'scope':SCOPE}
    if not file.is_file():
        return unavailable
    r=json.loads(file.read_text(encoding='utf8'))
    if r.get('version')!=VERSION or r.get('fingerprint')!=core.fingerprint(item['path']):
        return {**unavailable,'expired':True}
    r['total']=len(r['candidates'])
    if offset is not None:
        stop=offset+limit
        r['candidates']=r['candidates'][offset:stop]
        r['next_offset']=stop if stop<r['total'] else None
    return _bind(p,r,item)
