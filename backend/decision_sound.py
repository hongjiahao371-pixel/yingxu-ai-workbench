"""Conservative changes to a compact edit's optional sound layers, in local frames."""
from copy import deepcopy
from .edit_craft import finite, merge, dips


_AVAILABLE = ('tap', 'chime', 'swish', 'water')


def _recorded(unit, events, n):
    if unit.get('recorded_events') is not True:
        return []
    tolerance = unit.get('tolerance', 3)
    return [e['actual'] for e in events
            if type(e.get('actual')) is int and 0 <= e['actual'] < n
            and type(e.get('target')) is int and 0 <= e['target'] < n
            and e.get('delta') == e['actual'] - e['target']
            and abs(e['delta']) <= tolerance]


def _goals(unit, seg, fps):
    n = unit['frames']
    quiet, cues = [], []
    words = [x[0] for x in unit.get('cues', [])]
    cuts = []
    pos = 0
    for shot in seg.get('shots', []):
        cuts.append(pos)
        pos += shot[2]
    for intent in unit.get('sound_intent', []):
        a, b = intent['range']
        if not (type(a) is type(b) is int and 0 <= a < b <= n):
            raise ValueError('声音提示区间无效')
        if intent['type'] == 'quiet':
            quiet.append((a, b))
        elif intent['type'] == 'cue':
            kinds = tuple(k for k in intent.get('sounds', []) if k in _AVAILABLE)
            if not kinds:
                continue  # no explicit palette choice in the supplied intent
            nearest = [t for t in words if a <= t < b and t-a <= fps*.4]
            if not nearest:
                nearest = [t for t in cuts if a <= t < b]
            at = intent.get('frame', min(nearest, default=a))
            if not (type(at) is int and a <= at < b):
                raise ValueError('声音落点不在指定区间内')
            cues.append((a, b, at, kinds))
    return merge(quiet), sorted(cues)


def apply(unit, seg, fps, events, limit=3):
    """Return an independent plan and human-readable edits. Never change picture or VO."""
    if not finite(fps) or fps <= 0 or type(limit) is not int or limit < 0:
        raise ValueError('帧率或声音点预算无效')
    n = unit['frames']
    budget = min(3, limit)
    out = deepcopy(seg)
    edits = []

    def log(frame, text):
        edits.append(dict(kind='声音', text=text, frame=frame))

    quiet, cues = _goals(unit, seg, fps)
    recorded = _recorded(unit, events, n)
    bed = dips(out, n)
    if (out.get('music') or [0])[0]:
        for a, b in quiet:
            if any(max(a, l) < min(b, r) for l, r, _ in bed):
                continue  # preserve manual gain and fades
            if len(bed) < 2:
                bed.append([a, b, -6])
                log(a, f'第 {a}–{b} 帧配乐收低 6 dB，为转折留白')
        if bed:
            out['dips'] = sorted(bed)

    def blocked(t):
        if any(a <= t < b for a, b in quiet):
            return '转折处留白'
        if any(abs(t - p) < .22*fps for p in recorded):
            return '保留已确认的现场动作声'
        return ''

    pool = []
    for t, key in seg.get('fx', []):
        if type(t) is not int or not 0 <= t < n or not isinstance(key, str):
            raise ValueError('音效帧或类型无效')
        reason = blocked(t)
        if reason:
            log(t, f'{reason}，撤下 {key}')
        else:
            pool.append((t, key))
    pool.sort()
    chosen = []

    def room(t):
        return len(chosen) < budget and all(abs(p - t) >= .28*fps for p, _ in chosen)

    # Reserve all fitting points before adding cues. A point may serve several goals.
    # Re-running then protects each newly aligned point, even for overlapping goals.
    matches = []
    for t, key in pool:
        offsets = [abs(t-at) for a, b, at, kinds in cues if a <= t < b and key in kinds]
        if offsets:
            matches.append((-len(offsets), min(offsets), t, key))
    for _, _, t, key in sorted(matches):
        if room(t):
            chosen.append((t, key))
            pool.remove((t, key))

    for a, b, at, kinds in cues:
        if any(a <= t < b and k in kinds for t, k in chosen):
            continue
        if blocked(at) or not room(at):
            continue
        nearby = min(((f, k) for f, k in pool if k in kinds and abs(f-at) <= .45*fps),
                     key=lambda x: (abs(x[0]-at), x), default=None)
        if nearby:
            old, key = nearby
            pool.remove(nearby)
            log(at, f'{key} 从第 {old} 帧对齐至第 {at} 帧')
        else:
            key = kinds[0]
            log(at, f'在标记的提示位置添加 {key}')
        chosen.append((at, key))

    for t, key in pool:
        if room(t):
            chosen.append((t, key))
        else:
            why = '声音点已满' if len(chosen) == budget else '提示音过密'
            log(t, f'{why}，撤下 {key}')
    if 'fx' in out or chosen:
        out['fx'] = [list(x) for x in sorted(chosen)]
    return out, sorted(edits, key=lambda e: e['frame'])
