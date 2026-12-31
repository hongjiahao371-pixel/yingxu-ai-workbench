"""Find a local, unambiguous audio anchor between two registered videos."""
import math
from pathlib import Path

import numpy as np
from scipy.signal import correlate

from . import core, media, picture_check

RATE = 8000
RADIUS = 25
HALF = 1.5
MIN_RMS = .001  # -60 dBFS. Do not align on nearly silent encoder noise.
FIELDS = {'source', 'id', 'at', 'other_source', 'other_id', 'guess'}


def _miss(reason):
    return dict(matched=False, at=None, confidence=0., reason=reason)


def _audio(path, start, length):
    # first_pts accounts for an audio track starting after the picture.
    raw = media.run([
        'ffmpeg', '-v', 'error', '-nostdin', '-ss', f'{start:.6f}', '-i', path,
        '-t', f'{length:.6f}', '-map', '0:a:0', '-vn', '-ac', '1',
        '-af', f'aresample={RATE}:first_pts=0,highpass=f=220', '-f', 'f32le', '-',
    ], timeout=15)
    return np.frombuffer(raw, '<f4').astype(np.float64)


def _match(clip, ref, anchor):
    """Sample-accurate NCC with an independent ambiguity and local support check."""
    n = len(clip)
    width = int(.31 * RATE)
    left, right = max(0, anchor-width), min(n, anchor+width)
    if (min(n, len(ref)) < RATE or not 0 <= anchor < n or
            not np.isfinite(clip).all() or not np.isfinite(ref).all()):
        return _miss('当前位置可用的声音不足，请换到有连续口播的位置。')
    if np.mean(clip[left:right]**2) < MIN_RMS**2 or np.mean(ref**2) < MIN_RMS**2:
        return _miss('当前片段声音太小，请换到清晰的口播处。')

    # Allow slight end truncation, but never extrapolate the selected instant.
    pad = RATE // 4
    ref = np.pad(ref, pad)
    if len(ref) < n:
        return _miss('参考片可用片段过短，请手动对齐。')
    energy = np.r_[0., np.cumsum(ref*ref)]
    power = np.maximum(0., energy[n:] - energy[:-n])
    norm = np.sqrt(power * np.sum(clip*clip))
    corr = correlate(ref, clip, mode='valid', method='fft')
    scores = np.divide(corr, norm, out=np.zeros_like(corr), where=power > n*MIN_RMS**2)
    best = int(np.argmax(scores))
    score = float(np.clip(scores[best], 0., 1.))
    pos = best + anchor - pad
    if score < .60 or not 0 <= pos < len(ref)-2*pad:
        return _miss('附近没有足够相似的声音，请调整参考片位置后重试。')
    # Nearby samples within one audio peak are not separate matches.
    gap = round(.018 * RATE)
    scores[max(0, best-gap):best+gap+1] = 0
    if scores.max() > score-.12:
        return _miss('找到多个相似的声音位置，请换一句口播或手动对齐。')

    # A louder sentence before a deletion can dominate the global peak.
    # Verify both sides of the cursor locally, and require dispersed evidence.
    candidate = ref[best:best+n]
    # Different bed music is normal between edits. Ignore a quiet gap only
    # when *both* sides are quiet relative to their own local mix.
    quiet_a = max(MIN_RMS**2, .055 * np.mean(clip*clip))
    quiet_b = max(MIN_RMS**2, .055 * np.mean(candidate*candidate))
    def support(i, j):
        a, b = clip[i:j], candidate[i:j]
        aa, bb = np.sum(a*a), np.sum(b*b)
        floor = len(a)*MIN_RMS**2
        if len(a) < RATE//10 or (aa < len(a)*quiet_a and bb < len(b)*quiet_b):
            return None
        if min(aa, bb) < floor:
            return False
        return bool(np.sum(a*b) > .44 * math.sqrt(aa*bb))

    adjacent = [support(left, anchor), support(anchor, right)]
    block = RATE//3
    votes = [support(i, i+block) for i in range(0, n, block)]
    if False in adjacent or True not in adjacent or votes.count(True) < 3:
        return _miss('选中位置两侧的声音不够一致，可能经过删剪，请手动核对。')
    return dict(matched=True, at=pos/RATE, confidence=round(score, 4),
                reason='已按附近声音对齐，请核对两边的画面。')


def locate(pid, body):
    """Read only the selected files. Input and output times are file-relative."""
    if not isinstance(body, dict) or set(body) != FIELDS:
        raise ValueError('请选择两个视频和对齐时间')
    at, guess = body['at'], body['guess']
    if any(type(v) not in (int, float) or not 0 <= v <= 1e8 for v in (at, guess)):
        raise ValueError('对齐时间应为有效的非负秒数')
    p = core.get_project(pid)
    paths = [Path(picture_check.target(p, body[k+'source'], body[k+'id'])['path'])
             for k in ('', 'other_')]
    if paths[0].samefile(paths[1]):
        raise ValueError('请选择另一个视频作对照')
    stamps = [core.fingerprint(path) for path in paths]
    try:
        items = [media.probe(path) for path in paths]
    except (ValueError, OSError):
        return _miss('无法读取视频信息，请手动对齐。')
    if any(not item['has_audio'] for item in items):
        return _miss('至少有一个视频没有音轨，请手动对齐。')
    lengths = [item['duration'] for item in items]
    if any(not math.isfinite(d) or d <= 0 for d in lengths):
        return _miss('无法确认片长，请手动对齐。')
    if at >= lengths[0]:
        raise ValueError('所选时间超出当前视频范围')
    start = max(0., at-HALF)
    base = max(0., guess-RADIUS-HALF)
    end = min(lengths[1], guess+RADIUS+HALF)
    if end-base < 1:
        return _miss('预计位置超出参考片范围，请手动调整参考片时间。')
    try:
        clip = _audio(paths[0], start, min(lengths[0], at+HALF)-start)
        ref = _audio(paths[1], base, end-base)
    except (ValueError, OSError):
        return _miss('无法读取声音，请手动对齐。')
    if stamps != [core.fingerprint(path) for path in paths]:
        raise ValueError('对齐期间视频已变化，请刷新后重试')
    result = _match(clip, ref, round((at-start)*RATE))
    if result['matched']:
        t = round(base + result['at'], 6)
        if not 0 <= t < lengths[1] or abs(t-guess) > RADIUS:
            return _miss('位置超出本次搜索范围，请将参考片移动到相近段落。')
        result['at'] = t
    return result
