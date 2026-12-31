"""Temporal checks on a local, constant-frame-rate video. No source or plan scores."""
from itertools import groupby
from math import isfinite
from pathlib import Path

import cv2
import numpy as np


def _spans(total, fps, cuts, dense):
    """Keep contiguous neighbours. Never compare frames across a sampling gap."""
    if dense or total <= 420:
        return [(0, total)]
    size = min(60, max(18, round(fps * 1.2)))
    count = 420 // size
    anchors = np.linspace(0, total - size, (count + 1) // 2, dtype=int).tolist()
    if cuts:
        for i in np.linspace(0, len(cuts) - 1, min(len(cuts), count // 2), dtype=int):
            anchors.append(min(total - size, max(0, cuts[i] - size // 2)))
    else:
        anchors = np.linspace(0, total - size, count, dtype=int).tolist()
    spans = []
    for a in sorted(anchors):
        if spans and a <= spans[-1][1]:
            spans[-1] = (spans[-1][0], a + size)
        else:
            spans.append((a, a + size))
    return spans


def _features(frame, prev, prev2):
    # Ignore the usual letterbox and lower caption bands for motion and detail.
    thumb = cv2.resize(frame, (224, 126), interpolation=cv2.INTER_AREA)
    core = thumb[14:100, 12:-12]
    gray = cv2.cvtColor(core, cv2.COLOR_BGR2GRAY)
    dark = cv2.mean(thumb)[0:3]
    black = max(dark) < 9 and np.count_nonzero(gray > 16) < gray.size * .02
    sharp = float(cv2.meanStdDev(cv2.Laplacian(gray, cv2.CV_32F))[1].item())
    contrast = float(cv2.meanStdDev(gray)[1].item())

    def delta(other):
        return sum(cv2.mean(cv2.absdiff(core, other))[:3]) / 3 if other is not None else 0.

    return core, (black, sharp, contrast, delta(prev), delta(prev2))


def _runs(mask):
    for value, rows in groupby(range(len(mask)), key=mask.__getitem__):
        if value:
            first = last = next(rows)
            for last in rows:
                pass
            yield first, last + 1


def _inspect(rows, start, fps, flags):
    """One continuous block within a single shot. Values are suggestions only."""
    n = len(rows)
    if not n:
        return
    black, sharp, contrast, diff, skip = np.asarray(rows).T
    occupied = np.zeros(n, bool)

    def mark(a, b, kind, detail):
        flags.append(dict(at=round((start + a) / fps, 5), frame=start + a,
                          frames=b-a, kind=kind, detail=detail))
        occupied[max(0, a-1):b+1] = True

    for a, b in _runs(black > 0):
        mark(a, b, '近黑画面', f'连续 {b-a} 帧接近全黑，请检查是否为预期淡出或留黑。')
    # A flash is an isolated excursion followed by a return to nearly the same view.
    for i in range(1, n - 1):
        change = min(diff[i], diff[i+1])
        if not occupied[i] and change > 26 and skip[i+1] < min(11, change * .22):
            mark(i, i+1, '单帧闪变', '前后帧接近，中间一帧显著不同，请逐帧检查。')
    for a, b in _runs(diff < .26):
        if a < 2 or b >= n or b-a < max(3, round(fps*.35)) or occupied[a-1:b].any():
            continue
        if min(diff[a-1], diff[b]) > 1.7 and max(diff[a-1], diff[b]) < 28:
            mark(a-1, b, '疑似卡帧', f'运动中约 {(b-a+1)/fps:.2f} 秒近乎不变，请核对定格意图。')
    # Only report temporary detail loss against textured neighbours in the same shot.
    if n >= 8:
        reference = float(np.percentile(sharp, 75))
        if reference >= 11:
            for a, b in _runs(sharp < reference * .34):
                if a < 2 or b > n-2 or b-a < max(3, round(fps*.15)) or occupied[a:b].any():
                    continue
                surround = np.r_[a-2:a, b:b+2]
                if (min(sharp[surround]) >= reference*.6 and
                        contrast[a:b].mean() >= max(12, contrast[surround].mean()*.62) and
                        diff[a:b+1].max() < 32):
                    mark(a, b, '细节骤降', f'约 {(b-a)/fps:.2f} 秒纹理显著减少后恢复，请复核对焦或运动模糊。')
    # Exclude the immediate boundary of every supplied cut and gradual camera changes.
    for i in range(3, n - 2):
        if (not occupied[i] and diff[i] > 42 and
                diff[i] > 4 * max(diff[i-2], diff[i-1], diff[i+1], diff[i+2])):
            mark(i, i+1, '画面突变', '镜头内出现突变，请核对是否有未标记切点或画面跳接。')


def inspect_render(path, cuts, dense=False):
    """Check local CFR output. Cuts are seconds at the first frame of each new shot.

    By default inspect up to 420 frames in neighbouring runs. Dense mode decodes
    to EOF. A partial read always stays distinguishable from a clean full pass.
    """
    notes, flags = [], []
    result = dict(samples=0, decoded_frames=0, expected_frames=0, flags=flags, notes=notes,
                  mode='dense' if dense else 'sample', complete=False, ok=False)
    cap = None
    try:
        file = Path(path).resolve(strict=True)
        if not file.is_file() or file.suffix.lower() not in {
                '.mp4', '.mov', '.mkv', '.m4v', '.avi', '.webm', '.mxf', '.ts'}:
            notes.append('请选择本机导出的视频文件。')
            return result
        cap = cv2.VideoCapture(str(file), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 2])
        if not cap.isOpened():
            notes.append('无法打开导出视频，请确认文件完整且编码可解码。')
            return result
        fps = float(cap.get(cv2.CAP_PROP_FPS))
        total = round(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if not isfinite(fps) or fps <= 0 or total <= 0:
            notes.append('无法读取帧率或帧数，未进行时间定位。')
            return result
        result.update(expected_frames=total, fps=fps)
        clean = sorted({round(float(t)*fps) for t in cuts if isfinite(float(t)) and 0 < float(t)*fps < total})
        boundaries = set(clean)
        spans = _spans(total, fps, clean, dense)
        errors = False
        for begin, stop in spans:
            if begin and (not cap.set(cv2.CAP_PROP_POS_FRAMES, begin) or
                          abs(cap.get(cv2.CAP_PROP_POS_FRAMES)-begin) > .5):
                errors = True
                notes.append(f'第 {begin} 帧无法可靠定位，已跳过此段。')
                continue
            prev = prev2 = None
            rows = []
            pos = section = begin
            while dense or pos < stop:
                ok, frame = cap.read()
                if not ok:
                    break
                result['decoded_frames'] += 1
                if pos in boundaries:
                    _inspect(rows, section, fps, flags)
                    rows, section = [], pos
                    prev = prev2 = None
                small, features = _features(frame, prev, prev2)
                rows.append(features)
                prev2, prev = prev, small
                pos += 1
                result['samples'] += 1
            _inspect(rows, section, fps, flags)
            if pos != stop:
                errors = True
                notes.append(f'从第 {begin} 帧起预期 {stop-begin} 帧，实际解码 {pos-begin} 帧。')
        result['ok'] = not errors and result['samples'] > 0
        result['complete'] = result['ok'] and result['samples'] == total
        flags.sort(key=lambda f: f['frame'])
        if not result['complete']:
            notes.append('仅检查实际解码的连续片段，未覆盖处可能存在遗漏。')
        notes.append('按恒帧率定位，时间为镜头内异常线索，请结合原片复核。')
    except (OSError, ValueError, TypeError, OverflowError, cv2.error):
        notes.append('未完成抽检，请检查本机视频、解码器与切点秒数。')
    finally:
        if cap is not None:
            cap.release()
    return result
