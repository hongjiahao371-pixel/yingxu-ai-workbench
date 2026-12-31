"""Local evidence from the exported pixels. No paths or vendor names in the bank.
The exemplar vocabulary is user supplied. A low margin is an abstention.
"""
from pathlib import Path
import base64
from collections import Counter
import av
import cv2
import numpy as np
from . import local_clip, revision_review as rr, auto_director as ad


def view(bgr):
    # Keep enough of the surroundings to separate similar actions. Exclude subtitles.
    h,w=bgr.shape[:2]
    return cv2.resize(bgr[round(h*.04):round(h*.81),round(w*.055):round(w*.945)],(320,156),interpolation=cv2.INTER_AREA)


def _pack(vec):
    return base64.b64encode(vec.astype('<f2').tobytes()).decode('ascii')


def bank(examples):
    """Make a local support set from independent raw frames tagged by the editor."""
    model=local_clip.get()
    rr.need(model is not None and len(examples)>1,'需要本机视觉模型和多种原片样本')
    vec=model.images([view(frame) for _,_,frame in examples])
    return dict(model=local_clip.REV,rows=[dict(name=name,roles=roles,vector=_pack(v))
        for (name,roles,_),v in zip(examples,vec,strict=True)])


def classify(images,library):
    m=local_clip.get()
    rr.need(m is not None and library.get('model')==local_clip.REV,'请安装匹配的本机视觉权重')
    rows=library['rows']
    refs=local_clip.unit(np.stack([np.frombuffer(base64.b64decode(r['vector'],validate=True),dtype='<f2').astype('f') for r in rows]))
    scores=m.images([view(f) for f in images])@refs.T
    result=[]
    for rank in scores:
        j=int(np.argmax(rank));best=rows[j];sim=float(rank[j])
        other=max([float(s)for s,x in zip(rank,rows)if x['name']!=best['name']],default=sim)
        margin=sim-other
        confident=sim>=.80 and margin>=.022
        result.append(dict(name=best['name'],roles=best['roles'],confidence=round(max(0.,min(1.,sim)),4),
                           margin=round(margin,4),certain=confident))
    return result


def plate(layer,xy,dimensions):
    """Serialize a local alpha-aware label template."""
    rgba=np.asarray(layer);x,y=xy;w,h=dimensions
    rr.need(0<=x and 0<=y and x+rgba.shape[1]<=w and y+rgba.shape[0]<=h,'图注超出画幅')
    mask=rgba[:,:,3]>=211
    ref=cv2.cvtColor(rgba,cv2.COLOR_RGBA2GRAY)
    return dict(rect=[x/w,y/h,rgba.shape[1]/w,rgba.shape[0]/h],
      png=base64.b64encode(cv2.imencode('.png',np.dstack((ref,ref,mask.astype('uint8')*255)))[1]).decode('ascii'))


def present(frame,ref):
    h,w=frame.shape[:2]
    x,y,b,d=[round(n*a)for n,a in zip(ref['rect'],[w,h,w,h],strict=True)]
    patch=cv2.imdecode(np.frombuffer(base64.b64decode(ref['png'],validate=True),np.uint8),cv2.IMREAD_COLOR)
    rr.need(patch is not None and 0<=x<x+b<=w and 0<=y<y+d<=h,'无法读取图注模板')
    crop=cv2.resize(cv2.cvtColor(frame[y:y+d,x:x+b],cv2.COLOR_BGR2GRAY),patch.shape[1::-1])
    mask=patch[:,:,2]>0
    gray=patch[:,:,0]
    fg=mask&(gray>160);bg=mask&(gray<80)
    if min(fg.sum(),bg.sum())<20:return None
    delta=cv2.absdiff(crop,gray)
    return bool(delta[fg].mean()<64 and delta[bg].mean()<64)


def sample(u,s,fps):
    ticks=set()
    for l,r,x in ad.spans(s['shots']):
        ticks.add((l+r)//2)
        ticks.update(range(l+min(8,(r-l)//2),r-2,max(4,round(fps*.48))))
    for a,b,*_ in s.get('labels',[]):
        ticks.update([min(b-1,a+6),(a+b)//2,max(a,b-3)])
    ticks.update(z[0]for z in s.get('fx',[]))
    ticks.update(m[2]for m in u.get('events',[]))
    return sorted(t for t in ticks if 0<=t<u['frames'])


import re

_NONDRINK = re.compile(r'(?:张望|发呆|徘徊|路过|经过|未喝水|未饮水|只停留|仅停留|停留样本|抬头看|起身离开|转身离开)')
_NEGATION = re.compile(r'(?:不是|并非|不在|没有|别把|不算|是否|还是|对比|判断|勿将|不要|[?？])')


def _opposed_motion(cfg, label, roles, shown, frame, start, end, shots):
    """Treat a visible shot-local claim strictly only within a known action."""
    if cfg.get('edition') not in (39,40,41,42,43,44,45,46,47) or not shown or label[3] not in ('tag','note'):return False
    text=label[4]
    if cfg['edition'] in (41,42,43,44,45,46,47):
        from .semantic_recheck import conflicts
        if not conflicts(text, roles):return False
    else:
        if 'drinking' not in roles or 'contrast' in roles:return False
        if not _NONDRINK.search(text) or _NEGATION.search(text):return False
    return any(l<=start<=frame<end<=r for l,r,_ in ad.spans(shots))


def describe(cfg,u,s,observed,panels):
    """Compare predicted subject with the label and sentence in force."""
    from .context_link import claim
    recheck = cfg.get('edition') in (41,42,43,44,45,46,47)
    if recheck:
        from .semantic_recheck import defer_claim
    opposed={}
    obs=[];flags=[];counts=Counter();bad=Counter();reasons=set();penalty=0.
    keys=set();seen=Counter();found=Counter();windows=[]
    for f,item in sorted(observed.items()):
        status='match' if item['certain'] else 'uncertain'
        roles=set(item['roles'])
        msg=item['name'] if item['certain'] else '待辨认，接近'+item['name']
        for z,(a,b,*_,text) in enumerate(s.get('labels',[])):
            if not a<=f<b:continue
            shown=panels.get((f,z))
            if shown is False:
                status='conflict';msg+='，未检出预期图注「'+text+'」';bad['图注缺失',z]+=1
            elif shown:msg+='，已检出「'+text+'」'
            if not item['certain']:
                if recheck:opposed.pop(z, None)
                continue
            # Questions may mention both alternatives without asserting either.
            if recheck:
                # Specific poses use only the visible, sustained test below.
                defer = defer_claim(text)
            else:
                defer=cfg.get('edition') in (39,40) and re.search(r'[?？]|是否|究竟|到底是|还是(?:在)?(?:喝水|饮水|发呆|路过)',text)
            target=set() if defer else set(claim(text))
            incompatible=(('drinking' in target and 'contrast' in roles) or
                ('contrast' in target and 'drinking' in roles) or
                ('contact' in target and 'hardware' not in roles and 'pet' in roles))
            if (not recheck or not incompatible) and _opposed_motion(cfg,s['labels'][z],roles,shown,f,a,b,s.get('shots',())):
                if cfg.get('edition') in (45,46,47) and z in item.get('phase_review',()):
                    opposed.pop(z,None)
                    if status!='conflict':status='uncertain'
                    msg+='，同镜后续有移动和动作尾帧，转折处姿态待复看'
                    continue
                first, last = opposed.get(z, (f, f))
                if recheck and f-last > max(3, round(cfg['fps']*.52)):
                    first = f
                opposed[z] = first, f
                if (f-first)>=cfg['fps']*.2:
                    status='conflict';bad['动作图注反向',z,first]+=1
                    msg+='，已显示的动作图注与连续实拍相反'
            elif recheck:
                opposed.pop(z, None)
            if incompatible:
                status='conflict';bad['图注与实拍矛盾',z]+=1
                msg+='，图注意义与实拍相反'
        for j,g in enumerate(u.get('sight',[])):
            a,b=g['range']
            if a<=f<b and item['certain']:
                seen[j]+=1
                if roles.intersection(g['roles']):found[j]+=1
        if item['certain']:
            for a,kind in s.get('fx',[]):
                if f==a and kind in u.get('sound_roles',{}) and not roles.intersection(u['sound_roles'][kind]):
                    flags.append(dict(frame=f,text=f'{kind} 与{item["name"]}同帧，请回听画外声'))
            for r in u.get('intent',[]):
                a,b,text=u['cues'][r['cue']]
                if a<=f<b and r.get('direct') and roles.intersection(r['direct']):keys.add(r['cue'])
        if item.get('object_conflict'):
            status='conflict';msg+='，'+item['spatial'];bad['物体错标',0]+=1
        if status=='conflict':flags.append(dict(frame=f,text=msg))
        counts[status]+=1
        obs.append(dict(frame=f,status=status,text=msg,confidence=item['confidence'],
                        margin=item['margin'],subject=item['name']))
        if cfg.get('edition') in (37,38,39,40,41,42,43,44,45,46,47):obs[-1].update(objects=item.get('objects',[]),spatial=item.get('spatial',''),temporal=item.get('temporal',''))
    for j,g in enumerate(u.get('sight',[])):
        a,b=g['range'];have=found[j]
        if cfg.get('edition') in (37,38,39,40,41,42,43,44,45,46,47) and g.get('sequence'):
            from .sequence_sight import check_window
            state=check_window(observed,g,cfg['fps'])
            if cfg['edition'] in (38,39,40,41,42,43,44,45,46,47):
                windows.append(dict(text=g['text'],start=a,end=b,state=state))
            if state=='ok':continue
            if state=='review':
                flags.append(dict(frame=a,text='动作时长或置信不足，请人工核对'+g['text']))
                continue
            reasons.add(g['text']);penalty+=4
            flags.append(dict(frame=a,text='实拍证据不足，未形成连续动作 '+g['text']))
            continue
        if have>=g.get('minimum',2):continue
        if seen[j]>=2:
            reasons.add(g['text']);penalty+=min(6,3*(g.get('minimum',2)-have))
            flags.append(dict(frame=a,text='实拍证据不足，复核'+g['text']))
        else:flags.append(dict(frame=a,text='可辨样本不足，待核对'+g['text']))
    verified_bad=[k for k,count in bad.items() if count>=2]
    penalty+=min(40,18*len(verified_bad))+min(4,counts['conflict'])
    summary=f"抽查 {len(obs)} 帧，识别相符 {counts['match']}，待辨 {counts['uncertain']}，冲突 {counts['conflict']}"
    return dict(**({'action_windows':windows} if cfg.get('edition') in (38,39,40,41,42,43,44,45,46,47) else {}),summary=summary,samples=len(obs),matched=counts['match'],uncertain=counts['uncertain'],
                conflicts=counts['conflict'],observations=obs,missed=sorted(reasons),
                cue_hits=sorted(keys),penalty=penalty,flags=flags,blocked=bool(verified_bad),
                label_tests=sum(v is not None for v in panels.values()),label_hits=sum(v is True for v in panels.values()))


def inspect(path,cfg,plan,templates=None):
    """Decode the candidate independently of its declared asset IDs."""
    specs=cfg['units'];seq=plan['segments'];library=cfg.get('content_bank')
    if not library:
        rr.need(not cfg.get('require_content'),'缺少本机实片识别样本')
        return [dict(samples=0,matched=0,uncertain=0,conflicts=0,summary='未配置本机视觉样本，待人工确认',missed=[],cue_hits=[],
                     penalty=0,flags=[],observations=[],blocked=False,label_hits=0,label_tests=0) for _ in specs]
    modern=cfg.get('edition') in (37,38,39,40,41,42,43,44,45,46,47)
    if modern:
        from . import sequence_sight,object_sight
    templates=templates or {}
    sample_map={};cursor=0;panels=[{} for u in specs]
    for i,(u,s) in enumerate(zip(specs,seq,strict=True)):
        ticks=set(sample(u,s,cfg['fps']))
        if modern:ticks.update(sequence_sight.ticks(u,s,cfg['fps']))
        if cfg.get('edition') in (45,46,47):
            from . import action_span45
            ticks.update(action_span45.ticks(s,cfg['fps']))
        for f in sorted(ticks):sample_map[cursor+f]=(i,f)
        cursor+=u['frames']
    picks=[]
    with av.open(str(Path(path).resolve(strict=True)),options={'protocol_whitelist':'file'})as c:
        st=c.streams.video[0];st.thread_type='AUTO';st.codec_context.thread_count=4
        for j,frame in enumerate(c.decode(st)):
            if j not in sample_map:continue
            i,f=sample_map[j];bgr=frame.to_ndarray(format='bgr24')
            for z,item in enumerate(seq[i].get('labels',[])):
                if item[0]+5<=f<item[1]:
                    key=rr.digest([i,item])
                    if key in templates:panels[i][f,z]=present(bgr,templates[key])
            picks.append(cv2.resize(bgr,(640,360),interpolation=cv2.INTER_AREA))
    rr.need(len(picks)==len(sample_map) and picks,'无法取得完整实片样本')
    labels=classify(picks,library);seen=[{}for u in specs]
    for (i,f),prediction in zip(sample_map.values(),labels,strict=True):seen[i][f]=prediction
    if not modern:return [describe(cfg,u,s,r,p)for u,s,r,p in zip(specs,seq,seen,panels,strict=True)]
    located=object_sight.locate(picks,cfg['object_bank']) if cfg.get('object_bank') else [[] for _ in picks]
    images=[{}for u in specs]
    small=[{}for u in specs]
    for (i,t),img,objects in zip(sample_map.values(),picks,located,strict=True):
        images[i][t]=img
        seen[i][t]['objects']=objects
        small[i][t]=cv2.resize(cv2.cvtColor(img[70:281,115:530],cv2.COLOR_BGR2GRAY),(96,48),interpolation=cv2.INTER_AREA)
    rows=[]
    for u,s,r,p,d in zip(specs,seq,seen,panels,small,strict=True):
        extra=sequence_sight.process(cfg,u,s,r,p,d)
        if cfg.get('edition') in (40,41,42,43,44,45,46,47):
            from .cut_guard import observe
            extra['screen_samples']=observe(cfg,u,s,r,images[len(rows)])
        if cfg.get('edition') in (45,46,47):
            extra['action_span45']=action_span45.assess(cfg,u,s,r,p,images[len(rows)])
        record=dict(describe(cfg,u,s,r,p),**extra)
        for entry in extra.get('action_span45',{}).get('labels',()):
            if entry['review']:
                record['flags'].append(dict(frame=entry['opposed'][0],
                    text='同镜后续有主体位移与动作尾帧，已将短时姿态矛盾列为待辨。请连看第 %d–%d 帧。' %
                    (entry['start'],entry['stop']-1)))
        rows.append(record)
    return rows
