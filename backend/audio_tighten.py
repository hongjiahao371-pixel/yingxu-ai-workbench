"""Automatic speech-gap tightening (jump-cut / breath trimming) with caption remapping.

Takes a voiceover file plus kept source ranges (after retake removal) and tightens
excessive internal silences down to a natural breath gap while preserving word edges.
"""
from __future__ import annotations

import math
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

from . import media


def tighten_ranges(
    audio_path: str,
    ranges: list[list[float]] | None = None,
    *,
    threshold_db: float = -38.0,
    min_silence: float = 0.22,
    keep_gap: float = 0.09,
    padding: float = 0.045,
) -> dict:
    """Split each kept audio range around long pauses and tighten pauses to keep_gap."""
    src = Path(audio_path)
    if not src.is_file():
        raise ValueError(f'音频文件不存在：{audio_path}')
    if not -80.0 <= threshold_db <= -5.0:
        raise ValueError('threshold_db 需在 -80 到 -5 之间')
    if not 0.08 <= min_silence <= 5.0:
        raise ValueError('min_silence 需在 0.08 到 5.0 秒之间')
    if not 0.0 <= keep_gap <= 1.0:
        raise ValueError('keep_gap 需在 0 到 1.0 秒之间')
    if not 0.0 <= padding <= 0.25:
        raise ValueError('padding 需在 0 到 0.25 秒之间')

    total_dur = float(media.probe(src).get('duration') or 0.0)
    if total_dur <= 0:
        raise ValueError('无法读取音频有效时长')

    base_ranges = ranges if ranges else [[0.0, total_dur]]
    sr = 16000
    win_sec = 0.02  # 20ms precision for natural word-edge preservation
    win = int(sr * win_sec)

    tightened: list[list[float]] = []
    segments_map: list[dict] = []
    before_total = 0.0
    after_cursor = 0.0

    with tempfile.TemporaryDirectory(prefix='yingxu_tight_') as tmp:
        for idx, pair in enumerate(base_ranges):
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                raise ValueError('audio_ranges 每项必须是 [start, end]')
            r_start, r_end = float(pair[0]), min(total_dur, float(pair[1]))
            if not (math.isfinite(r_start) and math.isfinite(r_end) and 0.0 <= r_start < r_end):
                raise ValueError(f'无效音频区间：{pair}')
            span = r_end - r_start
            before_total += span

            wav_path = Path(tmp) / f'seg_{idx}.wav'
            media.run([
                'ffmpeg', '-v', 'error', '-y',
                '-ss', f'{r_start:.4f}', '-i', str(src), '-t', f'{span:.4f}',
                '-ar', str(sr), '-ac', '1', '-c:a', 'pcm_f32le', str(wav_path),
            ], timeout=120)
            samples, _ = sf.read(wav_path, dtype='float32')
            if len(samples) < win:
                tightened.append([round(r_start, 4), round(r_end, 4)])
                segments_map.append({'src_start': r_start, 'src_end': r_end, 'dst_start': after_cursor, 'dst_end': after_cursor + span})
                after_cursor += span
                continue

            n_win = len(samples) // win
            rms = np.sqrt(np.mean(samples[:n_win * win].reshape(n_win, win) ** 2, axis=1))
            db = 20.0 * np.log10(np.maximum(rms, 1e-6))
            is_silent = db < threshold_db

            silences: list[tuple[float, float]] = []
            i = 0
            while i < n_win:
                if is_silent[i]:
                    j = i
                    while j < n_win and is_silent[j]:
                        j += 1
                    dur = (j - i) * win_sec
                    if dur >= min_silence:
                        silences.append((r_start + i * win_sec, min(r_end, r_start + j * win_sec)))
                    i = j
                else:
                    i += 1

            # Build tightened cuts: keep active speech + keep_gap/2 on each edge of trimmed silences
            half_keep = max(padding, keep_gap / 2.0)
            cuts: list[list[float]] = []
            cur = r_start
            for s0, s1 in silences:
                if s0 <= r_start + 0.02:
                    # Leading silence: trim down to tiny padding
                    cur = max(cur, s1 - padding)
                    continue
                if s1 >= r_end - 0.02:
                    # Trailing silence: keep small tail
                    end_cut = min(r_end, s0 + half_keep)
                    if end_cut > cur + 0.04:
                        cuts.append([cur, end_cut])
                    cur = r_end
                    break
                # Internal pause: trim middle, keep half_keep on both sides
                cut_end = min(s1, s0 + half_keep)
                next_start = max(cut_end, s1 - half_keep)
                if next_start - cut_end >= 0.04:
                    if cut_end > cur + 0.04:
                        cuts.append([cur, cut_end])
                    cur = next_start
            if cur < r_end - 0.03:
                cuts.append([cur, r_end])

            if not cuts:
                cuts = [[r_start, r_end]]

            # Merge any overlapping cuts inside this range
            merged: list[list[float]] = []
            for a, b in cuts:
                a, b = round(max(r_start, a), 4), round(min(r_end, b), 4)
                if b <= a + 0.02:
                    continue
                if merged and a <= merged[-1][1] + 0.015:
                    merged[-1][1] = max(merged[-1][1], b)
                else:
                    merged.append([a, b])

            for a, b in merged:
                d = b - a
                tightened.append([a, b])
                segments_map.append({
                    'src_start': a,
                    'src_end': b,
                    'dst_start': round(after_cursor, 4),
                    'dst_end': round(after_cursor + d, 4),
                })
                after_cursor += d

    after_total = round(after_cursor, 4)
    return {
        'before_duration': round(before_total, 4),
        'after_duration': after_total,
        'saved_seconds': round(max(0.0, before_total - after_total), 4),
        'ranges': tightened,
        'mapping': segments_map,
    }


def map_source_time(source_t: float, mapping: list[dict]) -> float:
    """Map a timestamp in original audio to the tightened timeline."""
    if not mapping:
        return source_t
    for seg in mapping:
        if seg['src_start'] <= source_t <= seg['src_end']:
            return round(seg['dst_start'] + (source_t - seg['src_start']), 3)
        if source_t < seg['src_start']:
            return round(seg['dst_start'], 3)
    return round(mapping[-1]['dst_end'], 3)


def remap_captions_from_source(source_captions: list[dict], mapping: list[dict]) -> list[dict]:
    """Project source-audio-timestamped captions onto tightened timeline."""
    out = []
    for c in source_captions:
        a = map_source_time(float(c['start']), mapping)
        b = map_source_time(float(c['end']), mapping)
        if b > a + 0.05:
            out.append({'start': a, 'end': b, 'text': c['text']})
    return out
