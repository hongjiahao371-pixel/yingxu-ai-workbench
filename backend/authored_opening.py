"""Keep the editor's admissible picture cut and search for distinct first beats."""
from copy import deepcopy
from math import isfinite, floor

from . import aesthetic_review as ar, auto_director as ad, narrative_selection as ns
from . import editorial_balance as bal, opening_options as oo, opening_review as opening


def _pinned(cfg,u,s,l,r,x):
    k=x[0];a=cfg['assets'][k]
    return (any(a.get(f) for f in ('locked','screen','reading','repeatable'))
            or 'contact' in a.get('roles',()) or k in u.get('reuse_ok',())
            or any(b>l and a<r for a,b,*_ in s.get('labels',()))
            or any(l<=t<r for t,*_ in s.get('fx',())))


def _safe(cfg,u,base,candidate):
    """Motion, photo length and preferred framing are soft, never veto a take."""
    if not ar._valid(cfg,u,candidate):return False
    shots=candidate['shots']
    if len(shots)>u.get('max_shots',cfg.get('max_shots',6)):return False
    if any(cfg['assets'][k].get('excluded') or type(n)!=int or not isfinite(t+v)
           or m not in ('still','in','out','tight') or tr not in ('cut','fade','snap')
           for k,t,n,v,m,tr in shots):return False
    def pins(s):
        return [(a,b,x) for a,b,x in ad.spans(s['shots']) if _pinned(cfg,u,s,a,b,x)]
    if pins(base)!=pins(candidate) or not ns.acceptable(cfg,u,base,candidate):return False
    old,new=[ad._row(cfg,u,s) for s in (base,candidate)]
    if ad._record(new,u)['errors']:return False
    if any(x>y for x,y in zip(bal.sequence(cfg,u,base),bal.sequence(cfg,u,candidate))):return False
    for a,b in zip(old['craft']['timing']['matches'],new['craft']['timing']['matches']):
        if a['ok'] and not b['ok']:return False
    oldmark,newmark=[opening.inspect(cfg,u,s)['turn'] for s in (base,candidate)]
    if oldmark and any(oldmark[k] and not newmark[k] for k in ('life_ok','turn_ok')):return False
    return True


def _original(cfg,u,submitted,seg):
    """Restore only picture, keeping the same validated labels, music and voice."""
    if not isinstance(submitted,dict) or submitted.get('id')!=u['id']:return None
    try:
        if not ar._valid(cfg,u,submitted):return None
        if ad._record(ad._row(cfg,u,submitted),u)['errors']:return None
        trial=dict(seg,shots=submitted['shots'])
        if _safe(cfg,u,seg,trial):return deepcopy(trial)
    except (KeyError,IndexError,TypeError,ValueError,OverflowError):
        return None


def _salvage(cfg,u,submitted,seg):
    """If a single shot was invalid, try to keep other authored beats in place."""
    result=deepcopy(seg);saved=[]
    try:
        if submitted.get('id')!=u['id']:return result,saved
        candidates={(l,r):x for l,r,x in ad.spans(submitted['shots'])}
    except (AttributeError,KeyError,TypeError,IndexError,ValueError):
        return result,saved
    for i,(l,r,old) in enumerate(ad.spans(seg['shots'])):
        shot=candidates.get((l,r))
        if not shot or shot==old:continue
        trial=deepcopy(result)
        trial['shots'][i]=deepcopy(shot)
        try:
            if _safe(cfg,u,seg,trial):
                result=trial;saved.append(str(i+1))
        except (KeyError,IndexError,ValueError,TypeError,OverflowError):
            continue
    return result,saved


def _source(cfg,key):
    return cfg['assets'][key].get('source_id',key)


def _later(cfg,u,x):
    k,t,n,v=x[:4];fps=cfg['fps']
    return any(_source(cfg,k)==_source(cfg,key) and
               (cfg['assets'][k].get('still') or bal.hit(t,t+n*v/fps,p,p+count*rate/fps)>0)
               for key,p,count,rate,*_ in u['opening'].get('later_shots',()))


def _shorter(cfg,u,base,n):
    """Take time only from the first shot and give it to shot two."""
    seq=deepcopy(base['shots']);fps=cfg['fps']
    if n==seq[0][2]:return seq
    if len(seq)<2 or not cfg.get('min_frames',1)<=n<seq[0][2]:return
    x,y=seq[:2];a=cfg['assets'][y[0]]
    if _pinned(cfg,u,base,x[2],x[2]+y[2],y):return
    if not a.get('still'):
        lo=a.get('subject_range',(a['start'],))[0]
        y[1]=round(y[1]-(x[2]-n)*y[3]/fps,6)
        if y[1]<lo:return
    y[2]+=x[2]-n;x[2]=n
    return seq


def _portraits(cfg,u,base):
    lib=cfg['assets'];fps=cfg['fps'];opt=u['opening']
    first=base['shots'][0];count=first[2]
    if _pinned(cfg,u,base,0,count,first):return
    explicit=list(dict.fromkeys(opt.get('expressive_pool',())))
    reserved=opening._reserved(cfg,u)
    block={_source(cfg,k) for k in opt.get('reserve_assets',()) if k in lib}
    block.update(_source(cfg,x[0]) for x in base['shots'])
    pool=dict.fromkeys([*explicit,*opt.get('pool',()),*u.get('alternates',())])
    direct=set().union(*(set(x.get('direct',())) for x in u.get('intent',()) if x['cue']==0))
    story=set().union(*(set(x.get('roles',())) for x in u.get('story',()) if x['cue']==0))
    for k in pool:
        if k not in lib or k in u.get('forbid',()):continue
        src=_source(cfg,k);a=lib[k];roles=set(a.get('roles',()))
        if src in block or (src in reserved and k not in explicit):continue
        if (a.get('excluded') or a.get('still') or _pinned(cfg,u,base,0,count,[k])
                or roles.intersection(opt.get('turn_roles',()))):continue
        if story and not roles.intersection(story):continue
        if direct and not roles.intersection(direct):continue
        if any(g['range'][0]==0 and k not in g['assets'] for g in u.get('needs',())):continue
        bounds=[v for key,v in a.get('role_bounds',{}).items() if key in direct|story]
        # When the face later leaves frame, show the clean head of the take.
        lengths=[count]
        for lo,hi,*_ in a.get('moments',()):
            stop=min([a['end']]+[p for f in ('edge','soft') for p,q in a.get('visual',{}).get(f,()) if p>lo])
            if .6<=stop-lo<count/fps:lengths.append(floor((stop-lo)*fps))
        for n in sorted(set(lengths),reverse=True):
            seq=_shorter(cfg,u,base,n)
            if not seq:continue
            take=oo._take(a,k,n,fps,bounds,first[4:],n)
            if not take:continue
            seq[0]=take[0]
            trial=dict(base,shots=seq)
            if not _safe(cfg,u,base,trial):continue
            if any(g['range'][0]==0 and not roles.intersection(g['roles']) for g in u.get('sight',())):continue
            repeated=_later(cfg,u,seq[0])
            if repeated and k not in explicit:continue
            desc=oo._describe(cfg,seq[0])
            reason=f'首镜换成 {desc}，保留转折后的镜头。'
            if repeated:reason+='与后续示例有部分重合，需对看两处用途。'
            if n!=count:reason+='提前切走以避开触边，下一镜延长相同帧数。'
            # Prefer a different type of expression, never just a different filename.
            contrast=len(roles.symmetric_difference(lib[first[0]].get('roles',())))
            rank=(k in explicit,not repeated,contrast,-explicit.index(k) if k in explicit else 0)
            yield rank,dict(name='表情对照',segment=trial,reason=reason,authored=False)
            break


def options(cfg,u,submitted,seg):
    """Return at most three independent picture cuts with a common sound bed."""
    disabled=(not u.get('opening') or u.get('recall') is False or any(
        item.get(k) for item in (u,seg,submitted if isinstance(submitted,dict) else {}) for k in
        ('locked','preserve_shots','events','montage','confirmed_fx','recorded_events')))
    if disabled:
        return [dict(name='保留当前稿',segment=deepcopy(seg),reason='未进入试剪或已有锁定。',
                     authored=isinstance(submitted,dict) and submitted.get('shots')==seg.get('shots'))]
    raw=_original(cfg,u,submitted,seg)
    if raw is not None:
        first=dict(name='主剪原选镜',segment=raw,reason='原选镜已通过时长、锁定和关键证据检查，保留原有入点、剪点和收尾。',authored=True)
    else:
        base,kept=_salvage(cfg,u,submitted,seg)
        reason='原选镜未通过全部保护条件，使用常规修订稿。'
        if kept:reason+='保留原稿第 '+'、'.join(kept)+' 镜。'
        first=dict(name='安全修订',segment=base,reason=reason,authored=False)
    base=first['segment'];rows=[first]
    def add(row):
        shots=row['segment']['shots']
        if len(rows)==3 or any(not oo._distinct(shots,o['segment']['shots'],cfg['fps']) for o in rows):return
        rows.append(deepcopy(row))
    # Ensure the final trial pool is not merely three trims of one facial pose.
    portraits=sorted(_portraits(cfg,u,base),key=lambda x:x[0],reverse=True)
    if portraits:add(portraits[0][1])
    if seg['shots']!=base['shots'] and _safe(cfg,u,base,seg):
        add(dict(name='常规修订',segment=seg,reason='与常规自动纠错后的选镜对看。',authored=False))
    # A glimpse can serve two purposes. Offer a strongly contrasting portrait as
    # a third option rather than silently preselecting repeated footage.
    if portraits and len(rows)<3:
        best=portraits[0][0]
        for rank,row in portraits[1:]:
            if rank[0] and not rank[1] and rank[2]>best[2]:
                add(dict(row,name='表情回看'));break
    if len(rows)<3:
        for item in oo.options(cfg,u,base)[1:]:
            if len(rows)==3:break
            if _safe(cfg,u,base,item['segment']):add(dict(item,authored=False))
    for _,row in portraits[1:]:
        if len(rows)==3:break
        add(dict(row,name='另一种表情'))
    return rows
