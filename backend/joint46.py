"""Joint allocation of action takes. Changes only source selection and playback rate, never the cut grid."""
from copy import deepcopy
from itertools import product

from . import auto_director, source_schedule as supply, source_reuse as reuse
from .editorial_balance import hit
from .semantic_recheck import confirmed, _parse
from .guard45 import subjects


def _slots(segments):
    return {(i, j): (l, r, x) for i, seg in enumerate(segments)
            for j, (l, r, x) in enumerate(auto_director.spans(seg['shots']))}


def _cost(cfg, segments):
    """A direct replay at a junction costs more than a later flashback."""
    total, near = supply._counts(cfg, segments)
    seam = 0
    for i, (a, b) in enumerate(zip(segments, segments[1:])):
        x, y = a['shots'][-1], b['shots'][0]
        sid, lo, hi, still = reuse._source(cfg, x)
        if not cfg['assets'][y[0]].get('repeatable') and y[0] not in cfg['units'][i+1].get('reuse_ok', ()):
            seam += reuse._overlap(cfg, y, {sid: [(lo, hi, 0, 0)]})[0]
    return total, near, seam


def _blocked(cfg, unit, seg, shot, l, r):
    asset = cfg['assets'][shot[0]]
    objects = (cfg, unit, seg, asset)
    if not supply._movable(cfg, unit, seg, shot[0]):
        return True
    if any(any(o.get(k) for k in ('confirmed_shots', 'confirmed_labels', 'montage',
                                   'events', 'sync_sound', 'locked_audio', 'keep_original_audio',
                                   'confirmed_actions', 'audio_sync')) for o in objects):
        return True
    return any(l <= f < r for f, _ in seg.get('fx', ())) or any(
        hit(l,r,*z[:2]) and confirmed(z,*objects) for z in seg.get('labels', ()))


def _groups(unit, key, l, r):
    return [g for name in ('beats', 'needs') for g in unit.get(name, ())
            if key in g['assets'] and hit(*g['range'], l, r)]


def _clean(asset, lo, hi, move):
    visual = asset.get('visual', {})
    if any(hit(lo, hi, a, b) > 1e-6 for k in
           ('dark', 'unsafe', 'clipped', 'underexposed', 'overexposed', 'soft')
           for a,b in visual.get(k, ())):
        return False
    if any(w.get('quality', 100) < 65 and hit(lo, hi, w['start'], w.get('end',hi))
           for w in asset.get('windows', ())):
        return False
    edge = sum(hit(lo, hi, a,b) for a,b in visual.get('edge', ()))
    # A tail or an object slipping off screen cannot substitute for the action.
    return edge <= (0 if move == 'tight' else .69*(hi-lo))


def _offers(cfg, unit, seg, slot, key, responders=()):
    l, r, x = slot
    k, t, n, v, move, transition = x
    src, asset = (cfg['assets'][name] for name in (k,key))
    required = supply._requirements(unit, seg, l, r, src)
    goals = _groups(unit,k,l,r)
    if not required and not goals:
        return
    if (not required.issubset(asset.get('roles', ())) or any(key not in g['assets'] for g in goals)
            or not supply._movable(cfg, unit, seg, key)):
        return
    if key != k and (not unit.get('recall') or key not in unit.get('alternates', ())
                     or any(shot[0]==key for shot in seg['shots'])
                     or _blocked(cfg,unit,seg,[key,*x[1:]],l,r)):
        return
    for response in responders:
        if key not in response.get('pool', ()):
            return
        for field in ('roles', 'subject_roles'):
            if response.get(field) and not set(response[field]).intersection(asset.get('roles', ())):
                return
    # Preserve literal action assertions already supported by the current shot.
    for tag in seg.get('labels', ()):
        if hit(l,r,*tag[:2]):
            joint = subjects(unit, tag[4])
            if joint is not None:
                if not joint or not joint.issubset(asset.get('roles', ())):
                    return
                required.update(joint)
            action = _parse(tag[4])[0]
            if action and action in src.get('roles', ()):
                required.add(action)
                if action not in asset.get('roles', ()):
                    return
    a,b = supply._bounds(asset,goals,key,required)
    if b <= a:
        return
    fps = cfg['fps']
    prev = set(supply._expressions(src,t,t+n*v/fps))
    rates = {v}
    if asset.get('retime_ok') and .6 <= v <= 1.15:
        rates.update(round(v-d,5) for d in (.04, .08, .12, .16)
                     if v-d >= max(.6, .8*v))
        if v >= .7:
            rates.add(max(round(v*.8,5),.6,round(v-.16,5)))
    elif key != k:
        rates = {1}
    for speed in sorted(rates, reverse=True):
        duration = n*speed/fps
        if b-a+1e-7 < duration:
            continue
        starts = {a, b-duration, t}
        for w in asset.get('windows', ())[:8]:
            starts.add(w['start'])
        for w in asset.get('expressions', ())[:8]:
            if isinstance(w,dict) and 'start' in w:
                starts.add(w['start'])
                starts.add(w['start']-.18)
        for p in sorted(starts):
            p = max(a,round(p,6))
            end = p+duration
            if end>b+1e-6 or not _clean(asset,p,end,move):
                continue
            shot = [key,p,n,speed,move,transition]
            if shot==x:
                continue
            fresh = set(supply._expressions(asset,p,end))
            lost = prev-fresh
            if responders:
                # Replacements in an explicit reaction pool must actually contain
                # a marked reaction, not just an occurrence of the same subject.
                if not fresh or not any(isinstance(w,dict) and w.get('kind') in fresh
                         and w.get('confidence',1)>=.65 and w.get('samples',2)>=2
                         and hit(p,end,w['start'],w['end'])>=min(.4,duration*.6)
                         for w in asset.get('expressions', ())):
                    continue
            elif lost:
                # A generic sample may illustrate a different phase of the same
                # action. Never trade away a unique reaction merely to save frames.
                if not (fresh and lost <= {'turn','leave','approach'} and ('sample' in required or any(
                        not g.get('direct') and hit(l,r,*unit['cues'][g['cue']][:2])
                        for g in unit.get('intent', ())))):
                    continue
            fee = 1 + 15*abs(speed-v) + (7 if k!=key else .4*abs(t-p)) + 2*len(lost)
            yield fee,shot


def _responses(u,l,r):
    return [g for g in u.get('response_windows', ()) if hit(l,r,*g['range'])]


def _options(cfg,segments,slots,held,at):
    i,j = at
    l,r,x = slots[at]
    u,s = cfg['units'][i],segments[i]
    yield 0, {}
    if (at in held or _blocked(cfg,u,s,x,l,r) or _responses(u,l,r)
            or not any(g.get('sequence') and hit(l,r,*g['range']) for g in u.get('sight', ()))):
        return
    for fee,shot in _offers(cfg,u,s,slots[at],x[0]):
        yield fee,{at:shot}
    # A scarce alternate can be borrowed only if its current owner can receive
    # a separate verified reaction from its own pool in the same transaction.
    for key in u.get('alternates', ())[:16]:
        if key==x[0] or key not in cfg['assets']:
            continue
        for fee,shot in _offers(cfg,u,s,slots[at],key):
            sid,a,b,_ = reuse._source(cfg,shot)
            owners = [pos for pos,(_,_,z) in slots.items() if pos!=at
                      for sy,p,q,_ in [reuse._source(cfg,z)] if sid==sy and hit(a,b,p,q)>1e-6]
            if not owners:
                yield fee,{at:shot}
            elif len(owners)==1 and owners[0] not in held:
                owner = owners[0]
                m,h = owner
                left,right,y = slots[owner]
                unit,seg = cfg['units'][m],segments[m]
                roles = _responses(unit,left,right)
                if not roles or _blocked(cfg,unit,seg,y,left,right):
                    continue
                for ref in roles[0].get('pool', ())[:6]:
                    if ref not in cfg['assets'] or ref==y[0]:
                        continue
                    choices = list(_offers(cfg,unit,seg,slots[owner],ref,roles))
                    for price,alt in sorted(choices)[:2]:
                        yield fee+price,{at:shot,owner:alt}


def _top(offers):
    # Keep both near-original and boundary candidates under a fixed search budget.
    unique = {}
    for fee, change in offers:
        key = tuple((k,tuple(v)) for k,v in sorted(change.items()))
        unique.setdefault(key,(fee,change))
        if len(unique)>=128:
            break
    rows = list(unique.values())
    if len(rows)<=28:
        return rows
    prices = sorted(rows,key=lambda z:z[0])
    return prices[:18]+prices[18::max(1,(len(prices)-18)//10)][:10]


def _collision(cfg,x,y):
    sid,a,b,still = reuse._source(cfg,x)
    sid2,p,q,photo = reuse._source(cfg,y)
    if sid != sid2:
        return 0
    return 1 if still or photo else hit(a,b,p,q)


def _trial(cfg, segments, slots, changes):
    out = segments.copy()
    for (i,j),shot in changes.items():
        # Do not transfer an existing conflict onto a third party.
        old = slots[i,j][2]
        for slot,(_,_,x) in slots.items():
            if slot != (i,j) and _collision(cfg,shot,changes.get(slot,x)) > _collision(cfg,old,x)+1e-6:
                return
        if out[i] is segments[i]:
            out[i]=dict(segments[i],shots=segments[i]['shots'].copy())
        out[i]['shots'][j]=shot
    return out


def _best(cfg, segments, slots, held, pair, before):
    options = [_top(_options(cfg,segments,slots,held,pos)) for pos in pair]
    candidates=[]
    for (pa,a),(pb,b) in product(*options):
        if (not a and not b) or a.keys() & b.keys():
            continue
        changes = {**a, **b}
        new = _trial(cfg,segments,slots,changes)
        if not new:
            continue
        x,y = (changes.get(k,slots[k][2]) for k in pair)
        score = _collision(cfg,x,y)*cfg['fps']/y[3]
        candidates.append((score+pa+pb,pa+pb,changes,new))
    # Recompute global union and both adjacent boundaries for shortlisted pairs.
    accepted=[]
    for _,price,changes,new in sorted(candidates,key=lambda z:z[0])[:18]:
        after = _cost(cfg,new)
        if (after[0] >= before[0] or after[1]>before[1] or after[2]>before[2]):
            continue
        saving = sum(w*(a-b) for a,b,w in zip(before,after,(1,.3,1.2)))
        if saving <= price:
            continue
        accepted.append((price-saving,changes,new,after))
    for _,changes,new,after in sorted(accepted, key=lambda z:z[0]):
        if all(supply._safe(cfg,cfg['units'][i],segments[i],new[i])
               for i in sorted({key[0] for key in changes})):
            return new,after,changes


def apply(cfg,segments):
    """Resolve neighbouring collisions atomically without touching script, labels or audio."""
    result=deepcopy(segments)
    logs=[[] for _ in result]
    if len(result)<2:
        return result,logs
    rows = reuse.measure(cfg,result)
    held = {tuple(pos) for row in rows for item in row['items']
            if item['allowed'] for pos in item['earlier']}
    pairs=[]
    for i,row in enumerate(rows):
        index={l:j for j,(l,_,_) in enumerate(auto_director.spans(result[i]['shots']))}
        for entry in row['items']:
            if entry['allowed']:
                continue
            j = index[entry['frame']]
            for m,h in entry['earlier']:
                if m==i-1:
                    seam = (j==0 and h==len(result[m]['shots'])-1)
                    pairs.append((not seam,-entry['frames'],(m,h),(i,j)))
    if not pairs:
        return result,logs
    before=_cost(cfg,result)
    for _,_,first,last in sorted(pairs)[:32]:
        slots=_slots(result)
        if not _collision(cfg,slots[first][2],slots[last][2]):
            continue
        found=_best(cfg,result,slots,held,(first,last),before)
        if found:
            result,after,changes=found
            for pos,shot in sorted(changes.items()):
                l,r,original=slots[pos]
                logs[pos[0]].append(dict(frame=l,kind='跨段联合选镜',action='apply',
                    text=(f'第 {first[0]+1}、{last[0]+1} 段共同分配素材。'
                          f'{original[0]} {original[1]:.2f} 秒改取 {shot[0]} {shot[1]:.2f} 秒，'
                          f'{shot[3]:g} 倍，全片重用 {before[0]} → {after[0]} 帧，'
                          f'交界重放 {before[2]} → {after[2]} 帧')))
            before=after
        else:
            logs[last[0]].append(dict(frame=slots[last][0],kind='跨段联合选镜',action='keep',
                text='无法兼顾动作、证据和素材余量，保留原镜头并提示回看'))
    return result,logs
