"""Local music automation and read-only stem checks for the compact director.

An emotion mark is {type, range:[first, stop], text?, db?}. A dip describes
the hold, in half-open frames. Its attack precedes first and its release starts
at stop. Both the mixer and the plotted plan sample the same dB function.
"""
from copy import deepcopy
from math import ceil, log10
from pathlib import Path

import numpy as np

from .edit_craft import dips, finite


_LEVEL = {'quiet': -10, 'space': -4, 'cue': -3, 'steady': 0}
_PRIORITY = {'quiet': 3, 'space': 2, 'cue': 1}
_DURATION = {'tap': .062, 'chime': .32, 'water': .302, 'swish': .26}


def _marks(cfg, u):
    n, fps = u['frames'], cfg['fps']
    if type(n) is not int or n < 1 or not finite(fps) or not 0 < fps <= 240:
        raise ValueError('情绪曲线需要有效的段长与帧率')
    result = []
    for mark in u.get('emotion', []):
        a, b = mark['range']
        kind = mark['type']
        if kind not in _LEVEL or not (type(a) is type(b) is int and 0 <= a < b <= n):
            raise ValueError('情绪标记类型或段内帧范围无效')
        db = mark.get('db', _LEVEL[kind])
        if not finite(db) or not (db == 0 if kind == 'steady' else -18 <= db <= -2):
            raise ValueError('收低幅度须在 −18 至 −2 dB 之间，平稳段请省略幅度')
        result.append(dict(range=[a, b], type=kind, db=db, text=mark.get('text', '')))
    return result


def _music(seg):
    return bool((seg.get('music') or [0])[0])


def _db_curve(times, spans, rate):
    """Use the deeper attenuation where ramps overlap. Never stack gains."""
    level = np.zeros(len(times), dtype=float)
    for left, right, db in spans:
        down = rate * min(.38, .12 - .018 * db)
        up = rate * min(.56, .22 - .023 * db)
        i, j = times.searchsorted([left - down, right + up])
        t = times[i:j]
        distance = np.maximum(0, np.maximum((left-t) / down, (t-right) / up))
        level[i:j] = np.minimum(level[i:j], db * (.5 + .5 * np.cos(np.pi * distance)))
    return level


def _quiet_control(bed, unit, spans, fps, rate, times):
    """Softly contain crescendos inside explicit quiet marks only.

    Use overlapping 240 ms energy windows with lookahead. Their envelopes
    take the minimum rather than adding, so nearby accents cannot compound.
    """
    marks = [m for m in _marks(dict(fps=fps), unit) if m['type'] == 'quiet']
    if not marks or unit.get('locked'):
        return 0.
    ref = _reference(unit['frames'], fps, spans)
    if not ref:
        return 0.
    def sample(f):
        return round(f * rate / fps)
    start, end = map(sample, ref)
    base = np.mean(np.square(bed[start:end], dtype=np.float64))
    if base < 1e-10:
        return 0.
    size = max(1, round(.24 * rate))
    corrections = []
    for mark in marks:
        left, right = map(sample, mark['range'])
        for i in range(left, right, max(1, size//2)):
            j = min(i + size, right)
            if j-i < size//2:
                break
            power = np.mean(np.square(bed[i:j], dtype=np.float64))
            # Leave small fluctuations untouched. Tame only energy more
            # than 2 dB above the normal dry bed, at a 6:1 ratio.
            excess = _db(power / base) - 2
            if excess > 0:
                corrections.append([i, j, -min(14, excess * 5 / 6)])
    return _db_curve(times, corrections, rate) if corrections else 0.


def bed_envelope(samples, sample_rate, fps, segment, *, bed=None, unit=None):
    """Linear sample gains for the music stem only. All other stems bypass this."""
    if not finite(sample_rate) or sample_rate <= 0 or not finite(fps) or fps <= 0:
        raise ValueError('帧率或采样率无效')
    n = sum(x[2] for x in segment['shots'])
    if abs(samples - round(n * sample_rate / fps)) > 1:
        raise ValueError('混音采样点数与段长不符')
    spans = dips(segment, n)
    if not spans or ('music' in segment and not _music(segment)):
        return np.ones(samples)
    # Round hold boundaries once at the actual sampling rate. A dip reaching
    # the last frame never releases inside this unit.
    ticks = [[round(a * sample_rate / fps), round(b * sample_rate / fps), db]
             for a, b, db in spans]
    times = np.arange(samples)
    level = _db_curve(times, ticks, sample_rate)
    if bed is not None and unit is not None:
        if len(bed) != samples or unit['frames'] != n:
            raise ValueError('情绪标记或配乐与当前段长不一致')
        level += _quiet_control(bed, unit, spans, fps, sample_rate, times)
    return 10 ** (level / 20)


def _plan_spans(marks, existing):
    """Reserve protected passages first. Retain unaffected manual automation."""
    protected = []
    for mark in marks:
        if mark['type'] != 'steady':
            a, b = mark['range']
            protected.append([a, b, mark['db'], _PRIORITY[mark['type']]])
    if not protected:
        return existing
    ranges = []
    for a, b, db, priority in sorted(protected):
        if ranges and a < ranges[-1][1]:
            last = ranges[-1]
            last[1:] = max(b, last[1]), min(db, last[2]), max(priority, last[3])
        else:
            ranges.append([a, b, db, priority])
    # A deeper authored dip within a marked phrase can carry through its end.
    # Split an earlier/later hold at the boundary to retain a change of level.
    pieces = []
    for left, right, db in existing:
        for span in ranges:
            a, b = span[:2]
            if left >= b or right <= a:
                continue
            if left < a:
                pieces.append([left, a, db, 0])
            span[2] = min(db, span[2])
            left = b
        if left < right:
            pieces.append([left, right, db, 0])
    merged = []
    for a, b, db, priority in sorted(pieces + ranges):
        if merged and a == merged[-1][1] and db == merged[-1][2]:
            merged[-1][1] = b
            merged[-1][3] = max(priority, merged[-1][3])
        else:
            merged.append([a, b, db, priority])
    ranked = sorted(merged, key=lambda x: (-x[3], (x[1] - x[0]) * x[2]))
    return sorted(x[:3] for x in ranked[:2])


def _effects(cfg, u, seg, marks):
    """Only remove conflicts. Preserve the chosen timbre and original cue frame."""
    fps = cfg['fps']
    quiet = [m['range'] for m in marks if m['type'] == 'quiet']
    cues = [m['range'] for m in marks if m['type'] == 'cue']
    contacts, reading, cursor = [], [], 0
    for shot in seg.get('shots', []):
        key, start, count, speed = shot[:4]
        if cfg.get('assets', {}).get(key, {}).get('reading'):
            reading.append((cursor, cursor + count))
        if u.get('recorded_events'):
            for src, sec, *_ in u.get('events', []):
                at = (sec - start) * fps / speed
                if key == src and 0 <= at < count:
                    contacts.append(cursor + at)
        cursor += count
    # A single explicit notification or reading merits one foreground signal.
    groups = list(cues)
    groups += [(min(a, l), max(b, r)) for l, r in reading for a, b in cues
               if max(a, l) < min(b, r)]
    def foreground(k):
        return k in ('chime', 'tap')

    def rank(pair):
        t, key = pair
        spoken = [a for a, b in cues if a <= t < b and foreground(key)]
        return (not spoken, t)

    kept, removed = [], []
    for t, k in sorted(seg.get('fx', []), key=rank):
        if type(t) is not int or not 0 <= t < u['frames'] or not isinstance(k, str):
            raise ValueError('音效帧或类型无效')
        reason = None
        if any(t < b and t + fps * _DURATION.get(k, .1) > a for a, b in quiet):
            reason = '避免音效或尾音进入留白'
        elif any(abs(t - p) < .3 * fps for p in contacts):
            reason = '给实拍同期声留出空间'
        elif any(foreground(k) and foreground(other) and
                 any(a <= t < b and a <= f < b for a, b in groups) for f, other in kept):
            reason = '同一次提示只保留一个声音'
        elif any(abs(t - f) < fps * (2.5 if k == other == 'chime' else
                 .48 if foreground(k) and foreground(other) else .28) for f, other in kept):
            reason = '避免连续提示互相遮盖'
        if reason:
            removed.append(dict(frame=t, detail=f'{k} · {reason}'))
        else:
            kept.append([t, k])
    return sorted(kept), removed


def _ticks(n, fps, spans):
    ticks = set(range(0, n, max(1, round(fps / 12), ceil(n / 480))))
    ticks.add(n-1)
    for a, b, _ in spans:
        ticks.update([a, b-1, min(n-1, b)])
    return sorted(ticks)


def inspect(cfg, u, seg):
    """Read the selected plan without correcting it or opening any media."""
    n, fps = u['frames'], cfg['fps']
    marks = _marks(cfg, u)
    spans = dips(seg, n) if _music(seg) else []
    flags, points = [], []
    if marks:
        _, flags = _effects(cfg, u, seg, marks)
    if _music(seg):
        ticks = _ticks(n, fps, spans)
        values = _db_curve(np.asarray(ticks), spans, fps)
        points = [[t, round(float(db), 2)] for t, db in zip(ticks, values)]
        for m in marks:
            if m['type'] == 'steady':
                continue
            a, b = m['range']
            covered = sum(max(0, min(r, b) - max(l, a)) for l, r, db in spans if db <= m['db'])
            m.update(covered=covered, frames=b-a)
            if covered < b-a:
                detail = f"{m['text'] or '配乐'} · {m['db']:g} dB 仅覆盖 {covered}/{b-a} 帧"
                flags.append(dict(frame=a, detail=detail))
    summary = '、'.join(f'{a}–{b} 帧 {db:g} dB' for a, b, db in spans)
    return dict(summary=summary or ('配乐维持原电平' if _music(seg) else '本段未选配乐'),
                flags=sorted(flags, key=lambda x: x['frame']), points=points,
                marks=marks, dips=deepcopy(spans), edits=[])


def refine(cfg, u, seg):
    """Return a new segment. Never alter media selection, VO, picture or duration."""
    result, edits = deepcopy(seg), []
    marks = _marks(cfg, u)
    if marks and not u.get('locked'):
        if _music(seg):
            old = dips(seg, u['frames'])
            new = _plan_spans(marks, old)
            if old != new:
                result['dips'] = new
                changes = [f'{a}–{b} 帧 {g:g} dB' for a, b, g in new]
                edits.append(dict(kind='声音', frame=min(x[0] for x in new + old),
                                  text='配乐收低至 ' + '、'.join(changes)))
        kept, removed = _effects(cfg, u, seg, marks)
        if removed:
            result['fx'] = kept
            edits.extend(dict(kind='声音', frame=x['frame'], text='撤下 ' + x['detail']) for x in removed)
    report = inspect(cfg, u, result)
    report['edits'] = sorted(edits, key=lambda x: x['frame'])
    return result, report


def _power(source, duration):
    """Return a cumulative sum of channel-mean power. Arrays are unit-length."""
    if source is None:
        return None
    if isinstance(source, np.ndarray):
        x = source
    else:
        import soundfile as sf
        try:
            x, rate = sf.read(str(Path(source)), always_2d=True)
        except (OSError, RuntimeError, ValueError):
            raise ValueError('无法读取情绪曲线的本地音频') from None
        if abs(len(x) - round(rate * duration)) > 1:
            raise ValueError('音频分轨与锁定口播时长不一致')
    if x.ndim not in (1, 2) or not x.size or not np.isfinite(x).all():
        raise ValueError('音频分轨空白或采样值无效')
    values = np.square(x, dtype=np.float64)
    if values.ndim == 2:
        values = values.mean(axis=1)
    return np.concatenate(([0.], values.cumsum()))


def _db(power):
    return round(10 * log10(max(float(power), 1e-12)), 2)


def _reference(n, fps, spans):
    """Prefer a stable dry region preceding the first dip. Exclude both fades."""
    first, last = ceil(.16 * fps), n - ceil(.34 * fps)
    candidates = []
    for a, b, db in spans:
        stop = min(last, a - ceil(fps * min(.38, .12 - .018 * db)))
        if stop > first:
            candidates.append((first, stop))
        first = b + ceil(fps * min(.56, .22 - .023 * db))
    if last > first:
        candidates.append((first, last))
    return next(((a, b) for a, b in candidates if b-a >= .25 * fps), None)


def measure(cfg, u, seg, bed_path, voice_path=None, mix_path=None):
    """Music RMS relative to an unattenuated reference, including source dynamics.

    Supply individual segment paths or decoded segment arrays. No gain is inferred
    by subtracting the voice from the mix. Missing baselines yield no curve.
    """
    marks = _marks(cfg, u)
    n, fps = u['frames'], cfg['fps']
    spans = dips(seg, n) if _music(seg) else []
    bed, voice, mix = (_power(p, n / fps) for p in (bed_path, voice_path, mix_path))
    report = dict(summary='', flags=[], points=[], windows=[], reference_range=None,
                  reference_dbfs=None, voice_margin_db=None,
                  note='配乐分轨均方根相对未收低区间的变化，包含原曲起伏和首尾淡化。')
    for name, x in [('bed', bed), ('voice', voice), ('mix', mix)]:
        report[name + '_dbfs'] = _db(x[-1] / (len(x)-1)) if x is not None else None
    if bed is None or report['bed_dbfs'] < -100:
        report['summary'] = '未提供配乐分轨' if bed is None else '配乐分轨静音'
        if bed is not None and _music(seg):
            report['flags'].append(dict(frame=0, detail='已选配乐，分轨接近静音'))
        return report
    if voice is not None and report['voice_dbfs'] >= -100:
        report['voice_margin_db'] = round(report['voice_dbfs'] - report['bed_dbfs'], 2)
    ref = _reference(n, fps, spans)
    if not ref:
        report['summary'] = '没有足够长的未收低区间，无法比较配乐电平'
        return report

    def power(first, stop):
        a = max(0, round(first * (len(bed)-1) / n))
        b = min(len(bed)-1, round(stop * (len(bed)-1) / n))
        return (bed[b] - bed[a]) / max(1, b-a)

    base = power(*ref)
    if base < 1e-10:
        report['summary'] = '配乐参照区间接近静音，无法比较电平'
        return report
    report.update(reference_range=list(ref), reference_dbfs=_db(base))
    radius = max(1., .12 * fps)
    report['points'] = [[t, _db(power(t-radius, t+radius) / base)]
                        for t in _ticks(n, fps, spans)]
    for a, b, db in spans:
        overall = _db(power(a, b) / base)
        # Also check the last part of the hold before the segment fade, so
        # a missing tail cannot pass merely because the stem fades to silence.
        end = n - ceil(.34*fps) if b == n and b-a > .6*fps else b
        tail = _db(power(max(a, end-.4*fps), end) / base)
        report['windows'].append(dict(range=[a, b], target_db=db, change_db=overall,
                                      tail_db=tail, tail_end=end))
        if any(m['type'] == 'quiet' and max(a, m['range'][0]) < min(b, m['range'][1])
               for m in marks) and max(overall, tail) > db * .4:
            report['flags'].append(dict(frame=a, detail='转折处实测配乐降幅较小，请核听句尾和原曲变化'))
    details = [f"{x['range'][0]}–{x['range'][1]} 帧 {x['change_db']:+g} dB"
               for x in report['windows']]
    report['summary'] = ('配乐实测 ' + '、'.join(details) if details else
                         f"配乐均方根 {report['bed_dbfs']:g} dBFS")
    return report
