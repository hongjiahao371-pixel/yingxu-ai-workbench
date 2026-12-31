"""Keep measured actions on screen, with their source sound tied to the contact.

All frames are local to the unit. Source ranges use seconds. 'enter' is the
first visible movement and 'clear' the first clean frame after withdrawal.
Nothing here tries to infer either from a filename, caption or activity score.
"""
from copy import deepcopy
from math import ceil, floor

from . import revision_review as rr


MAX_SPEED = 1.65  # Same review threshold as edit_craft and story_review.
EPS = 1e-6         # Compact plans store source in-points to six decimals.


def _spans(shots):
    pos = 0
    for shot in shots:
        yield pos, pos + shot[2], shot
        pos += shot[2]


def _marks(cfg, u):
    indexed = {}
    for w in u.get('action_windows', []):
        rr.need(isinstance(w, dict) and isinstance(w.get('asset'), str) and
                all(rr.finite(w.get(k)) for k in ('at', 'enter', 'clear')),
                '动作区间须包含素材及入画、接触、撤离秒数')
        key = w['asset'], w['at']
        rr.need(key not in indexed and key[0] in cfg['assets'] and
                not cfg['assets'][key[0]].get('still') and
                0 <= w['enter'] < w['at'] < w['clear'], '动作区间重复或时间顺序无效')
        indexed[key] = w
    for key, at, target, word in u.get('events', []):
        if (key, at) in indexed:
            yield dict(indexed[key, at], target=target, word=word)


def inspect(cfg, u, seg):
    """Report visible endpoints, not the nominal exclusive end of each shot."""
    fps = cfg['fps']
    marks = list(_marks(cfg, u))
    spans = list(_spans(seg['shots']))
    flags = []
    events = []
    for m in marks:
        key, at, target, word = (m[k] for k in ('asset', 'at', 'target', 'word'))
        item = dict(m, actual=None, delta=None, entered=False, cleared=False, complete=False)
        events.append(item)
        found = []
        for a, b, x in spans:
            if x[0] == key:
                f = a + (at-x[1])*fps/x[3]
                if a-.0001 <= f < b-.0001:
                    found.append((a, b, x, round(f)))
        if len(found) != 1:
            flags.append(dict(frame=target, detail=f'{word} 接触点出现 {len(found)} 次，无法确认完整动作'))
            continue
        a, b, x, f = found[0]
        _, start, n, rate, _, _ = x
        last = start + (n-1)*rate/fps
        entered, cleared = start <= m['enter']+EPS, last >= m['clear']-EPS
        item.update(actual=f, delta=f-target, start_frame=a, end_frame=b,
                    source_in=start, source_out=round(start+n*rate/fps, 6),
                    last_source=round(last, 6), speed=rate, entered=entered, cleared=cleared,
                    enter_frame=a+ceil((m['enter']-start-EPS)*fps/rate),
                    clear_frame=a+ceil((m['clear']-start-EPS)*fps/rate))
        aligned = a <= target < b and abs(f-target) <= u.get('tolerance', 3)
        handles = f-a >= u.get('lead', 4) and b-f >= u.get('tail', 5)
        item['complete'] = aligned and handles and entered and cleared
        if not aligned:
            flags.append(dict(frame=target, detail=f'{word} 接触与报读相差 {f-target:+d} 帧，请复核同期声'))
        if not handles:
            flags.append(dict(frame=target, detail=f'{word} 接触前后仅留 {f-a}、{b-f} 帧，动作余量不足'))
        if not entered:
            flags.append(dict(frame=a, detail=f'{word} 起势少了原片 {start-m["enter"]:.3f} 秒'))
        if not cleared:
            flags.append(dict(frame=b-1, detail=f'{word} 撤离未完成，末帧还差原片 {m["clear"]-last:.3f} 秒'))
        if rate > MAX_SPEED:
            flags.append(dict(frame=a, detail=f'{word} 当前为 {rate:g} 倍速，请检查动作节奏'))
    if u.get('action_windows') and len(marks) != len(u.get('events', [])):
        flags.append(dict(frame=0, detail='部分接触点缺少匹配的动作区间，未对这些接触点推算起势与撤离'))
    full = sum(e['complete'] for e in events)
    clear = sum(e['cleared'] for e in events)
    summary = (f'完整动作 {full}/{len(events)}，撤离完成 {clear}/{len(events)}'
               if events else '未提供可核对的动作区间')
    return dict(summary=summary, flags=flags, events=events)


def _fit(cfg, u, m, a, b, original, old_end, bounds):
    """Derive a speed interval from the contact, source handles and cut pair."""
    fps = cfg['fps']
    before, after = m['target']-a, b-m['target']
    if (b-a < max(15, cfg.get('min_frames', 1)) or
            before < max(1, u.get('lead', 4)) or after < max(1, u.get('tail', 5))):
        return
    at = m['at']
    # Leave adjacent observed actions out of this shot, including their exits.
    lo, hi = bounds
    cap = min(MAX_SPEED, (at-lo)*fps/before, (hi-at)*fps/after)
    cap = floor((cap+1e-9)*100)/100
    if cap < .6:
        return
    lead, tail = (at-m['enter'])*fps, (m['clear']-at)*fps
    # The final displayed sample is b-1. An exit exactly at b is invisible.
    needed = max(1., lead/before, tail/max(1, after-1))
    padded = max(1., lead/max(1, before-1), tail/max(1, after-3))
    best = None
    for wanted in (needed, padded):
        speed = min(cap, ceil(wanted*100-1e-9)/100)
        start = round(at-before*speed/fps, 6)
        if start < lo-EPS or start+(b-a)*speed/fps > hi+EPS:
            continue
        approach = before-lead/speed
        settle = after-1-tail/speed
        # First retain complete exits, then complete approaches. Only then
        # trade extra breathing room against speed and moving an existing cut.
        style = (8*(speed-1)**2 + .5*max(0, 1-approach) +
                 .65*max(0, 2-settle) + .012*abs(b-old_end))
        cost = (int(settle < -.0001), max(0, -settle*speed),
                int(approach < -.0001), max(0, -approach*speed), style)
        shot = [m['asset'], start, b-a, speed, original[4], 'cut']
        if best is None or cost < best[0]:
            best = cost, shot
    return best


def _cuts(fps, left, right, old):
    """Search every cut for tight pairs. Bound work on long idle intervals."""
    a, b = left['target'], right['target']
    if b-a <= 90:
        return range(a+1, b)
    anchors = [old, (a+b)//2]
    for speed in (1., MAX_SPEED):
        anchors += [a+ceil((left['clear']-left['at'])*fps/speed)+1,
                    b-ceil((right['at']-right['enter'])*fps/speed)]
    return sorted({f+d for f in anchors for d in range(-3, 4) if a < f+d < b})


def _run(cfg, u, spans, marks, i, j):
    """Shortest path over the shared cut positions of consecutive marked shots."""
    first, last = spans[i][0], spans[j-1][1]
    paths = {first: ((0, 0., 0, 0., 0.), [])}
    for k in range(i, j):
        m = marks[k]
        _, old_end, original = spans[k]
        asset = cfg['assets'][m['asset']]
        lo, hi = asset['start'], asset['end']
        for w in u['action_windows']:
            if w['asset'] != m['asset']:
                continue
            if w['at'] < m['at']:
                lo = max(lo, w['clear'])
            if w['at'] > m['at']:
                hi = min(hi, w['enter'])
        ends = [last] if k == j-1 else _cuts(cfg['fps'], m, marks[k+1], old_end)
        next_paths = {}
        for b in ends:
            for a, (cost, shots) in paths.items():
                option = _fit(cfg, u, m, a, b, original, old_end, (lo, hi))
                if option is None:
                    continue
                extra, shot = option
                total = tuple(c+d for c, d in zip(cost, extra))
                if b not in next_paths or total < next_paths[b][0]:
                    next_paths[b] = total, shots+[shot]
        paths = next_paths
    return paths[last][1] if last in paths else None


def _safe(cfg, u, src, new):
    """Preserve previously achieved evidence, timing and story coverage."""
    from . import auto_director as ad, story_review
    if (sum(x[2] for x in new['shots']) != u['frames'] or
            len(new['shots']) > cfg.get('max_shots', 6) or
            any(x[2] < max(15, cfg.get('min_frames', 1)) or x[0] in u.get('forbid', [])
                for x in new['shots'])):
        return False
    old, row = ad._row(cfg, u, src), ad._row(cfg, u, new)
    if (tuple(row['after']) > tuple(old['after']) or
            not ad._confirmed(old, u).issubset(ad._confirmed(row, u)) or
            ad._headroom(new, u, cfg) > ad._headroom(src, u, cfg)):
        return False
    if u.get('story'):
        prior = story_review._facts(cfg, u, src)[2]
        current = story_review._facts(cfg, u, new)[2]
        if any(b['covered'] < a['covered'] or b['delay'] > a['delay'] for a, b in zip(prior, current)):
            return False
    return True


def _rank(report):
    events = report['events']
    return (sum(e['actual'] != e['target'] for e in events),
            sum(not e['cleared'] for e in events),
            sum(max(0., e['clear']-e['last_source']) for e in events if 'last_source' in e),
            sum(not e['complete'] for e in events),
            sum(max(0., e['source_in']-e['enter']) for e in events if 'source_in' in e),
            len(report['flags']))


def refine(cfg, u, seg):
    """Return a fresh segment and its inspection. Never edit locked material."""
    out = deepcopy(seg)
    report = inspect(cfg, u, out)
    if (u.get('locked') or seg.get('locked') or not report['events'] or
            (not report['flags'] and all(e['actual'] == e['target'] for e in report['events']))):
        return out, report
    spans = list(_spans(out['shots']))
    slots = {}
    for k, (a, b, shot) in enumerate(spans):
        matches = [m for m in report['events'] if m['asset'] == shot[0] and a <= m['target'] < b]
        if len(matches) == 1 and not cfg['assets'][shot[0]].get('locked'):
            slots[k] = matches[0]
    for i in sorted(slots):
        if i-1 in slots:
            continue
        j = i+1
        while j in slots:
            j += 1
        shots = _run(cfg, u, spans, slots, i, j)
        if not shots:
            continue
        candidate = deepcopy(out)
        candidate['shots'][i:j] = shots
        test = inspect(cfg, u, candidate)
        if _rank(test) < _rank(report) and _safe(cfg, u, out, candidate):
            out, report = candidate, test
    return out, report
