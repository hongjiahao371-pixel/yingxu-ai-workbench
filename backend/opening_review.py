"""Opt-in opening checks. Local frames are half-open, source time is in seconds.

Activity is measured image change, never proof of a specific subject action.
The turn and its roles are supplied by the editor. Never infer them from copy.
"""
from copy import deepcopy
from math import ceil

from . import auto_director as ad, edit_craft, story_review as story


def _interval(x, fps, lo, hi):
    # At speed v, sample i appears at t+i*v/fps. Exclude a sample exactly at hi.
    def frame(t):
        return max(0, min(x[2], ceil((t-x[1])*fps/x[3]-1e-7)))
    return frame(lo), frame(hi)


def _motion(asset, x, fps, limit):
    visual = asset.get('visual', {})
    spans = []
    if not asset.get('still'):
        left, right = asset.get('subject_range', (asset['start'], asset['end']))
        for a, b in visual.get('activity', ()):
            p, q = _interval(x, fps, max(left, a), min(right, b))
            if p < min(q, limit):
                spans.append((p, min(q, limit)))
    merged = edit_craft.merge(spans)
    return dict(asset=x[0], frames=limit, source_in=x[1], speed=x[3],
                observed=bool(asset.get('still') or 'activity' in visual),
                intervals=[list(pair) for pair in merged],
                active_frames=sum(b-a for a, b in merged),
                longest=max((b-a for a, b in merged), default=0))


def _roles_at(asset, x, fps, frame):
    roles = set(asset.get('roles', ()))
    if asset.get('still'):
        return roles
    t = x[1]+frame*x[3]/fps
    a, b = asset.get('subject_range', (asset['start'], asset['end']))
    if not a <= t < b:
        return set()
    return {k for k in roles if k not in asset.get('role_bounds', {}) or
            asset['role_bounds'][k][0] <= t < asset['role_bounds'][k][1]}


def inspect(cfg, u, s):
    opt = u.get('opening')
    if not opt:
        return dict(summary='本段未指定开场检查', penalty=0, flags=[], first=None,
                    streaks=[], turn=None)
    fps, lib = cfg['fps'], cfg['assets']
    end = opt.get('turn', u['frames'])
    if type(end) is not int or not 0 < end <= u['frames']:
        raise ValueError('开场转折帧超出段落')
    spans = list(ad.spans(s['shots']))
    flags, runs = [], []

    def flag(frame, kind, detail, points):
        flags.append(dict(frame=frame, kind=kind, detail=detail, weight=round(points, 3)))

    first_shot = spans[0][2]
    limit = min(end, first_shot[2], max(1, round(opt.get('first_seconds', 1.5)*fps)))
    first = _motion(lib[first_shot[0]], first_shot, fps, limit)
    first['ok'] = first['longest'] >= min(limit, max(1, round(.18*fps)))
    if not first['ok']:
        message = '未检出持续动势' if first['observed'] else '缺少动势测量'
        flag(0, '首镜动势', f'首镜前 {limit} 帧{message}，请看实片确认', 3 if first['observed'] else 0)

    # Do not count deliberate evidence holds after the turn against the opening.
    for l, r, x in spans:
        asset = lib[x[0]]
        if l >= end or not asset.get('still') or asset.get('reading'):
            continue
        if not runs or runs[-1]['end'] != l:
            runs.append(dict(start=l, assets=[]))
        runs[-1]['assets'].append(x[0])
        runs[-1]['end'] = min(r, end)
    threshold = round(opt.get('max_still_seconds', 2.8)*fps)
    for run in runs:
        n = run['end']-run['start']
        count = len(run['assets'])
        run.update(frames=n, count=count, excessive=count >= 2 and n > threshold)
        if run['excessive']:
            flag(run['start'], '连续照片', f'连续 {count} 张照片共 {n/fps:.2f} 秒，检查能否用同义实拍衔接',
                 min(10, (n-threshold)/fps*1.5+count-1))

    turn = None
    if end < u['frames']:
        before = next((l, x) for l, r, x in spans if l < end <= r)
        after = next((l, x) for l, r, x in spans if l <= end < r)
        l, x = before
        r, y = after
        roles = _roles_at(lib[x[0]], x, fps, end-1-l)
        landed = _roles_at(lib[y[0]], y, fps, end-r)
        motion = _motion(lib[x[0]], x, fps, x[2])
        life_ok = not opt.get('life_roles') or bool(roles.intersection(opt['life_roles']))
        turn_ok = not opt.get('turn_roles') or bool(landed.intersection(opt['turn_roles']))
        turn = dict(frame=end, before=x[0], after=y[0], life_ok=life_ok, turn_ok=turn_ok,
                    cut=r == end, motion=motion)
        if not life_ok:
            flag(l, '生活铺垫', '转折前一帧缺少指定生活场景依据', 3)
        if not turn_ok:
            flag(end, '转折依据', '转折首帧缺少指定实拍依据', 5)
        if not turn['cut']:
            flag(end, '转折剪点', '转折词与画面切换未对齐', 1)
        if life_ok and opt.get('life_roles') and motion['observed'] and motion['longest'] < max(1, round(.18*fps)):
            flag(l, '生活动势', '转折前一镜未检出持续动势，检查生活场景是否自然', 1.5)
    longest = max((z['frames'] for z in runs if z['count'] >= 2), default=0)
    summary = (f"首镜动势 {first['active_frames']}/{limit} 帧" if first['observed'] else '首镜动势未测')
    summary += f'，连续照片最长 {longest/fps:.2f} 秒'
    if turn:
        summary += f'，转折第 {end} 帧' + ('前后场景匹配' if life_ok and turn_ok else '需核实场景')
    return dict(summary=summary, penalty=round(sum(f['weight'] for f in flags), 3),
                flags=flags, first=first, streaks=runs, turn=turn, max_still_frames=threshold)


def _reserved(cfg, u):
    """Keep later evidence and its aliases available for the designated cue."""
    units = cfg.get('units', ())
    start = next((i+1 for i, unit in enumerate(units) if unit.get('id') == u.get('id')), 0)
    keys = set(u['opening'].get('reserve_assets', ()))
    roles = set(u['opening'].get('reserve_roles', ())) | set(u['opening'].get('turn_roles', ()))
    for future in units[start:]:
        for field in ('beats', 'needs'):
            for goal in future.get(field, ()):
                keys.update(goal['assets'])
        for goal in future.get('sight', ()):
            if goal.get('sequence'):
                roles.update(goal['roles'])
    return {a.get('source_id', key) for key, a in cfg['assets'].items()
            if key in keys or roles.intersection(a.get('roles', ()))}


def _options(cfg, u, s, l, r, x):
    from .editorial_balance import movable
    lib, fps = cfg['assets'], cfg['fps']
    used = {lib[z[0]].get('source_id', z[0]) for z in s['shots']} | _reserved(cfg, u)
    goals = [g for k in ('needs', 'beats') for g in u.get(k, ()) if story._hits(l, r, *g['range'])]
    wanted = [set(g['roles']) for g in u.get('story', ()) if story._hits(l, r, *u['cues'][g['cue']][:2])]
    wanted.extend(set(g['roles']) for g in u.get('sight', ()) if story._hits(l, r, *g['range']))
    if r == u['opening'].get('turn') and u['opening'].get('life_roles'):
        wanted.append(set(u['opening']['life_roles']))
    if not wanted:
        wanted.append(set(lib[x[0]].get('roles', ())))
    for key in sorted(set(u.get('alternates', ()))-set(u.get('forbid', ()))):
        a = lib.get(key)
        if not a or not movable(cfg, u, s, key) or a.get('source_id', key) in used:
            continue
        roles = set(a.get('roles', ()))
        if any(not roles.intersection(w) for w in wanted) or any(key not in g['assets'] for g in goals):
            continue
        bounds = [(a['start'], a['end'])]
        if a.get('subject_range'):
            bounds.append(a['subject_range'])
        for g in goals:
            if src := g.get('source_by_asset', {}).get(key, g.get('source')):
                bounds.append(src)
        bounds.extend(v for k, v in a.get('role_bounds', {}).items() if any(k in w for w in wanted))
        duration = (r-l)/fps
        lo, hi = max(v[0] for v in bounds), min(v[1] for v in bounds)-duration
        visual = a.get('visual', {})
        windows = a.get('moments') or [(lo, hi+duration, '')]
        for p, q, _ in windows:
            left, right = max(lo, p), min(hi, q-duration)
            for start, stop in visual.get('activity', ()):
                if stop <= left or start >= right+duration:
                    continue
                t = round(max(left, min(right, start-.2)), 6)
                if t < left or t > right+1e-6:
                    continue
                if any(story._hits(t, t+duration, a0, b0) for k in ('edge', 'soft') for a0, b0 in visual.get(k, ())):
                    continue
                y = [key, t, x[2], 1, *x[4:]]
                m = _motion(a, y, fps, y[2])
                if m['longest'] >= max(1, round(.25*fps)):
                    yield m['longest'], y


def refine(cfg, u, s):
    """Replace only stills in excessive runs, keeping every cut and camera move."""
    from .editorial_balance import safe
    out, notes = deepcopy(s), []
    opt = u.get('opening')
    if not opt:
        return out, notes
    report = inspect(cfg, u, out)
    frozen = (u.get('locked') or s.get('locked') or u.get('preserve_shots') or u.get('events')
              or not u.get('recall') or u.get('montage') or u.get('confirmed_fx') or s.get('confirmed_fx'))
    if not frozen:
        for i, (l, r, x) in enumerate(ad.spans(out['shots'])):
            if not any(run['excessive'] and run['start'] <= l < r <= run['end'] for run in report['streaks']):
                continue
            a = cfg['assets'][x[0]]
            if any(a.get(k) for k in ('locked', 'reading', 'screen', 'repeatable', 'excluded')):
                continue
            if any(story._hits(l, r, p, q) for p, q, *_ in s.get('labels', ())):
                continue
            for active, y in sorted(_options(cfg, u, out, l, r, x), key=lambda z: -z[0]):
                trial = deepcopy(out)
                trial['shots'][i] = y
                after = inspect(cfg, u, trial)
                if after['penalty'] >= report['penalty'] or not safe(cfg, u, out, trial):
                    continue
                if u.get('story'):
                    old, new = (story._facts(cfg, u, z)[2] for z in (out, trial))
                    if any(v['covered'] < w['covered'] or v['delay'] > w['delay'] for w, v in zip(old, new)):
                        continue
                out['shots'][i] = y
                report = after
                notes.append(dict(frame=l, kind='开场实拍', action='apply',
                                  text=f'{x[0]} → {y[0]}，源入点 {y[1]:.3f} 秒，连续动势 {active} 帧，保留剪点与景别'))
                break
    notes.extend(dict(frame=f['frame'], kind=f['kind'], text=f['detail'], action='review')
                 for f in report['flags'])
    return out, notes
