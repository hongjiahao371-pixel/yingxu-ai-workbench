"""A verified frame vote can improve a cut but cannot override technical vetoes."""
from math import isfinite
from copy import deepcopy
from . import revision_review as rr, opening_review, story_arc


def first_pick(rows):
    base=rows[0]
    best=0
    # A strong original is the default. A different pose must be visibly better.
    floor=2 if base['protected'] else (1 if base['authored'] else 0)
    for idx,v in enumerate(rows[1:],1):
        if v['readability_drop'] or v['score']<=rows[best]['score']+.01:continue
        if v['panel'] is None:
            if base['protected'] or v['score']-base['score']<2:continue
        elif (v['panel']['total']-base['panel']['total']<floor or
              v['panel']['grades'][2]<base['panel']['grades'][2] or
              v['panel']['grades'][1]<base['panel']['grades'][1]):continue
        best=idx
    return best


def choose(cfg,u,submitted,s,renderer,later,*,reservation=None):
    from . import authored_opening, expressive_moments
    from .narrative_selection import relevance
    unit=dict(u,opening=dict(u['opening'],later_shots=later))
    from . import opening_story
    by_cue=cfg.get('edition') in (44,45,46,47) and bool(u['opening'].get('evidence'))
    trials=(opening_story if by_cue else authored_opening).options(cfg,unit,submitted,s)
    if by_cue and cfg.get('edition') == 47:
        from .minimax47 import pair
        trials=pair(cfg,unit,trials,submitted,s)
    if reservation is not None and by_cue:
        trials=reservation.offer(unit,trials)
    rr.need(1<=len(trials)<=3,'超出开场试剪预算')
    rendered=[renderer(cfg,u,t['segment'],i) for i,t in enumerate(trials)]
    panel=getattr(renderer,'panel',None)
    votes=[None]*len(trials)
    if panel:
        paths=[renderer.directory/m['file'] for m in rendered]
        votes=panel.review(cfg,[u],paths,True)[0]
    rows=[]
    for candidate,m,v in zip(trials,rendered,votes,strict=True):
        seg=candidate['segment']
        rr.need(m['frames']==u['frames'] and all(isfinite(m[k]) for k in ('motion','brightness','detail')),'开场回读失败')
        mood=expressive_moments.profile(cfg,u,seg)
        lead=opening_review.inspect(cfg,u,seg)
        rel=relevance(cfg,u,seg)['score']
        arc=story_arc.profile(cfg,u,seg)
        # Do not reward generic motion. These are exposure and detail safeguards only.
        poor=not 26<=m['brightness']<=232 or m['detail']<.35*rendered[0]['detail']
        score=(v['total'] if v else 0)*2+.70*mood['score']+.12*(rel or 0)-arc['penalty']-(3 if poor else 0)
        protected=candidate['authored'] and (mood['protected'] or (v is not None and v['total']>=13))
        rows.append(dict(name=candidate['name'],authored=candidate['authored'],protected=protected,
            plan=rr.digest(seg),shots=seg['shots'],media=m,score=round(score,3),readability_drop=poor,
            moment=lead['first']['active_frames'],relevance=rel,penalty=arc['penalty'],expression=mood,
            reason=candidate['reason']+' '+mood['summary'],panel=v))
        if by_cue:
            story=opening_story.profile(cfg,u,seg)
            rows[-1]['story']=story
            rows[-1]['reason']+='。'+story['summary']
    win,decision=opening_story.pick(rows) if by_cue else (first_pick(rows),'')
    if by_cue and cfg.get('edition') == 47:
        from .minimax47 import choose_lead
        win,decision=choose_lead(cfg,rows,win,decision)
    sel=rows[win]
    info='。'.join(r['name']+(' '+str(r['panel']['total'])+'/15' if panel else ' 未复评') for r in rows)
    text=f"试剪 {len(rows)} 版。{info}。采用{sel['name']}。"
    if decision:text+=decision+'。'
    elif not win and sel['protected']:text+='保护原选镜，替代稿缺少足够的可见提升。'
    if sel['panel']:text+=sel['panel']['reason']
    trace=dict(selected=win,candidates=rows,method='视觉复评与原稿保护' if panel else '仅本机证据',authored=rows[0]['authored'])
    if decision:trace.update(decision=decision,method='逐句证据与'+trace['method'])
    return trials[win]['segment'],trace,dict(kind='开场试剪',frame=0,text=text,action='apply' if sel['shots']!=s['shots'] else 'keep')


def preserve(cfg,u,submitted,s):
    from . import editorial_balance as balance, expressive_moments
    if u.get('events') or u.get('opening') or u.get('locked') or u.get('preserve_shots') or s.get('locked') or submitted.get('locked'):return s,[]
    if submitted.get('shots')==s.get('shots') or not u.get('intent'):return s,[]
    if not any(cfg['assets'].get(x[0],{}).get('expressions') for x in s['shots']):return s,[]
    if u.get('confirmed_fx') or s.get('confirmed_fx'):return s,[]
    raw=deepcopy(s);raw['shots']=deepcopy(submitted.get('shots',[]))
    if not raw['shots'] or any(not isinstance(x,list) or len(x)!=6 or x[0] not in cfg['assets'] for x in raw['shots']):return s,[]
    if any(cfg['assets'][x[0]].get('screen') or cfg['assets'][x[0]].get('reading') for x in raw['shots']+s['shots']):return s,[]
    try:
        if not balance.safe(cfg,u,s,raw):return s,[]
        a,b=[expressive_moments.profile(cfg,u,item) for item in (raw,s)]
        if (a['protected'] or a['hook']>=3.65) and a['score']>b['score']+1 and story_arc.profile(cfg,u,raw)['penalty']<=story_arc.profile(cfg,u,s)['penalty']:
            return raw,[dict(kind='原稿保护',frame=0,action='apply',text='原镜头有清楚的主体动作，证据无损。'+a['summary'])]
    except (ValueError,TypeError,IndexError,KeyError,ZeroDivisionError):pass
    return s,[]


def ranked(allowed,cand,votes,why):
    """Use independent visual reviews only after factual and action checks."""
    old,new=cand
    for item,vote in zip(cand,votes,strict=True):item['panel42']=vote
    a,b=votes
    diff=b['total']-a['total']
    why.append(f"视觉复评　初剪 {a['total']}/15，复审 {b['total']}/15。初剪第 {a['frame']} 帧，{a['reason']}。复审第 {b['frame']} 帧，{b['reason']}。")
    if len(allowed)<2:return allowed
    if b['sheet']==a['sheet']:
        why.append('画面抽样一致，继续比较声画表现与重复用料')
        return allowed
    if a['total']>=13 and (diff<2 or any(x>y for x,y in zip(a['grades'],b['grades']))):
        why.append('初剪视觉表现已好，替换所需的明确提升不足')
        return [0]
    if diff<0 or a['grades'][2]>b['grades'][2] or a['grades'][1]-b['grades'][1]>1:
        why.append('保护初剪的画面信息与叙事表现')
        return [0]
    if diff>=1 and new['score']>=old['score']-1.5:
        why.append('复审画面有可见增益且未损失技术证据')
        return [1]
    if new['score']<=old['score']+.2:
        why.append('没有足够的改稿依据，保留初剪')
        return [0]
    return allowed
