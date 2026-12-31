"""Generate local opening trials. No rendering, model requests or cross-draft input."""
from copy import deepcopy
from functools import lru_cache
from math import floor

from . import aesthetic_review, auto_director as ad, editorial_balance, opening_review
from . import narrative_selection, story_review
from .story_review import _hits as overlap


def _take(a, key, n, fps, bounds, style, limit):
    """Find a clean continuous take. Activity ranks timing, never assigns a role."""
    if a.get('still'):
        return [key, 0, n, 1, *style], 0, 0
    ranges = [(a['start'], a['end']), *bounds]
    if a.get('subject_range'):
        ranges.append(a['subject_range'])
    lo, hi = max(p for p, q in ranges), min(q for p, q in ranges)
    v = min(1, floor((hi-lo)*fps/n*10000)/10000)
    if v < .86 or (v < 1 and not a.get('retime_ok')):
        return
    duration = n*v/fps
    visual = a.get('visual', {})
    moments = a.get('moments', ())
    unsafe = [pair for field in ('edge', 'soft') for pair in visual.get(field, ())]
    starts = {lo, hi-duration}
    for p, q, *_ in moments:
        starts.update([p, q-duration, (p+q-duration)/2])
    for window in a.get('windows', ()):
        starts.add(window['start'])
    for p, q in visual.get('activity', ()):
        starts.update([p-.12, p, q-duration, q-limit*v/fps])
    for p, q in unsafe:
        starts.update([q, p-duration])
    best = None
    for t in sorted({round(max(lo, min(hi-duration, x)), 6) for x in starts}):
        if t < lo or t+duration > hi+1e-6 or any(overlap(t, t+duration, p, q) for p, q in unsafe):
            continue
        detail = max((overlap(t, t+duration, p, q) for p, q, *_ in moments), default=0)/duration
        if moments and not detail:
            continue
        shot = [key, t, n, v, *style]
        motion = opening_review._motion(a, shot, fps, limit)
        activity = (motion['active_frames']+motion['longest'])/(2*limit)
        quality = max((w.get('quality',0)*overlap(t,t+duration,w['start'],w['end'])/duration
                       for w in a.get('windows',())),default=0)
        value = activity*2+detail+quality/1000
        if best is None or value > best[0]:
            best = value, shot, activity, detail
    return best[1:] if best else None


def _layouts(cfg, u, spans, pins, end):
    """Retain the editor's cuts or cut at changes of spoken intent, respecting pins."""
    min_n = cfg.get('min_frames', 1)
    max_n = min(cfg.get('max_shots', 6), u.get('max_shots', 999))
    old = {a for a, b, x in spans} | {u['frames']}
    starts = {a for a, b, text in u.get('cues', ()) if a < end}
    required = {a for a in old if a > end} | {0, end}
    for a, b, x in pins:
        required.update([a, b])
    for g in u.get('beats', ()):
        starts.update(p for p in g['range'] if p < end)
    # A cut just after a turn can be brought forward when the next image is a still.
    for a, b, x in spans:
        if end < a < end+min_n and cfg['assets'][x[0]].get('still') and (a,b,x) not in pins:
            required.discard(a)
    seen = set()
    for marks in [starts, old, starts | old]:
        cuts = set(required)
        for k in sorted(marks):
            if k >= end or any(a < k < b for a,b,x in pins):
                continue
            if min(abs(k-p) for p in cuts) >= min_n:
                cuts.add(k)
        cuts = tuple(sorted(cuts))
        if len(cuts)-1 > max_n or cuts in seen or min(b-a for a,b in zip(cuts,cuts[1:])) < min_n:
            continue
        seen.add(cuts)
        yield list(zip(cuts, cuts[1:]))
        # Let a compatible second image anticipate its line by a short breath.
        # Do not move an evidence boundary, an effect, or the turn itself.
        if len(cuts) > 2 and cuts[1] < end and cuts[1] not in required:
            lead = min(round(.24*cfg['fps']), cuts[1]-max(min_n, round(.95*cfg['fps'])))
            if lead > 0:
                early = (0, cuts[1]-lead, *cuts[2:])
                if early not in seen:
                    seen.add(early)
                    yield list(zip(early, early[1:]))


def _protect(cfg, u, seg, trial, base):
    if not aesthetic_review._valid(cfg,u,trial) or not narrative_selection.acceptable(cfg,u,seg,trial):
        return False
    if any(x > y for x,y in zip(editorial_balance.sequence(cfg,u,seg),editorial_balance.sequence(cfg,u,trial))):
        return False
    new = ad._row(cfg,u,trial)
    for a,b in zip(base['craft']['timing']['matches'],new['craft']['timing']['matches']):
        if b['longest'] < a['longest'] or b['overlap'] < a['overlap']:
            return False
    if any(a['overlap'] > b['overlap'] for a,b in zip(base['evidence'],new['evidence'])):
        return False
    old, new = (story_review._facts(cfg,u,z)[2] for z in (seg, trial))
    if any(b['covered'] < a['covered'] or b['delay'] > a['delay'] for a,b in zip(old,new)):
        return False
    old, new = (narrative_selection.relevance(cfg,u,z)['cues'] for z in (seg,trial))
    if any(b['direct'] < a['direct'] or b['direct']+b['support'] < a['direct']+a['support']
           for a,b in zip(old,new)):
        return False
    prev, result = (opening_review.inspect(cfg,u,z) for z in (seg,trial))
    return (result['penalty'] <= prev['penalty'] and
            (not prev['first']['ok'] or result['first']['ok']) and
            (not result['turn'] or (result['turn']['life_ok'] and result['turn']['turn_ok'])))


def _describe(cfg, shot):
    key,t,n,v = shot[:4]
    a = cfg['assets'][key]
    duration = n*v/cfg['fps']
    notes = [(overlap(t,t+duration,p,q),text) for p,q,text in a.get('moments',())]
    match, text = max(notes, default=(0,''))
    if text and (match >= .5*duration or a.get('still')):
        return f'{key}（标注为“{text}”）'
    return key


def _distinct(shots, other, fps):
    """Sub-frame rounding or a nearly identical trim is not a second idea."""
    if len(shots) != len(other):
        return True
    for x,y in zip(shots,other):
        if x[0] != y[0] or abs(x[2]-y[2]) >= max(2,round(.12*fps)):
            return True
        if abs(x[1]-y[1]) >= .3 or abs(x[3]-y[3])*x[2]/fps >= .3:
            return True
    return False


def options(cfg, u, seg):
    """Return the untouched main cut first. Only distinct, feasible trials follow."""
    out = [dict(name='主剪原稿', segment=deepcopy(seg), reason='保留主剪的选镜、剪点和声音，供同段对看。')]
    opt = u.get('opening')
    if (not opt or not seg.get('shots') or u.get('recall') is False
            or any(z.get(k) for z in (u, seg) for k in
                   ('locked','preserve_shots','events','montage','confirmed_fx','recorded_events'))):
        return out
    fps, lib, end = cfg['fps'], cfg['assets'], opt.get('turn',u['frames'])
    spans = list(ad.spans(seg['shots']))
    def source(k):
        return lib[k].get('source_id', k)
    blocked = set(u.get('forbid', ()))
    reserved = opening_review._reserved(cfg,u)
    def fixed(k):
        return (k in u.get('reuse_ok', ()) or 'contact' in lib[k].get('roles', ())
                or any(lib[k].get(f) for f in ('locked','reading','screen','repeatable','excluded')))
    pins = [(a,b,x) for a,b,x in spans if fixed(x[0])
            or any(overlap(a,b,p,q) for p,q,*_ in seg.get('labels', ()))
            or any(a <= t < b for t,_ in seg.get('fx', ()))]
    pool = {x[0] for a,b,x in spans} | set(u.get('alternates', ())) | set(opt.get('pool', ()))
    pool = sorted(k for k in pool if k in lib and k not in blocked and not fixed(k) and source(k) not in reserved)
    layouts = list(_layouts(cfg,u,spans,pins,end))
    if not layouts:
        return out
    base = ad._row(cfg,u,seg)
    goals = [*u.get('needs',()), *u.get('beats',())]
    quiet = any(g.get('type') == 'quiet' and g['range'][0] <= end < g['range'][1]
                for g in [*u.get('emotion',()), *u.get('sound_intent',())])
    cues = u.get('cues', ())
    story = {g['cue']:set(g['roles']) for g in u.get('story',())}
    direct = {g['cue']:set(g.get('direct',())) for g in u.get('intent',())}
    support = {g['cue']:set(g.get('support',())) for g in u.get('intent',())}

    @lru_cache(None)
    def offers(l,r):
        n = r-l
        p,q,old = max(spans, key=lambda z:overlap(l,r,z[0],z[1]))
        exact = (p,q)==(l,r)
        if (p,q,old) in pins or l >= end:
            if exact:
                return [(old,0,0)]
            if l == end and lib[old[0]].get('still') and q == r and (p,q,old) not in pins:
                return [([*old[:2],n,*old[3:]],0,0)]
            return []
        active = [g for g in goals if overlap(l,r,*g['range'])]
        lines = [(j,overlap(l,r,a,b)/fps) for j,(a,b,_) in enumerate(cues) if overlap(l,r,a,b)]
        wanted = [set(g['roles']) for g in u.get('sight',()) if overlap(l,r,*g['range'])]
        if r == end and opt.get('life_roles'):
            wanted.append(set(opt['life_roles']))
        targets = set().union(*wanted, *(d.get(j,set()) for j,_ in lines for d in (story,direct,support)))
        if not targets:
            targets = set(lib[old[0]].get('roles',()))
        limit = min(n,max(1,round(fps*opt.get('first_seconds',1.5)))) if not l else n
        choices = []
        for k in pool:
            a = lib[k]
            roles = set(a.get('roles',()))
            if not roles & targets or any(not roles & w for w in wanted) or any(k not in g['assets'] for g in active):
                continue
            bounds = [v for role,v in a.get('role_bounds',{}).items() if role in targets]
            for g in active:
                if src := g.get('source_by_asset',{}).get(k,g.get('source')):
                    bounds.append(src)
            take = _take(a,k,n,fps,bounds,old[4:],limit)
            if not take:
                continue
            shot,motion,detail = take
            match = sum(dt*(4*bool(roles & story.get(j,set())) + 5*bool(roles & direct.get(j,set()))
                            + bool(roles & support.get(j,set()))) for j,dt in lines)
            score = match + detail + 1.5*motion - 2*bool(a.get('still')) - max(0,1-n/fps)*5
            if not l:
                score += 5*motion + 2*bool(not a.get('still'))
            if r == end:
                score += 3*motion + (detail if quiet else 0)
            choices.append((shot,score,motion))
        asset = lib[old[0]]
        lo,hi = asset.get('subject_range',(asset['start'],asset['end']))
        inside = asset.get('still') or (lo <= old[1] and old[1]+n*old[3]/fps <= hi+1e-6)
        if exact and inside and old[0] not in blocked and not any(x == old for x,_,_ in choices):
            # A previously submitted reserved clip may stay at its original position.
            choices.append((old,-1,0))
        return choices

    for contrast in (False,True):
        finalists = []
        for layout in layouts:
            paths = [(0, [], set())]
            for l,r in layout:
                next_paths = []
                for shot,score,motion in offers(l,r):
                    key = shot[0]
                    value = score
                    if contrast:
                        if r==end:
                            value += 3*motion
                        if not l and any(0 < a-r <= .25*fps for a,b,_ in cues):
                            value += 1.5
                        for item in out:
                            same = sum(overlap(l,r,p,q) for p,q,x in ad.spans(item['segment']['shots'])
                                       if source(x[0])==source(key))
                            value -= same/(r-l)*(5 if not l or r==end else 1)
                    for prior, shots, used in paths:
                        if source(key) in used:
                            continue
                        cost = 0
                        if shots and l < end:
                            last = shots[-1]
                            if lib[last[0]].get('still') and lib[key].get('still'):
                                cost += (last[2]+shot[2])/fps
                            cost += max(0,max(last[2],shot[2])/min(last[2],shot[2])-2.2)
                        next_paths.append((prior+value-cost, shots+[shot], used|{source(key)}))
                paths = sorted(next_paths,key=lambda z:-z[0])[:32]
            finalists.extend(paths)
        for _,shots,_ in sorted(finalists,key=lambda z:-z[0]):
            if any(not _distinct(shots,row['segment']['shots'],fps) for row in out):
                continue
            trial = dict(seg,shots=shots)
            if not _protect(cfg,u,seg,trial,base):
                continue
            report = opening_review.inspect(cfg,u,trial)
            name = '生活反差' if contrast else '动作先行'
            notes = [f'首镜选 {_describe(cfg, shots[0])}，停留 {shots[0][2]/fps:.2f} 秒']
            if report['turn']:
                before = next(x for l,r,x in ad.spans(shots) if l < end <= r)
                notes.append(f"转折前用 {_describe(cfg, before)} 接 {report['turn']['after']}")
            notes.append(report['summary'])
            out.append(dict(name=name,segment=deepcopy(trial),reason='。'.join(notes)+'。'))
            break
    return out
