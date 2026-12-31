"""Reserve source intervals across sections, with fixed timeline cuts and sound."""
from copy import deepcopy
import re

from . import auto_director as ad, editorial_balance as balance, source_reuse as reuse
from . import semantic_recheck, story_review


def _movable(cfg, unit, seg, key):
    asset = cfg['assets'][key]
    if not balance.movable(cfg, unit, seg, key) or not asset.get('preview_ok', True):
        return False
    if key in unit.get('forbid', ()) or unit.get('opening'):
        return False
    for obj in (cfg, unit, seg, asset):
        if any(obj.get(k) for k in ('locked', 'preserve_shots', 'confirmed_fx', 'recorded_events',
                                    'source_audio', 'original_audio', 'keep_audio', 'action_windows')):
            return False
        for name in ('must_use', 'required', 'mandatory', 'pinned'):
            value = obj.get(name)
            if value and (not isinstance(value, (list, tuple, set, dict)) or key in value):
                return False
    return True


def _requirements(unit, seg, left, right, asset):
    roles = set(asset.get('roles', ()))
    wanted = set()
    for goal in unit.get('sight', ()):
        if balance.hit(*goal['range'], left, right):
            wanted.update(goal['roles'])
    for name in ('story', 'intent'):
        for item in unit.get(name, ()):
            a, b, _ = unit['cues'][item['cue']]
            if balance.hit(a, b, left, right):
                for field in ('roles', 'direct', 'support'):
                    wanted.update(item.get(field, ()))
    for frame, sound in seg.get('fx', ()):
        if left <= frame < right:
            wanted.update(unit.get('sound_roles', {}).get(sound, ()))
    return roles & wanted or roles


def _protected(unit, seg, left, right):
    if any(balance.hit(*p['range'], left, right) for p in unit.get('response_windows', ())):
        return True
    for tag in seg.get('labels', ()):
        if not balance.hit(*tag[:2], left, right):
            continue
        # Only generic illustration notices carry no claim about an exact action.
        if semantic_recheck.confirmed(tag, unit, seg) or not re.fullmatch(
                r'(?:画面|样本|素材|场景)?(?:示例|示意)', tag[4]):
            return True
    return False


def _bounds(asset, goals, key, roles):
    lo, hi = reuse._span(asset)
    ranges = [asset.get('safe_range'), asset.get('visual', {}).get('supported')]
    for g in goals:
        ranges.extend((g.get('source'), g.get('source_by_asset', {}).get(key)))
    ranges.extend(asset.get('role_bounds', {}).get(r) for r in roles)
    for pair in ranges:
        if pair:
            lo, hi = max(lo, pair[0]), min(hi, pair[1])
    return lo, hi


def _expressions(asset, start, end):
    for item in asset.get('expressions') or ():
        if not isinstance(item, dict) or not item.get('kind'):
            continue
        a, b = item.get('start'), item.get('end')
        if not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
            continue
        p, q = item.get('peak', (a, b))
        if balance.hit(p, q, start, end) >= min((q-p)*.9, .35) and q > p:
            yield item['kind']


def _variants(cfg, unit, seg, index, left, right, others):
    shot = seg['shots'][index]
    key, t, frames, speed, move, transition = shot
    library, fps = cfg['assets'], cfg['fps']
    src = library[key]
    if not _movable(cfg, unit, seg, key) or _protected(unit, seg, left, right):
        return
    roles = _requirements(unit, seg, left, right, src)
    goals = [g for name in ('beats', 'needs') for g in unit.get(name, ())
             if key in g['assets'] and balance.hit(*g['range'], left, right)]
    if not roles and not goals:
        return
    old = set(_expressions(src, t, t+frames*speed/fps))
    illustrative = any(not item.get('direct') and balance.hit(
        *unit['cues'][item['cue']][:2], left, right) for item in unit.get('intent', ()))
    keys = [key]
    if unit.get('recall') and roles and not illustrative:
        keys.extend(k for k in unit.get('alternates', ()) if k in library and k != key
                    and not any(x[0] == k for x in seg['shots']))
    for k in dict.fromkeys(keys):
        asset = library[k]
        if not _movable(cfg, unit, seg, k) or not roles.issubset(asset.get('roles', ())):
            continue
        if any(k not in g['assets'] for g in goals):
            continue
        lo, hi = _bounds(asset, goals, k, roles)
        sid, offset = asset.get('source_id', k), asset.get('source_offset', 0)
        used = [(a-offset, b-offset) for name, a, b, _ in others if name == sid]
        rates = {speed if k == key else 1}
        if asset.get('retime_ok') and .7 <= speed <= 1.15:
            rates.update(v for v in (.7, .8, .9, 1) if v <= speed)
        visual = asset.get('visual', {})
        windows = asset.get('windows', ())
        for rate in sorted(rates, reverse=True):
            duration = frames*rate/fps
            starts = {lo, hi-duration, t}
            for a, b in used:
                starts.update((a-duration, b))
            for item in windows:
                starts.update((item['start'], item.get('end', hi)-duration))
            for item in asset.get('expressions') or ():
                if isinstance(item, dict) and 'peak' in item:
                    a, b = item['peak']
                    starts.update((a, b-duration))
            for at in sorted({round(p, 6) for p in starts}):
                end = at+duration
                if at < lo or end > hi+1e-6 or (k == key and at == t and speed == rate):
                    continue
                if any(balance.hit(a, b, at, end) > 1e-6
                       for field in ('soft', 'dark', 'overexposed', 'underexposed', 'clipped', 'unsafe')
                       for a, b in visual.get(field, ())):
                    continue
                if any(w.get('quality', 100) < 65 and
                       balance.hit(at, end, w['start'], w.get('end', hi)) > 1e-6 for w in windows):
                    continue
                fresh = set(_expressions(asset, at, end))
                if old - fresh:
                    # A generic example can show another marked action of the
                    # same class. Keep eye contact and distinctive reactions.
                    if not (illustrative and fresh and old - fresh <= {'turn', 'leave', 'approach'}):
                        continue
                edge = sum(balance.hit(a, b, at, end) for a, b in visual.get('edge', ()))
                if edge and (move == 'tight' or not fresh):
                    continue
                yield [k, at, frames, rate, move, transition], edge


def _safe(cfg, unit, original, trial):
    if not balance.safe(cfg, unit, original, trial):
        return False
    a, b = (ad._row(cfg, unit, s) for s in (original, trial))
    if any(y['overlap'] < x['overlap'] for x, y in zip(a['evidence'], b['evidence'])):
        return False
    if any(y['longest'] < x['longest'] for x, y in zip(
            a['craft']['timing']['matches'], b['craft']['timing']['matches'])):
        return False
    old, new = (story_review._facts(cfg, unit, s)[2] for s in (original, trial))
    return all(x['covered'] <= y['covered'] and x['delay'] >= y['delay'] for x, y in zip(old, new))


def _counts(cfg, segments):
    rows = reuse.measure(cfg, segments)
    total = sum(row['overlap_frames'] for row in rows)
    adjacent = 0
    for i in range(1, len(segments)):
        sub = dict(cfg, units=cfg['units'][i-1:i+1])
        adjacent += reuse.measure(sub, segments[i-1:i+1])[1]['overlap_frames']
    return total, adjacent


def schedule(cfg, plan):
    """Reconsider both owners of a collision. Return a private copy and per-unit notes."""
    result = deepcopy(plan)
    segments = result['segments']
    notes = [[] for _ in segments]
    total, adjacent = _counts(cfg, segments)
    if not total:
        return result, notes
    # An approved reprise depends on the original take remaining in place too.
    reserved = {tuple(owner) for row in reuse.measure(cfg, segments) for item in row['items']
                if item['allowed'] for owner in item['earlier']}
    slots = [(i, j, l, r) for i, seg in enumerate(segments)
             for j, (l, r, _) in enumerate(ad.spans(seg['shots']))]
    # Later shots get first choice. A second pass can use space freed upstream.
    for _ in range(2):
        baseline = total
        for i, j, left, right in reversed(slots):
            if not total:
                break
            unit, seg = cfg['units'][i], segments[i]
            shot = seg['shots'][j]
            sid, start, end, still = reuse._source(cfg, shot)
            if still or (i, j) in reserved:
                continue
            taken = [(m, reuse._source(cfg, segments[m]['shots'][n]))
                     for m, n, *_ in slots if (i, j) != (m, n)]
            if not any(m != i and sid == k and balance.hit(start, end, a, b)>1e-6
                       for m, (k, a, b, _) in taken):
                continue
            candidates = []
            for alt, edge in _variants(cfg, unit, seg, j, left, right, [x for m, x in taken]):
                name, a, b, _ = reuse._source(cfg, alt)
                if any(balance.hit(a, b, p, q)>1e-6 and (k != sid or not balance.hit(start, end, p, q))
                       for m, (k, p, q, _) in taken if k == name):
                    continue
                trial = dict(seg, shots=seg['shots'].copy())
                trial['shots'][j] = alt
                updated = segments.copy()
                updated[i] = trial
                count, close = _counts(cfg, updated)
                if count >= total or close > adjacent:
                    continue
                cost = count + .3*close + 12*(alt[0] != shot[0]) + 10*abs(alt[3]-shot[3])
                candidates.append((cost, abs(alt[1]-shot[1]), count, close, alt, edge, trial))
            for _, _, count, close, alt, edge, trial in sorted(candidates, key=lambda z: z[:5]):
                if not _safe(cfg, unit, seg, trial):
                    continue
                segments[i] = trial
                text = (f'{shot[0]} {shot[1]:.2f} 秒 {shot[3]:g} 倍改用 {alt[0]} '
                        f'{alt[1]:.2f} 秒 {alt[3]:g} 倍，全片重复 {total} → {count} 帧，'
                        f'相邻段重复 {adjacent} → {close} 帧')
                notes[i].append(dict(kind='跨段调度', action='apply', frame=left, text=text))
                if edge:
                    notes[i].append(dict(kind='跨段调度', action='review', frame=left,
                                         text=f'{alt[0]} 有已标注的贴边动作，核对主体是否完整入画'))
                total, adjacent = count, close
                break
        if total == baseline:
            break
    for i, row in enumerate(reuse.measure(cfg, segments)):
        for item in row['items']:
            if not item['allowed'] and any(m != i for m, _ in item['earlier']):
                notes[i].append(dict(kind='跨段调度', action='review', frame=item['frame'],
                                     text=f"{item['asset']} 仍重复 {item['frames']} 帧，未找到更合适的同类区间，请核对"))
    return result, notes
