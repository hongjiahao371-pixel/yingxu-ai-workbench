"""Read-only evidence for comparing different renders of the same section.

All frame numbers are local and zero based. Decode to EOF, retaining one shot.
Stem correlation comes from the matching joint_review report. Neither a visual
change nor an audio peak alone identifies a physical action or a spoken word.
"""
import hashlib
from pathlib import Path
import subprocess as sp

import av
import cv2
import numpy as np

from .joint_review import SR, _markers, _rms, _db
from .revision_review import digest, finite, need


def _sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def _validate(cfg, plan, audit, sha):
    need(audit['verified'] is True and audit['video'] == audit['joint']['sha256'] == sha,
         '成片哈希与画面或声画报告不符')
    need(audit['result'] == digest(plan) and audit['schema'] == digest(cfg),
         '剪辑方案或素材清单哈希与报告不符')
    fps = cfg['fps']
    need(finite(fps) and 1 <= fps <= 240 and cfg['units'], '分段或帧率无效')
    total = 0
    for unit, seg, row in zip(cfg['units'], plan['segments'], audit['sections'], strict=True):
        j, media = row['joint'], row['media']
        n = unit['frames']
        need(unit['id'] == seg['id'] == j['id'] and type(n) is int and n > 0
             and n == row['frames'] == media['frames'] == j['frames']
             and total == row['start_frame'] == media['offset'] == j['offset'],
             '分段编号、起点或帧数与报告不符')
        starts, cursor = [], 0
        for key, t, size, speed, _, _ in seg['shots']:
            need(key in cfg['assets'] and finite(t) and finite(speed) and speed > 0
                 and type(size) is int and size > 0, '镜头字段无效')
            starts.append(cursor)
            cursor += size
        need(cursor == n and row['shots'] == len(starts) and starts == media['cuts'],
             '镜头帧数或剪点与报告不符')
        markers, _ = _markers(unit, seg, fps)
        need(markers == [(e['frame'], e['kind'], e['recorded']) for e in j['events']],
             '声音标记与剪辑方案不符')
        total += n
    check = audit['picture_check']
    need(check['ok'] is True and check['complete'] is True
         and check['samples'] == check['decoded_frames'] == check['expected_frames']
         == audit['joint']['frames'] == total and abs(check['fps'] - fps) < .003,
         '画面复核不完整或总帧数、帧率不符')
    return total


def _audio(path, total, fps):
    # Match the sampling clock, channel count and zero point used in joint_review.
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-protocol_whitelist', 'file',
           '-i', str(path), '-map', '0:a:0', '-af', f'aresample={SR}:async=1:first_pts=0',
           '-ac', '2', '-f', 'f32le', 'pipe:1']
    raw = sp.run(cmd, capture_output=True, check=True, timeout=max(90, total/fps*6)).stdout
    sound = np.frombuffer(raw, '<f4').reshape(-1, 2)
    need(np.isfinite(sound).all() and abs(len(sound)/SR - total/fps) <= .085,
         '成片音轨损坏或时长与计划不符')
    return sound


def _frames(container, fps):
    stream = container.streams.video[0]
    stream.thread_count = 4
    stream.codec_context.options = {'err_detect': 'explode'}
    need(stream.average_rate and abs(float(stream.average_rate) - fps) < .003,
         '成片帧率与计划不符')
    for i, f in enumerate(container.decode(stream)):
        need(not f.is_corrupt and f.pts is not None, '视频存在损坏帧或缺失时间戳')
        # Matroska timestamps are often only precise to the nearest millisecond.
        need(abs(float(f.time) - i/fps) <= max(.0011, .12/fps),
             '成片时间戳不连续或与计划不符')
        yield f.reformat(width=192, height=108, format='gray', interpolation='AREA').to_ndarray()


def _runs(mask):
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False])).tolist()
    return zip(edges[::2], edges[1::2])


def _reading(core, fps):
    """Track distributed features so a cursor or a blinking label is insufficient."""
    step = max(1, round(.12*fps))
    active = []
    for i in range(step, len(core), step):
        a, b = core[i-step], core[i]
        points = cv2.goodFeaturesToTrack(a, 80, .015, 5)
        if points is None or len(points) < 10:
            continue
        q, ok, err = cv2.calcOpticalFlowPyrLK(a, b, points, None, winSize=(15, 15), maxLevel=2)
        valid = (ok[:, 0] != 0) & (err[:, 0] < 20)
        if valid.sum() < 10:
            continue
        p = points[valid, 0]
        q = q[valid, 0]
        _, keep = cv2.estimateAffinePartial2D(p, q, ransacReprojThreshold=1.1)
        if keep is None or keep.sum() < .56*len(points):
            continue
        selected = keep.ravel().astype(bool)
        span = np.ptp(p[selected], axis=0)
        travel = np.linalg.norm(q[selected]-p[selected], axis=1)
        if span[0] > 55 and span[1] > 20 and np.median(travel) > .8:
            active.append(i-step)
    return active, step


def _picture(frames, shot, asset, start, fps, stats, flag):
    key, _, n, speed, _, transition = shot
    # Discard caption and matte bands. The first difference of every shot is
    # deliberately zero, so cuts and units never contribute to the baseline.
    core = frames[:, 7:84, 8:184]
    black = (core.mean((1, 2)) < 8) & ((core > 16).mean((1, 2)) < .018)
    intro = min(n, {'fade': 6, 'snap': 3}.get(transition, 0))
    for a, b in _runs(black):
        if transition == 'fade' and a == 0 and b <= intro and b < n:
            continue
        length = b-a
        stats['black_frames'] += length
        flag(start+a, f'连续 {length} 帧近黑，请核对是否留黑。',
             10 if length >= .2*fps else 6 if length > 1 else 2,
             length >= .45*fps or length == n)

    reading = asset.get('reading')
    screen = reading or asset.get('screen')
    if reading:
        moving, step = _reading(core[intro:], fps)
        duration = len(moving)*step
        stats['reading_motion_frames'] += duration
        if len(moving) >= 2 and duration >= .28*fps:
            flag(start+intro+moving[0], f'阅读区域多处文字或边缘同步位移约 {duration/fps:.2f} 秒，检查可读性。',
                 6 if duration >= max(.55*fps, .45*n) else 2)
    if n < 3:
        return
    changes = np.abs(np.diff(core.astype(np.int16), axis=0))
    delta = np.r_[0., changes.mean((1, 2))]
    area = np.r_[0., (changes > 18).mean((1, 2))]
    usable = ~black
    usable[:intro] = False
    occupied = ~usable
    for i in range(max(1, intro+1), n-1):
        if occupied[i-1:i+2].any() or delta[i] < 20 or area[i] < .31:
            continue
        if delta[i+1] > 20 and cv2.mean(cv2.absdiff(core[i-1], core[i+1]))[0] < .24*min(delta[i:i+2]):
            flag(start+i, '镜头内单帧闪变，前后画面接近。', 2 if screen else 8)
        elif (not screen and i >= 2 and i+2 < n and delta[i] > 28
              and delta[i] > 4*max(delta[i-2], delta[i-1], delta[i+1], delta[i+2])):
            flag(start+i, '镜头内大面积画面突然切换，请检查漏标剪点或跳接。', 6)
        else:
            continue
        stats['jumps'] += 1
        occupied[i] = True
    if screen or asset.get('still'):
        return
    # A locked camera may record movement. Only flag a repeated stretch between
    # two moving passages. Do not score still life, quiet tails or low detail.
    valid = ~occupied[1:] & ~occupied[:-1]
    repeated = np.r_[False, valid & (delta[1:] < .19) & ((changes > 3).mean((1, 2)) < .009)]
    moving = np.r_[False, valid & (delta[1:] > .62) & ((changes > 5).mean((1, 2)) > .02)]
    cadence = []
    for a, b in _runs(repeated):
        if min(moving[max(0, a-6):a].sum(), moving[b:b+6].sum()) < 2:
            continue
        length = b-a
        if length >= max(3, round(.13*fps)):
            stats['stall_frames'] += length
            flag(start+a, f'运动中停顿约 {length/fps:.2f} 秒，前后动作仍在继续。',
                 8 if length >= .27*fps else 3)
        else:
            cadence.extend(range(a, b))
    if speed < .99:
        stats['slow_frames'] += n
        stats['slow_repeats'] += len(cadence)
        if len(cadence) >= max(4, n*.24):
            flag(start+cadence[0], f'{key} 以 {speed:g} 倍慢放，运动间出现 {len(cadence)} 帧短重复。',
                 6 if len(cadence) >= .42*n else 2)


def _sound(unit, joint, samples, fps, stats, flag):
    rms = _db(_rms(samples))
    need(len(samples) > 0 and abs(rms - joint['rms_dbfs']) <= .2,
         '分段音频电平与声画报告不一致')
    lag, corr = joint['voice_lag_ms'], joint['voice_corr']
    stats.update(rms_dbfs=rms, voice_lag_ms=lag, matched_onsets=0, max_offset_ms=None)
    if rms < -60 and unit.get('cues'):
        flag(0, '有口播标记的整段音频接近静音，请检查音轨。', 12, True)
    elif lag is not None:
        need(finite(lag) and finite(corr) and .6 <= corr <= 1, '口播对齐证据无效')
        if abs(lag) > max(45, 1000/fps):
            flag(0, f'成片相对口播分轨偏移 {lag:+g} 毫秒。', 10 if abs(lag) >= 100 else 6,
                 abs(lag) >= 150)
    for e in joint['events']:
        f, shift = e['frame'], e['offset_ms']
        need(type(f) is int and 0 <= f < unit['frames'], '声音标记越界')
        if shift is None:
            continue
        need(finite(shift) and finite(e['mix_corr']) and .52 <= e['mix_corr'] <= 1
             and abs((e['mix_onset_frame']-f)*1000/fps - shift) <= .06+5.1/fps,
             '成片起音证据无效')
        stats['matched_onsets'] += 1
        stats['max_offset_ms'] = max(stats['max_offset_ms'] or 0., abs(shift))
        if abs(shift) > max(60, 1500/fps):
            flag(f, f'混音起音相对标记偏移 {shift:+g} 毫秒，请复听。', 6 if abs(shift) >= 110 else 3)
    for issue in joint['flags']:
        f = issue['frame']
        need(type(f) is int and 0 <= f < unit['frames'], '声画复核位置越界')
        if issue['kind'] == '口播遮蔽风险':
            flag(f, '人声与背景分轨连续 0.4 秒余量低于 5 dB，检查口播是否清楚。', 3)
        elif issue['kind'] == '相似起音':
            flag(f, '分轨与成片均检出额外的相似起音，请核听是否重复。', 2)


def _section(video, audio, cfg, unit, seg, joint):
    stats = dict(frames=unit['frames'], stall_frames=0, jumps=0, black_frames=0,
                 reading_motion_frames=0, slow_frames=0, slow_repeats=0)
    result = dict(penalty=0., flags=[], metrics=stats, blocked=False)

    def flag(f, text, cost, block=False):
        result['flags'].append(dict(frame=int(f), text=text))
        result['penalty'] += cost
        result['blocked'] |= bool(block)

    fps = cfg['fps']
    start = 0
    for shot in seg['shots']:
        frames = np.stack([next(video) for _ in range(shot[2])])
        _picture(frames, shot, cfg['assets'][shot[0]], start, fps, stats, flag)
        start += len(frames)
    begin = joint['offset']
    _sound(unit, joint, audio[round(begin*SR/fps):round((begin+start)*SR/fps)], fps, stats, flag)
    result['flags'].sort(key=lambda f: f['frame'])
    return result


def inspect(path, cfg, plan, audit):
    """Compare a local CFR master with the exact used plan and completed audit."""
    try:
        file = Path(path).resolve(strict=True)
        need(file.is_file(), '未找到本地成片')
        sha = _sha(file)
        total = _validate(cfg, plan, audit, sha)
        audio = _audio(file, total, cfg['fps'])
        with av.open(str(file), options={'protocol_whitelist': 'file'}) as container:
            stream = container.streams.video[0]
            size = [stream.width, stream.height]
            video = _frames(container, cfg['fps'])
            sections = [_section(video, audio, cfg, unit, seg, row['joint'])
                        for unit, seg, row in zip(cfg['units'], plan['segments'], audit['sections'], strict=True)]
            need(next(video, None) is None, '成片存在多余帧')
        need(_sha(file) == sha, '检查期间成片发生变化')
        return dict(sha256=sha, sections=sections, size=size)
    except StopIteration:
        raise ValueError('成片实际帧数不足') from None
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as error:
        raise ValueError('复核输入不完整或字段无效') from error
    except (av.error.FFmpegError, cv2.error, OSError, sp.SubprocessError) as error:
        raise ValueError('无法完整解码成片，请检查视频与音轨') from error
