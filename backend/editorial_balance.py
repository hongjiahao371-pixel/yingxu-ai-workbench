"""Fit annotated actions and honest examples without changing dialogue timing."""
from copy import deepcopy
from . import auto_director as ad, aesthetic_review as ar, source_reuse as reuse
from . import narrative_selection as ns


def hit(a,b,l,r):
    return max(0,min(b,r)-max(a,l))


def goals(u,l,r):
    return [g for g in u.get('sight',()) if g.get('sequence') and hit(*g['range'],l,r)]


def sequence(cfg,u,seg):
    result=[]
    for g in goals(u,0,u['frames']):
        top=0
        for l,r,(key,t,n,v,*_) in ad.spans(seg['shots']):
            a=cfg['assets'][key]
            if a.get('still'):continue
            for role in set(a.get('roles',()))&set(g['roles']):
                lo,hi=a.get('role_bounds',{}).get(role,[a['start'],a['end']])
                left=max(l,l+round((lo-t)*cfg['fps']/v))
                right=min(r,l+round((hi-t)*cfg['fps']/v))
                top=max(top,hit(*g['range'],left,right))
        result.append(top)
    return result


def safe(cfg,u,old,new):
    if not ar._valid(cfg,u,new) or not ns.acceptable(cfg,u,old,new):return False
    if any(a>b for a,b in zip(sequence(cfg,u,old),sequence(cfg,u,new))):return False
    for a,b in zip(ns.relevance(cfg,u,old)['cues'],ns.relevance(cfg,u,new)['cues']):
        if a['direct']>b['direct'] or a['support']+a['direct']>b['support']+b['direct']:return False
    return True


def movable(cfg,u,s,key):
    src=cfg['assets'][key]
    return not (u.get('locked') or s.get('locked') or u.get('preserve_shots') or u.get('events')
        or any(src.get(t) for t in ['locked','still','reading','screen','repeatable','excluded'])
        or key in u.get('reuse_ok',()) or 'contact' in src.get('roles',()))


def place(cfg,asset,x,lo,hi,avoid):
    rates=[x[3]]
    if asset.get('retime_ok') and .86<x[3]<=1.15:rates.append(max(.86,round(x[3]*.9,4)))
    for speed in rates:
        d=x[2]*speed/cfg['fps']
        choices={lo,hi-d,min(hi-d,max(lo,x[1]))}
        for a,b in avoid:choices.update([a-d,b])
        for at in sorted(choices):
            at=round(at,6)
            visible=asset.get('subject_range')
            if visible and (at<visible[0] or at+d>visible[1]+.000001):continue
            if at<lo or at+d>hi+.000001:continue
            if any(hit(at,at+d,l,r)>.001 for l,r in asset.get('visual',{}).get('soft',[])):continue
            yield [x[0],at,x[2],speed,*x[4:]]


def gaps(cfg,u):
    for entry in u.get('intent',()):
        a,b,title=u['cues'][entry['cue']]
        roles=set(entry.get('direct',()))
        if roles and any(roles.intersection(v.get('roles',())) for key,v in cfg['assets'].items()
                         if key not in u.get('forbid',()) and not v.get('excluded')):continue
        yield a,b,title,set(entry.get('support',()))


def refine(cfg,draft):
    out=deepcopy(draft)
    units=cfg['units'];segs=out['segments'];fps=cfg['fps']
    notes=[[]for _ in units]
    def note(i,frame,kind,text,action):
        notes[i].append(dict(frame=frame,kind=kind,text=text,action=action))
    def previous(i,j):
        seen={}
        for m,s in enumerate(segs[:i+1]):
            for x in (s['shots'] if m<i else s['shots'][:j]):
                key,lo,hi,_=reuse._source(cfg,x)
                seen.setdefault(key,[]).append((lo,hi,m,0))
        return seen
    for i,(u,s) in enumerate(zip(units,segs,strict=True)):
        missing=list(gaps(cfg,u))
        for a,b,title,roles in missing:
            note(i,a,'缺少直接实拍',f'「{title}」缺直接实录，辅助镜头仅作说明，仍需补拍或人工核实','review')
        for j,(l,r,x) in enumerate(ad.spans(s['shots'])):
            key=x[0];src=cfg['assets'][key]
            if not movable(cfg,u,s,key):continue
            seen=previous(i,j)
            old_n=reuse._overlap(cfg,x,seen)[0]
            requested={role for g in goals(u,l,r) for role in g['roles'] if role in src.get('roles',())}
            bounds=[src['role_bounds'][role] for role in requested if role in src.get('role_bounds',{})]
            if bounds:
                lo=max([src['start']]+[a for a,b in bounds])
                hi=min([src['end']]+[b for a,b in bounds])
                source=src.get('source_id',key);off=src.get('source_offset',0)
                avoid=[(a-off,b-off)for a,b,*_ in seen.get(source,())]
                later=sum(y[2]*y[3]/fps for k,t in enumerate(segs[i+1:],i+1)
                    for p,q,y in ad.spans(t['shots']) if y[0]==key and any(
                        requested.intersection(g['roles'])for g in goals(units[k],p,q)))
                def cost(y):
                    n=reuse._overlap(cfg,y,seen)[0]
                    end=y[1]+y[2]*y[3]/fps
                    lost=max(0,y[2]-hit(lo,hi,y[1],end)*fps/y[3])
                    reserved=max(0,min(later,hi-lo)-(hi-end)) if later else 0.
                    return (round(lost,2),round(n+reserved*fps*.7+abs(y[3]-x[3])*28+abs(x[1]-y[1])*.8,2))
                for y in sorted(place(cfg,src,x,lo,hi,avoid),key=cost):
                    if cost(y)>=cost(x):break
                    if cost(y)[0]==cost(x)[0] and cost(x)[1]-cost(y)[1]<3:break
                    trial=deepcopy(s);trial['shots'][j]=y
                    if not safe(cfg,u,s,trial):continue
                    n=reuse._overlap(cfg,y,seen)[0]
                    note(i,l,'动作区间',f'{key} 源入点 {x[1]:.2f} → {y[1]:.2f} 秒，速度 {y[3]:.2f} 倍。保留连续动作，本镜与前文重叠 {old_n} → {n} 帧','apply')
                    s['shots'][j]=x=y;old_n=n;break
            for a,b,title,support in missing:
                if not support or hit(a,b,l,r)<.5*(r-l):continue
                if any(hit(l,r,z[0],z[1])for z in s.get('labels',())):continue
                if s.get('confirmed_fx') or u.get('confirmed_fx'):continue
                if set(src.get('roles',())) & support and old_n<max(4,(r-l)*.3):continue
                proposals=[]
                for alt in u.get('alternates',()):
                    if alt==key or alt in u.get('forbid',()) or alt not in cfg['assets']:continue
                    asset=cfg['assets'][alt];roles=set(asset.get('roles',()))&support
                    if not roles or not movable(cfg,u,s,alt):continue
                    if any(abs(h-j)==1 and y[0]==alt for h,y in enumerate(s['shots'])):continue
                    for role in sorted(roles):
                        lo,hi=asset.get('role_bounds',{}).get(role,[asset['start'],asset['end']])
                        if asset.get('subject_range'):
                            lo=max(lo,asset['subject_range'][0]);hi=min(hi,asset['subject_range'][1])
                        for y in place(cfg,asset,[alt,lo,x[2],1,*x[4:]],max(lo,asset['start']),min(hi,asset['end']),[]):
                            if reuse._overlap(cfg,y,seen)[0]:continue
                            quality=max((w.get('quality',0)for w in asset.get('windows',())
                                if w['start']<=y[1]<w['end']),default=0)
                            proposals.append((quality,y))
                for _,y in sorted(proposals,key=lambda p:-p[0]):
                    trial=deepcopy(s);trial['shots'][j]=y
                    if safe(cfg,u,s,trial):
                        note(i,l,'替代镜头',f'{key} → {y[0]}，采用未重复的相关实拍作例子，保留缺镜提示','apply')
                        s['shots'][j]=y;break
                break
        if seq:=sequence(cfg,u,s):
            note(i,0,'连续动作','各动作在单镜内有标注支持的最长时段为 '+'、'.join(map(str,seq))+' 帧，仍以实片复核为准','keep')
    return out,notes


def annotate(report,notes):
    for r,items in zip(report['sections'],notes,strict=True):
        if not items:continue
        edits=[z for z in items if z['action']=='apply']
        r['editorial39']=dict(summary=f"选镜调整 {len(edits)} 处，需复核 {sum(z['action']=='review' for z in items)} 处",items=items)
        auto=r['automation']
        auto['edits'].extend(edits)
        auto['remaining'].extend(z['text'] for z in items if z['action']=='review')
        if auto['remaining']:auto['status']='review'
        elif edits:auto['status']='repaired'
        r['changes'].extend(z['text'] for z in edits)
        if edits:
            for choice in r['narrative']['choices']:
                if choice['selected']:
                    choice.update(name='动作与实拍复核',reason='。'.join(z['text'] for z in edits))
            r['narrative']['summary']='选镜后复核动作与辅助实拍'
    report['summary']['changes']=sum(len(r['changes'])for r in report['sections'])
