"""Optional opening.evidence rules. Times are seconds in the source and
half-open frame intervals in the cut. All required roles must coincide with
one of the named observations in one continuous take. Do not infer an action
from motion energy, the script, a still-image pan, or adjacent clips.
"""
from copy import deepcopy
from math import isfinite
from . import authored_opening as ao, auto_director as ad, opening_options as oo
from . import opening_review as opening


def _rules(u):
    rules = (u.get('opening') or {}).get('evidence', [])
    seen = set()
    for rule in rules:
        j = rule.get('cue')
        if (type(j) is not int or not 0 <= j < len(u['cues']) or j in seen
                or not (rule.get('roles') or rule.get('kinds'))
                or type(rule.get('seconds')) not in (float,int)
                or not isfinite(rule['seconds']) or rule['seconds'] <= 0
                or type(rule.get('video', False)) is not bool):
            raise ValueError('开场逐句证据需要有效句序、观察条件和持续秒数')
        for field in ('roles','kinds'):
            values = rule.get(field, [])
            if not isinstance(values,list) or any(not isinstance(v,str) or not v for v in values):
                raise ValueError('开场角色和观察类型应为字符串列表')
        seen.add(j)
    return rules


def _events(a, rule):
    if not set(rule.get('roles',())).issubset(a.get('roles',())):
        return
    still = a.get('still')
    if still and rule.get('video'):
        return
    lo, hi = a.get('subject_range', (a['start'], a['end']))
    for role in rule.get('roles',()):
        x,y = a.get('role_bounds',{}).get(role,(lo,hi))
        lo,hi = max(lo,x),min(hi,y)
    if not rule.get('kinds'):
        yield lo,hi,None,'、'.join(rule['roles'])
        return
    def numeric(x):
        return type(x) in (int,float) and isfinite(x)
    for e in a.get('expressions',()) or ():
        if not isinstance(e,dict) or e.get('kind') not in rule['kinds']:
            continue
        confidence = e.get('confidence',1)
        if not numeric(confidence) or not .55 <= confidence <= 1:
            continue
        text = str(e.get('text') or e['kind'])
        if still:
            if e.get('start') == e.get('end') == 0 and 'peak' not in e:
                yield 0,0,None,text
            continue
        p,q = e.get('start'),e.get('end')
        if (type(e.get('samples')) is not int or e['samples'] < 2
                or not numeric(p) or not numeric(q) or p>=q):
            continue
        peak = e.get('peak')
        if peak is not None and (not isinstance(peak,(list,tuple)) or len(peak)!=2
                or not all(map(numeric,peak)) or not p<=peak[0]<peak[1]<=q):
            continue
        if max(lo,p)<min(hi,q):
            yield max(lo,p),min(hi,q),peak,text


def _line(cfg,u,spans,rule):
    fps = cfg['fps']
    j = rule['cue']
    a,b,title = u['cues'][j]
    required = max(1,round(rule['seconds']*fps))
    row = dict(cue=j,text=title,target=rule.get('target',title),asset=None,frames=0,
               required=required,ok=False,detail='缺少连续同框记录',interval=None,peak=False)
    for l,r,shot in spans:
        k,t,n,v,_,tr = shot
        asset = cfg['assets'][k]
        visible = l+{'snap':2,'fade':3}.get(tr,0)
        if visible>=b or r<=a:
            continue
        for lo,hi,peak,text in _events(asset,rule):
            i,h = (0,n) if asset.get('still') else opening._interval(shot,fps,lo,hi)
            left,right = max(visible,a,l+i),min(r,b,l+h)
            if right-left <= row['frames']:
                continue
            if peak:
                # Require the peak inside this cue, not just elsewhere in the take.
                x,y = t+(left-l)*v/fps,t+(right-l)*v/fps
                if min(peak[1],y,hi)-max(peak[0],x,lo)<.5*(peak[1]-peak[0]):
                    continue
            row.update(asset=k,frames=right-left,ok=right-left>=required,
                       detail=text,interval=[left,right],peak=bool(peak))
    return row


def profile(cfg,u,s):
    spans = list(ad.spans(s['shots']))
    rows = [_line(cfg,u,spans,rule) for rule in _rules(u)]
    matched = sum(row['ok'] for row in rows)
    turn = opening.inspect(cfg,u,s)['turn'] if rows else None
    ok = not turn or all(turn[x] for x in ('life_ok','turn_ok','cut'))
    if turn:
        point = turn['frame']
        # Neither an early glimpse nor a late reaction substantiates the cut.
        for row in rows:
            a,b,_ = u['cues'][row['cue']]
            if point in (a,b):
                visible = row['interval']
                if not visible or (a==point and visible[0]>point+3) or (b==point and visible[1]<point-3):
                    ok = False
    summary = f'逐句证据满足 {matched}/{len(rows)}'
    if turn:
        summary += '，转折前后衔接成立' if ok else '，转折前后仍需核对'
    missing = [r['target'] for r in rows if not r['ok']]
    if missing:
        summary += '。待核对'+'、'.join(missing)
    return dict(cues=rows,matched=matched,total=len(rows),turn_ok=ok,summary=summary)


def preserves(old,new):
    wanted = {r['cue'] for r in old['cues'] if r['ok']}
    return ((not old['turn_ok'] or new['turn_ok']) and
            wanted.issubset(r['cue'] for r in new['cues'] if r['ok']))


def improved(old,new):
    return preserves(old,new) and (new['matched']>old['matched'] or
                                  (new['turn_ok'] and not old['turn_ok']))


def pick(rows):
    """A strictly better sequence can break a visual tie. A poor proxy cannot."""
    from .performance_cut import first_pick
    base = rows[0]
    eligible = [0]
    for i,row in enumerate(rows[1:],1):
        if row['readability_drop'] or row['penalty']>base['penalty']:
            continue
        if not preserves(base['story'],row['story']):
            continue
        before,after = base['panel'],row['panel']
        if before and (not after or any(b<a for a,b in zip(before['grades'],after['grades'],strict=True))):
            continue
        eligible.append(i)
    gains = [i for i in eligible[1:] if rows[i]['panel'] and base['panel']
             and improved(base['story'],rows[i]['story'])]
    if gains:
        best = max(gains,key=lambda i:(rows[i]['story']['turn_ok'],rows[i]['story']['matched'],
                                       rows[i]['panel']['total'],rows[i]['score']))
        old = {r['cue'] for r in base['story']['cues'] if r['ok']}
        added = [r['target'] for r in rows[best]['story']['cues'] if r['ok'] and r['cue'] not in old]
        if not base['story']['turn_ok'] and rows[best]['story']['turn_ok']:
            added.append('转折前后衔接')
        return best,'实片复评各项未降，补足了'+'、'.join(added)
    best = eligible[first_pick([rows[i] for i in eligible])]
    if best:
        return best,'保留原有逐句证据，表情或画面表现有提升'
    return 0,'保留首稿，未找到能通过画面复核且有明确提升的替代稿'


def _offers(cfg,u,base,l,r,spans,rules,*,occupied=()):
    fps,lib = cfg['fps'],cfg['assets']
    n = r-l
    fixed = [(a,b,x) for a,b,x in spans if a<r and l<b and ao._pinned(cfg,u,base,a,b,x)]
    exact = next((x for a,b,x in spans if (a,b)==(l,r)),None)
    if exact:
        yield exact
    if fixed or not rules:
        return
    opt = u['opening']
    reserved = opening._reserved(cfg,u)
    blocked = {ao._source(cfg,k) for k in opt.get('reserve_assets',()) if k in lib}
    pool = set(opt.get('pool',())) | set(u.get('alternates',())) | set(opt.get('expressive_pool',()))
    for k in sorted(pool):
        if k not in lib or k in u.get('forbid',()) or lib[k].get('excluded'):
            continue
        src = ao._source(cfg,k)
        if src in blocked or ao._pinned(cfg,u,base,l,r,[k]):
            continue
        at_turn = (l>=opt.get('turn',u['frames']) and
                   set(opt.get('turn_roles',())).intersection(lib[k].get('roles',())))
        if src in reserved and not at_turn and not (l==0 and k in opt.get('expressive_pool',())):
            continue
        if any(k not in g['assets'] and l<g['range'][1] and r>g['range'][0]
               for field in ('needs','beats') for g in u.get(field,())):
            continue
        asset = lib[k]
        events = [e for rule in rules for e in _events(asset,rule)]
        if not events:
            continue
        style = exact[4:] if exact else ['still','cut']
        if asset.get('still'):
            shot = [k,0,n,1,*style]
            if not ao._later(cfg,u,shot):
                yield shot
            continue
        lo,hi = asset.get('subject_range',(asset['start'],asset['end']))
        d = n/fps
        unsafe = [z for f in ('edge','soft') for z in asset.get('visual',{}).get(f,())]
        starts = {lo,hi-d}
        # A marked expression may continue beyond a later cut. Respect source
        # offsets, using the boundary itself rather than overlapping a frame.
        for key,begin,end,still in occupied:
            if key==asset.get('source_id',k) and not still:
                offset=asset.get('source_offset',0)
                starts.update((end-offset,begin-offset-d))
        for p,q in unsafe:
            starts.update((p-d,q))
        for p,q,_,_ in events:
            starts.update((p,q-d,(p+q-d)/2))
        for t in sorted(set(round(t,6) for t in starts)):
            if t<lo or t+d>hi+1e-6 or any(t<q-1e-6 and t+d>p+1e-6 for p,q in unsafe):
                continue
            shot = [k,t,n,1,*style]
            if not ao._later(cfg,u,shot):
                yield shot


def options(cfg,u,submitted,seg):
    """Reserve slot zero for the valid original and slot one for a whole cut."""
    initial = ao.options(cfg,u,submitted,seg)
    base = initial[0]['segment']
    if (u.get('recall') is False or any(z.get(f) for z in (u,seg,submitted if isinstance(submitted,dict) else {})
            for f in ('locked','preserve_shots','events','montage','confirmed_fx','recorded_events'))):
        return initial
    old = profile(cfg,u,base)
    if old['matched']==old['total'] and old['turn_ok']:
        return initial
    spans = list(ad.spans(base['shots']))
    pins = [(l,r,x) for l,r,x in spans if ao._pinned(cfg,u,base,l,r,x)]
    turn = u['opening'].get('turn',u['frames'])
    rules = _rules(u)
    finals = []
    for layout in oo._layouts(cfg,u,spans,pins,turn):
        paths = [((0,0,0,0),[],set())]
        for l,r in layout:
            active = [g for g in rules if u['cues'][g['cue']][0]<r and u['cues'][g['cue']][1]>l]
            offers = {}
            for shot in _offers(cfg,u,base,l,r,spans,active):
                src = ao._source(cfg,shot[0])
                rows = [_line(cfg,u,[(l,r,shot)],g) for g in active]
                same = any((l,r,shot)==z for z in spans)
                rank = (sum(x['ok'] for x in rows),int(same),
                        sum(x['ok'] and x['peak'] for x in rows),sum(x['frames'] for x in rows))
                if src not in offers or rank>offers[src][0]:
                    offers[src] = rank,shot
            paths = sorted([(tuple(a+b for a,b in zip(prior,rank)),seq+[shot],used|{src})
                            for src,(rank,shot) in offers.items()
                            for prior,seq,used in paths if src not in used],
                           key=lambda z:z[0],reverse=True)[:24]
        finals.extend(paths)
    ranked = []
    for _,shots,_ in finals:
        trial = dict(base,shots=shots)
        if not oo._distinct(shots,base['shots'],cfg['fps']):
            continue
        story = profile(cfg,u,trial)
        if improved(old,story):
            unchanged = sum(z in spans for z in ad.spans(shots))
            peaks = sum(x['ok'] and x['peak'] for x in story['cues'])
            ranked.append(((story['turn_ok'],story['matched'],unchanged,peaks),trial,story))
    for _,trial,story in sorted(ranked,key=lambda x:x[0],reverse=True):
        if not ao._safe(cfg,u,base,trial):
            continue
        rows = [initial[0],dict(name='逐句补足',authored=False,segment=deepcopy(trial),
                                reason='结合口播检查每句的连续画面，保留已经成立的证据。')]
        for other in initial[1:]:
            if oo._distinct(other['segment']['shots'],trial['shots'],cfg['fps']):
                rows.append(other)
                break
        return rows
    return initial
