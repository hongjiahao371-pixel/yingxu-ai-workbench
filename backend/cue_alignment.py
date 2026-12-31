"""Compare measured movement with the preceding named cue, in local frames.

Keep every cut, cue and audio instruction. Only the source in-point and the
constant rate of a single already complete action may change.
"""
from copy import deepcopy
from math import ceil

from . import action_flow as flow, revision_review as rr


def inspect(cfg, u, s):
    """Count visible overlap with *another* named action, excluding cue gaps."""
    report = flow.inspect(cfg, u, s)
    events = report['events']
    cues = u.get('cues', ())
    names = {rr.clean(word) for _, _, _, word in u.get('events', ())}
    identified = []
    for a, b, text in cues:
        title = rr.clean(text)
        hits = {name for name in names if name and name in title}
        # A caption naming several actions gives no unique timing cue.
        if len(hits) == 1:
            identified.append((a, b, text, next(iter(hits))))
    for e in events:
        e.update(cue_start=None, cue_end=None, cue_text='', previous_text='',
                 overlap_frames=0, overlaps=[])
        word = rr.clean(e['word'])
        matches = [(a, b, text) for a, b, text, name in identified
                   if name == word and a <= e['target'] < b]
        if len(matches) != 1:
            continue
        start, end, title = matches[0]
        e.update(cue_start=start, cue_end=end, cue_text=title)
        if not e['complete']:
            continue
        for a, b, text, name in identified:
            if b > start or name == word:
                continue
            left, right = max(a, e['enter_frame']), min(b, e['actual'])
            if left < right:
                e['overlaps'].append(dict(start=left, end=right, text=text))
                e['overlap_frames'] += right-left
                e['previous_text'] = text
    total = sum(e['overlap_frames'] for e in events)
    known = sum(e['complete'] and e['cue_start'] is not None for e in events)
    summary = (f'可核对动作 {known}/{len(events)}，入画与其他报读字幕重叠 {total} 帧'
               if known else '缺少完整动作或可唯一对应的字幕，未估算重叠')
    return dict(report, summary=summary, overlap_frames=total)


def _options(cfg, u, e, shot):
    """Use the same displayed-sample convention as action_flow.inspect."""
    key, _, count, old_speed, move, transition = shot
    src = cfg['assets'][key]
    if (transition != 'cut' or src.get('locked') or src.get('excluded')
            or src.get('retime_ok') is False or e.get('locked')):
        return
    lo, hi = src.get('subject_range') or (src['start'], src['end'])
    lo, hi = max(lo, src['start']), min(hi, src['end'])
    for window in u['action_windows']:
        if window['asset'] == key:
            if window['at'] < e['at']:
                lo = max(lo, window['clear'])
            elif window['at'] > e['at']:
                hi = min(hi, window['enter'])
    fps = cfg['fps']
    slack = min(2, u.get('motion_slack', 0), u.get('tolerance', 3), abs(e['delta']))
    first = e['start_frame']
    for delta in range(-slack, slack+1):
        contact = e['target'] + delta
        if contact >= e['cue_end'] or contact-first < u.get('lead', 4):
            continue
        if e['end_frame']-contact < u.get('tail', 5):
            continue
        for tick in range(ceil(max(.6, old_speed)*100), round(flow.MAX_SPEED*100)+1):
            speed = tick/100
            start = round(e['at']-(contact-first)*speed/fps, 6)
            if start < lo or start+count*speed/fps > hi+flow.EPS:
                continue
            if start > e['enter']+flow.EPS or start+(count-1)*speed/fps < e['clear']-flow.EPS:
                continue
            enter = first + ceil((e['enter']-start-flow.EPS)*fps/speed)
            if enter >= contact or (e['overlap_frames'] and enter < e['enter_frame']):
                continue
            gain = sum(max(0, min(enter, z['end'])-z['start']) for z in e['overlaps'])
            if gain or abs(delta) < abs(e['delta']):
                # Prefer an exact contact over a marginally shorter overlap.
                yield (abs(delta), -gain, speed), [key, start, count, speed, move, transition]


def refine(cfg, u, s):
    """Return an independent segment and an audit log. No synthetic marks."""
    out = deepcopy(s)
    notes = []
    if (not u.get('action_windows') or not u.get('events') or u.get('locked')
            or s.get('locked') or u.get('preserve_shots')):
        return out, notes
    report = inspect(cfg, u, out)
    if (len(report['events']) != len(u['events']) or report['flags']
            or not report['overlap_frames']):
        return out, notes
    from .editorial_balance import safe
    shots = {a: i for i, (a, b, _) in enumerate(flow._spans(out['shots']))}
    for j in range(len(report['events'])):
        e = report['events'][j]
        if e['cue_start'] is None or not (e['overlap_frames'] or e['delta']):
            continue
        first = e['start_frame']
        if sum(v['start_frame'] == first for v in report['events']) != 1:
            continue
        idx = shots[first]
        for _, shot in sorted(_options(cfg, u, e, out['shots'][idx])):
            test = deepcopy(out)
            test['shots'][idx] = shot
            check = inspect(cfg, u, test)
            new = check['events'][j]
            if (check['flags'] or new['overlap_frames'] > e['overlap_frames']
                    or (new['overlap_frames'] == e['overlap_frames']
                        and abs(new['delta']) >= abs(e['delta']))
                    or any(not v['complete'] or abs(v['delta']) > 2 for v in check['events'])
                    or not safe(cfg, u, out, test)):
                continue
            out, report = test, check
            detail = (f"入画从第 {e['enter_frame']} 帧移至第 {new['enter_frame']} 帧，"
                      f"与前文字幕重叠从 {e['overlap_frames']} 帧缩短到 {new['overlap_frames']} 帧"
                      if new['overlap_frames'] < e['overlap_frames'] else
                      f"接触从第 {e['actual']} 帧移至第 {new['actual']} 帧")
            notes.append(dict(frame=new['enter_frame'], kind='动作对位', action='apply',
                text=(f"「{e['word']}」{detail}。整镜 {new['speed']:g} 倍速，"
                      f"接触偏差 {new['delta']} 帧，第 {new['clear_frame']} 帧撤离。")))
            break
    return out, notes
