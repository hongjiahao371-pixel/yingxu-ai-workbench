"""Local time windows from decoded pixels. Never promote a class across a cut."""
import re
from collections import defaultdict
import cv2
from . import auto_director as ad


def object_claim(text):
    s=re.sub(r'[\s·→↑↓↖↙↗↘：:①②③]','',text)
    if re.fullmatch(r'(家用|监控|网络|RTSP|ONVIF|智能|摆放|安装|对准|调整)?(摄像头|摄像机|球机)(位置|机位)?',s,re.I):
        return 'camera'
    if re.fullmatch(r'(猫咪|宠物|自动)?(饮水机|水面|水碗)(位置|范围|近景|特写|与水面)?',s):
        return 'bowl'
    return ''


def ticks(u,s,fps):
    dense=set()
    for start,end,_ in ad.spans(s['shots']):
        for g in u.get('sight',()):
            if not g.get('sequence'):continue
            a,b=g['range'];lo=max(start,a);hi=min(end,b)
            if hi-lo>=4:
                dense.update(range(lo+2,hi-1,max(3,round(fps*.20))))
                dense.add(hi-2)
    return dense


def series(cfg,u,s,observed,small):
    fps=cfg['fps'];gap=max(3,round(.52*fps))
    runs=[];rescued=0
    def motion(a,b):return float(cv2.absdiff(small[a],small[b]).mean())
    for start,end,_ in ad.spans(s['shots']):
        seq=[]
        for f in sorted(t for t in observed if start<=t<end):
            if seq and (f-seq[-1]>gap or observed[seq[-1]]['name']!=observed[f]['name']
                        or motion(seq[-1],f)>40):
                runs.append(seq);seq=[]
            seq.append(f)
        if seq:runs.append(seq)
    compact=[]
    for group in runs:
        top=observed[group[0]]
        if not any(g.get('sequence') and set(g['roles']).intersection(top['roles'])
                   for g in u.get('sight',())):continue
        strong=[t for t in group if observed[t]['certain']]
        good=[t for t in group if observed[t]['confidence']>=.85 and observed[t]['margin']>=.006]
        active=any(motion(a,b)>.45 for a,b in zip(group,group[1:]))
        sustained=bool(strong) and len(good)>=3 and group[-1]-group[0]>=.34*fps and active
        compact.append(dict(start=group[0],end=group[-1]+1,subject=top['name'],count=len(group),
                            confirmed=sustained,clear=len(strong),active=active))
        for t in group:
            x=observed[t];x.update(run=len(compact),active_run=sustained)
            if not x['certain'] and sustained and t in good and min(abs(t-p) for p in strong)<=.48*fps:
                x['supported']=True
                rescued+=1
            x['temporal']='同镜连续支持' if x.get('supported') else ('动作持续' if sustained else '片段过短或依据不足')
    return dict(runs=compact,rescued=rescued,summary=f'连续动作 {sum(r["confirmed"] for r in compact)} 组，前后帧补充 {rescued} 个待辨点')


def check_window(observed,g,fps):
    a,b=g['range'];roles=set(g['roles']);matching=defaultdict(list);other=0;uncertain=[]
    for f,x in observed.items():
        if not a<=f<b:continue
        if roles.intersection(x['roles']):
            if x['certain'] or x.get('supported'):matching[x.get('run')].append(f)
            else:uncertain.append(f)
        elif x['certain']:other+=1
    span=g.get('duration',.34)*fps
    for seq in matching.values():
        if len(seq)>=g.get('minimum',2) and max(seq)-min(seq)>=span:
            if any(observed[t].get('active_run')for t in seq):return 'ok'
    if len(uncertain)>=2 or any(max(z)-min(z)>=span for z in matching.values()):return 'review'
    return 'short' if other>=2 else 'review'
def spatial(cfg,u,s,observed,panels):
    conflicts=set();hits=0
    by_label=defaultdict(list)
    for f,x in sorted(observed.items()):
        objs=x.get('objects',[]);hits+=int(bool(objs))
        for i,(a,b,_,_,caption) in enumerate(s.get('labels',())):
            if not (a<=f<b and panels.get((f,i)) is True):continue
            kind=object_claim(caption)
            if not kind:continue
            kinds={o['kind']for o in objs}
            if kind in kinds:
                x['spatial']='画内定位到'+('摄像头' if kind=='camera' else '饮水机')
            elif kind=='camera' and x['certain'] and x['name'] in cfg.get('camera_absent',()) and 'bowl' in kinds:
                # Detector silence alone is never evidence of absence.
                by_label[i].append(f)
                x['spatial']='单独水碗或水面，未定位到图注中的摄像头'
            else:x['spatial']='目标位置待确认'
    for frames in by_label.values():
        if len(set(frames))>=2 and max(frames)-min(frames)>=.20*cfg['fps']:
            conflicts.update(frames)
            for t in frames:observed[t]['object_conflict']=True
    unknown=len(observed)-hits
    return dict(hits=hits,unknown=unknown,conflicts=len(conflicts),
                summary=f'物体定位 {hits} 帧，未定位 {unknown} 帧，图注冲突 {len(conflicts)} 帧')


def process(cfg,u,s,observed,panels,small):
    return dict(temporal=series(cfg,u,s,observed,small),spatial=spatial(cfg,u,s,observed,panels))
