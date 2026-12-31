"""Local visual recurrence estimates for a compact shot list.

Each asset has its own presentation-time index. Only the indexer reads media.
The signatures describe coarse layout, gradients, central detail and colour.
They do not identify subjects, read screen text or establish semantic identity.
"""
from __future__ import annotations

import math
from bisect import bisect_left
from functools import lru_cache
from operator import itemgetter
from pathlib import Path


def signature(bgr):
    """Pack coarse spatial tests into a fixed-length hexadecimal descriptor."""
    import cv2
    import numpy as np

    small = cv2.resize(bgr, (96, 64), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype('f')
    if gray.std() < 6:
        return ''  # A fade to black or a blank slate has too little evidence.
    bits = []

    def signed(diff, threshold):
        bits.extend([(diff > threshold).ravel(), (diff < -threshold).ravel()])

    def edges(area, width, height):
        grid = cv2.resize(area, (width + 1, height + 1), interpolation=cv2.INTER_AREA)
        signed(grid[:-1, 1:] - grid[:-1, :-1], 6)
        signed(grid[1:, :-1] - grid[:-1, :-1], 6)

    signed(cv2.resize(gray, (12, 8), interpolation=cv2.INTER_AREA) - gray.mean(), 10)
    edges(gray, 12, 8)
    edges(gray[16:48, 24:72], 8, 6)
    colours = cv2.resize(small, (2, 2), interpolation=cv2.INTER_AREA)
    bits.append((colours[..., None] > np.arange(16, 256, 32)).ravel())
    return np.packbits(np.concatenate(bits)).tobytes().hex()


def index_file(path, start=0., end=None, *, still=False, hz=5., limit=600):
    """Index [start, end) in local source seconds. Never persist decoded pixels."""
    import cv2
    import numpy as np

    path = Path(path)
    if not path.is_file():
        raise ValueError('需要可读的本地素材')
    if still:
        img = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError('静帧解码失败')
        return dict(still=True, samples=[[0., signature(img)]])
    if (not math.isfinite(start) or start < 0 or not 0 < hz <= 30
            or not isinstance(limit, int) or not 1 <= limit <= 10000):
        raise ValueError('抽样范围无效')

    import av
    with av.open(str(path), options={'protocol_whitelist': 'file'}) as container:
        stream = container.streams.video[0]
        stream.thread_type = 'AUTO'
        stream.codec_context.thread_count = 4
        duration = (float(stream.duration * stream.time_base) if stream.duration
                    else (container.duration or 0) / 1e6)
        if end is None:
            end = duration
        if duration:
            end = min(end, duration)
        if not math.isfinite(end) or end <= start:
            raise ValueError('没有可分析的时间范围')
        step = max(1 / hz, (end - start) / limit)
        first = stream.start_time or 0
        at = start
        rows = []
        if start:
            container.seek(first + int(start / stream.time_base), stream=stream)
        for frame in container.decode(stream):
            if frame.pts is None:
                continue
            t = float((frame.pts - first) * stream.time_base)
            if t >= end:
                break
            if t + 1e-6 < at:
                continue
            img = frame.reformat(width=192, height=128, format='bgr24').to_ndarray()
            turns = int(getattr(frame, 'rotation', 0) or 0) // 90
            if turns:
                img = np.rot90(img, turns)
            rows.append([round(t, 6), signature(img)])
            at += step
            if len(rows) == limit or at >= end - 1e-6:
                break
    if not rows:
        raise ValueError('没有可读画面')
    return dict(start=start, end=end, step=step, samples=rows)


_TIME = itemgetter(0)
_BITS = 864
_COLOURS = (1 << 96) - 1
_CENTRE = (1 << 192) - 1
_CUTOFF = 125  # Limit weighted Hamming distance to about 14% of the descriptor.


@lru_cache(maxsize=8192)
def _decode(code):
    if isinstance(code, str) and len(code) == _BITS // 4:
        try:
            return int(code, 16)
        except ValueError:
            pass
    return None


def _bins(track, shot, fps):
    """Map source samples to disjoint timeline bins, respecting playback rate."""
    rows = track.get('samples')
    if not rows:
        return (), ()
    _, start, count, rate = shot[:4]
    if track.get('still'):
        return (_decode(rows[0][1]),), (count,)
    step = track['step']
    end = start + count * rate / fps
    # Only consider evidence actually inside this trim.
    lo = bisect_left(rows, start - 1e-6, key=_TIME)
    hi = bisect_left(rows, end - 1e-6, key=_TIME)
    if lo == hi:
        return (), ()
    size = min(count, 48, max(1, round((end - start) / max(step, .2 * rate))))
    codes, lengths = [], []
    left = 0
    for i in range(1, size + 1):
        right = round(count * i / size)
        t = start + (left + right) * .5 * rate / fps
        j = bisect_left(rows, t, lo, hi, key=_TIME)
        if j == hi or (j > lo and t - rows[j - 1][0] <= rows[j][0] - t + 1e-6):
            j -= 1
        codes.append(_decode(rows[j][1]) if abs(rows[j][0] - t) <= step else None)
        lengths.append(right - left)
        left = right
    return tuple(codes), tuple(lengths)


@lru_cache(maxsize=16384)
def _closest(current, previous):
    """Cache by the actual descriptors. New trims and changed pixels invalidate naturally."""
    best = []
    for i, code in enumerate(current):
        distance = _CUTOFF
        if code is not None:
            for other in previous:
                if other is None:
                    continue
                delta = code ^ other
                raw = delta.bit_count()
                if raw < distance:
                    # Suppress matches explained only by a shared backdrop.
                    detail = ((delta >> 96) & _CENTRE).bit_count()
                    d = raw + detail // 2 + (delta & _COLOURS).bit_count()
                    if d < distance:
                        distance = d
                        if not d:
                            break
        if distance < _CUTOFF:
            best.append((i, distance))
    return tuple(best)


def _required(unit, key, start, count):
    """Only discount the requested portion of evidence with no alternate source."""
    keep = 0
    for group in ('needs', 'beats'):
        for g in unit.get(group, ()):
            if g.get('assets') == [key]:
                a, b = g['range']
                overlap = max(0, min(start + count, b) - max(start, a))
                keep = max(keep, min(g.get('min', 0), overlap))
    return keep


def _context(unit, asset, shot, start, fps):
    key, t, n, speed = shot[:4]
    # Different recorded actions in a fixed setup can convey new information.
    events = tuple(at for k, at, goal, _ in unit.get('events', ())
                   if k == key and start <= goal < start + n and t <= at < t + n * speed / fps)
    middle = t + .5 * n * speed / fps
    moment = next((text for lo, hi, text in asset.get('moments', ()) if lo <= middle < hi), '')
    return events, moment


def measure(schema, segments):
    """Estimate recurring composition in a full cut or prefix, without editing it.

    Frames are approximate later timeline frames, counted once against their
    closest previous shot. Explicit reprises are exempt. A single continuous
    source run split across adjacent shots is not a reprise.
    """
    tracks = schema.get('novelty') or {}
    fps = schema['fps']
    seen = []
    results = []
    for j, segment in enumerate(segments):
        unit = schema['units'][j]
        pairs = []
        cost = 0.
        start = 0
        for h, shot in enumerate(segment['shots']):
            key, t, n, speed = shot[:4]
            asset = schema['assets'][key]
            codes, lengths = _bins(tracks.get(key, {}), shot, fps)
            offset = start
            start += n
            if not codes:
                continue
            context = _context(unit, asset, shot, offset, fps)
            prior = (j, h, key, t + n * speed / fps, codes, context)
            if key in unit.get('reuse_ok', ()) or asset.get('repeatable'):
                seen.append(prior)
                continue
            winners = [None] * len(codes)
            for p, q, source, end, previous, old in seen:
                if source == key and not asset.get('still'):
                    adjacent = (j == p and h == q + 1) or (
                        j == p + 1 and not h and q + 1 == len(segments[p]['shots']))
                    if adjacent and abs(t - end) < .5 / fps:
                        continue
                if context[0] and old[0] and source == key and context[0] != old[0]:
                    continue
                for i, d in _closest(codes, previous):
                    if asset.get('screen') and d > 24:
                        continue
                    if winners[i] is None or d < winners[i][0]:
                        winners[i] = d, p, q, old
            seen.append(prior)
            evidence = 1 - .8 * _required(unit, key, offset, n) / n
            # A fleeting match at a cut is weak evidence. Keep sustained runs.
            matches = {}
            i = 0
            while i < len(codes):
                if winners[i] is None:
                    i += 1
                    continue
                a = i
                while i < len(codes) and winners[i] is not None:
                    i += 1
                if sum(lengths[a:i]) < min(n, round(.30 * fps)):
                    continue
                for ix in range(a, i):
                    d, p, q, old = winners[ix]
                    size = lengths[ix]
                    frames, total = matches.get((p, q), (0, 0))
                    matches[p, q] = frames + size, total + size * d
                    weight = .4 if context[1] and old[1] and context[1] != old[1] else 1.
                    cost += size * (1 - .75 * d / _CUTOFF) * weight * evidence
            for (p, q), (frames, total) in matches.items():
                pairs.append(dict(shot=h, prior_section=p, prior_shot=q, frames=frames,
                                  similarity=round(1 - total / (frames * _BITS), 4)))
        pairs.sort(key=lambda p: -p['frames'])
        results.append(dict(penalty=round(min(12., 12 * cost / max(1, start)), 3),
                            frames=sum(p['frames'] for p in pairs), pairs=pairs))
    return results
