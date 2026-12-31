"""Read-only picture / sound audit for a CFR master and its optional per-unit stems.

All exposed cue frames are zero based within a unit. Frame changes do not identify
objects or physical contact. No effect is inferred from speech-only peaks.
"""
import math
from pathlib import Path
import re
import subprocess as sp

import numpy as np
from scipy import signal
import soundfile as sf

SR = 16000
STEP = SR // 200  # 5 ms for transient detection


def _rms(x):
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))) if len(x) else 0.


def _db(x):
    return round(20 * math.log10(max(1e-7, float(x))), 2)


def _decode(path, count, fps):
    file = Path(path)
    if not file.is_file():
        raise ValueError('无法读取本地成片')
    args = ['ffmpeg', '-nostdin', '-hide_banner', '-xerror', '-protocol_whitelist', 'file',
            '-threads', '4', '-i', str(file.resolve())]
    def run(options):
        try:
            return sp.run(args + options, capture_output=True, check=True,
                          timeout=max(90, count / fps * 6))
        except (OSError, sp.SubprocessError):
            raise ValueError('声画解码失败，需含音频和视频的本地成片') from None

    # Measure the original audio before making an analysis copy. Keep audio PTS.
    sound = run(['-map', '0:a:0', '-af',
                 'ebur128=peak=true:framelog=verbose,aresample=16000:async=1:first_pts=0',
                 '-ac', '2', '-f', 'f32le', 'pipe:1'])
    text = sound.stderr.decode('utf8', errors='ignore')
    def level(pattern):
        hits = re.findall(pattern, text)
        return float(hits[-1]) if hits else None
    stereo = np.frombuffer(sound.stdout, '<f4').reshape(-1, 2)
    if not np.isfinite(stereo).all() or abs(len(stereo) / SR - count / fps) > .085:
        raise ValueError('解码音频异常或时长与计划不符')
    video = run(['-v', 'error', '-map', '0:v:0', '-vf', 'scale=128:72:flags=area,format=gray',
                 '-fps_mode', 'passthrough', '-f', 'rawvideo', 'pipe:1'])
    frames = np.frombuffer(video.stdout, 'u1').reshape(-1, 72, 128)
    if len(frames) != count:
        raise ValueError('成片帧数与计划不符')
    core = frames[:, 7:54, 5:-5].astype(np.int16)
    motion = np.r_[0., np.abs(np.diff(core, axis=0)).mean(axis=(1, 2))]
    stats = dict(integrated_lufs=level(r'\bI:\s+(-?\d+(?:\.\d+)?) LUFS'),
                 true_peak_dbtp=level(r'Peak:\s+(-?\d+(?:\.\d+)?) dBFS'))
    return stereo, motion, stats


def _stem(paths, index, length):
    if paths is None or paths[index] is None:
        return None
    try:
        x, rate = sf.read(str(paths[index]), dtype='float32', always_2d=True)
    except (OSError, ValueError, RuntimeError):
        raise ValueError('无法读取本地音频分轨') from None
    x = x.mean(axis=1)
    if rate != SR:
        g = math.gcd(SR, rate)
        x = signal.resample_poly(x, SR // g, rate // g)
    if abs(len(x) - length) > SR * .05 or not np.isfinite(x).all():
        raise ValueError('分轨与段长不符或音频异常')
    return np.pad(x[:length], (0, max(0, length - len(x))))


def _match(y, x, at, radius):
    """Normalised correlation of x against y around predicted start at."""
    if len(x) < STEP or _rms(x) < 1e-5:
        return None, None
    a, b = max(0, at - radius), min(len(y), at + radius + len(x))
    if b - a < len(x):
        return None, None
    sample = y[a:b].astype('float64')
    xx = x.astype('float64')
    power = np.r_[0., np.cumsum(sample * sample)]
    den = np.sqrt(np.maximum(1e-18, power[len(x):] - power[:-len(x)]))
    cc = signal.correlate(sample, xx, mode='valid', method='fft') / (den * np.linalg.norm(xx))
    best = float(cc.max())
    # Prefer the expected alignment for periodic sounds with many equivalent peaks.
    near = np.where(cc >= best - .003)[0]
    start = int(near[np.argmin(np.abs(near + a - at))])
    return start + a, round(float(np.clip(cc[start], -1, 1)), 4)


def _voice(y, voice):
    if voice is None or _rms(voice) < 1e-5:
        return None, None
    radius = min(SR // 4, len(y) // 5)
    if radius < STEP:
        return None, None
    target = voice[radius:-radius]
    start, corr = _match(y, target, radius, radius)
    lag = round(1000 * (start - radius) / SR, 1) if corr is not None and corr >= .6 else None
    return lag, corr


def _onsets(x):
    if x is None or len(x) < STEP:
        return []
    # Ignore tiny resampling tails, close brief gaps within a single transient.
    a = np.max(np.abs(x[:len(x)//STEP*STEP].reshape(-1, STEP)), axis=1)
    active = np.flatnonzero(a > max(.0005, float(a.max()) * .008))
    if not len(active):
        return []
    groups = np.split(active, np.where(np.diff(active) > 5)[0] + 1)
    return [(int(g[0])*STEP, (int(g[-1])+1)*STEP) for g in groups]


def _markers(unit, seg, fps):
    points = [(f, name, False) for f, name in seg.get('fx', [])]
    missing = []
    if unit.get('recorded_events'):
        for key, sec, target, label in unit.get('events', []):
            cursor, matches = 0, []
            for shot in seg['shots']:
                src, start, n, speed = shot[:4]
                pos = (sec - start) * fps / speed
                if key == src and 0 <= pos < n:
                    matches.append(min(cursor+n-1, cursor+round(pos)))
                cursor += n
            if len(matches) == 1:
                points.append((matches[0], str(label), True))
            else:
                missing.append((target, str(label)))
    return sorted(points), missing


def _events(unit, seg, fps, motion, y, fx, voice, bed, flag):
    n = unit['frames']
    points, missing = _markers(unit, seg, fps)
    for target, name in missing:
        flag(target, '同期声参照缺失', f'{name} 的原片标记未能唯一定位，无法核对同期声。')
    residual = y.astype('float64')
    for track in (voice, bed):
        if track is not None and _rms(track) > 1e-5:
            v = track.astype('float64')
            residual -= v * np.clip(np.sum(residual * v) / np.sum(v * v), 0, 2)
    attacks = _onsets(fx)
    occupied = set()
    events = []
    last_bell = None
    for f, name, recorded in points:
        if not 0 <= f < n:
            raise ValueError('声画检查点越界')
        lo, hi = max(1, f-3), min(n, f+4)
        peak = lo + int(np.argmax(motion[lo:hi])) if lo < hi else None
        if peak is not None and motion[peak] < 1.5:
            peak = None
        point = dict(frame=f, kind=name, recorded=recorded, visual_change_frame=peak,
                     change_strength=None if peak is None else round(float(motion[peak]), 2),
                     fx_onset_frame=None, mix_onset_frame=None, mix_corr=None, offset_ms=None,
                     mix_from_change_ms=None)
        events.append(point)
        if name == 'chime':
            if last_bell is not None and f-last_bell < 2.5 * fps:
                flag(f, '提示音重复', f'第 {last_bell} 和 {f} 帧均安排了提示音，请核对是否有第二个消息或动作。')
            last_bell = f
        if fx is None:
            continue
        c = round(f*SR/fps)
        available = [(abs(a-c), i) for i, (a, b) in enumerate(attacks)
                     if i not in occupied and abs(a-c) <= .25*SR]
        if not available:
            flag(f, '起音待核', f'{name} 附近未分离出独立起音，可能与其他效果连在一起。')
            continue
        i = min(available)[1]
        occupied.add(i)
        a, b = attacks[i]
        point['fx_onset_frame'] = round(a*fps/SR, 2)
        window = fx[a:min(a+round(.17*SR), b)]
        pos, corr = _match(residual, window, a, SR//4)
        point['mix_corr'] = corr
        if corr is None or corr < .52:
            if voice is not None and bed is not None:
                flag(f, '混音待核', f'{name} 的分轨起音与成片混音相关性偏低，需复听。')
            continue
        point.update(mix_onset_frame=round(pos*fps/SR, 2), offset_ms=round((pos-c)*1000/SR, 1))
        if peak is not None:
            point['mix_from_change_ms'] = round(1000*(pos/SR - peak/fps), 1)
        if abs(point['offset_ms']) > max(60, 1500 / fps):
            flag(f, '声画偏移', f'{name} 成片起音相对标记偏移 {point["offset_ms"]:+g} 毫秒，需核听。')
    # Compare unassigned waveform bursts with an identified cue even if the plan
    # only named it once. Avoid reporting unrelated attacks from the same scene.
    for i, (a, b) in enumerate(attacks):
        if i in occupied:
            continue
        for e in events:
            t = e['fx_onset_frame']
            if t is None or e['recorded'] or not .15 < abs(a/SR-t/fps) < 2.5:
                continue
            x = fx[a:min(b, a+SR//8)]
            if len(x) < STEP*3:
                continue
            _, corr = _match(fx, x, round(t*SR/fps), STEP*2)
            _, mix = _match(residual, x, a, STEP*2)
            if corr and corr >= .94 and mix and mix >= .52:
                flag(round(a*fps/SR), '相似起音', f'分轨和成片存在计划外的相似 {e["kind"]} 波形，需复听。')
                break
    return events

def _balance(voice, bed, fx, fps, flag):
    if voice is None or (bed is None and fx is None):
        return None
    backing = (bed if bed is not None else 0) + (fx if fx is not None else 0)
    block = SR // 5
    speech = _rms(voice)
    if speech < 1e-5 or _rms(backing) < 1e-5:
        return None
    run, worst, seen = 0, None, False
    for a in range(0, len(voice)-block+1, block):
        v, bg = _rms(voice[a:a+block]), _rms(backing[a:a+block])
        if v < max(.004, speech * .3) or bg < 1e-5:
            run = 0
            continue
        diff = _db(v/bg)
        worst = min(worst, diff) if worst is not None else diff
        run = run + 1 if diff < 5 else 0
        if run >= 2 and not seen:
            flag(round((a-block)*fps/SR), '口播遮蔽风险', '连续 0.4 秒的分轨人声余量低于 5 dB，建议复听。')
            seen = True
    return dict(voice_margin_db=_db(speech/_rms(backing)), min_active_margin_db=worst,
                complete_stems=bed is not None and fx is not None)


def _quiet(unit, bed, fps):
    events = []
    if bed is None:
        return events
    for intent in unit.get('sound_intent', []):
        if intent.get('type') != 'quiet':
            continue
        f, end = intent['range']
        if not 0 < f < end <= unit['frames']:
            continue
        k = round(f*SR/fps)
        size = min(round(.8*SR), k, round(end*SR/fps)-k)
        if size < SR//8:
            continue
        before, after = _rms(bed[k-size:k]), _rms(bed[k:k+size])
        if before > 1e-5:
            events.append(dict(frame=f, window_ms=round(size*1000/SR),
                               bed_change_db=_db(after/before)))
    return events


def inspect(path, schema, plan, *, fx_paths=None, voice_paths=None, bed_paths=None):
    """Verify decoded audio against the rendered timeline. No project writes.

    Optional lists are ordered by section. None entries skip a missing stem.
    Do not infer that a cue is audible merely because its waveform was located.
    """
    units = schema['units']
    fps = schema['fps']
    segs = plan['segments']
    if not (units and type(fps) in (int,float) and 0 < fps <= 240 and len(units) == len(segs)):
        raise ValueError('声画复核需要匹配的分段与帧率')
    if any(lst is not None and len(lst) != len(units) for lst in (fx_paths, voice_paths, bed_paths)):
        raise ValueError('分轨数量与段数不符')
    for u, s in zip(units, segs):
        if (s.get('id') != u.get('id') or type(u['frames']) is not int or u['frames'] < 1
                or sum(x[2] for x in s['shots']) != u['frames']):
            raise ValueError('段号或计划帧数不一致')
    count = sum(u['frames'] for u in units)
    stereo, motion, stats = _decode(path, count, fps)
    result = dict(frames=count, sections=[], **stats, notes=[
        '综合响度和真峰值按原始成片测量。分段电平是 16 kHz 分析副本的均方根。',
        '画面变化取参照帧附近的最大亮度差，不能证明动作发生。',
        '混音起音按分轨与成片的波形匹配。正偏移表示声音晚于参照，证据弱时留空。',
        '转折前后配乐分轨的电平变化含原曲动态，不能单独证明混音处理。'])
    offset = 0
    for j, (unit, seg) in enumerate(zip(units, segs)):
        n = unit['frames']
        start, end = round(offset*SR/fps), round((offset+n)*SR/fps)
        samples = stereo[start:end]
        if len(samples) < max(1, end-start-SR*.05):
            raise ValueError('成片存在不完整的分段音频')
        flags = []

        def flag(f, kind, detail):
            flags.append(dict(frame=max(0, min(n-1, int(f))), kind=kind, detail=detail))

        y = samples.mean(axis=1)
        fx, voice, bed = [_stem(lst, j, len(y)) for lst in (fx_paths, voice_paths, bed_paths)]
        lag, corr = _voice(y, voice)
        if voice is not None and _rms(voice) > 1e-5:
            if lag is None:
                flag(0, '口播待核', '成片与口播分轨的波形相似度不足，无法确认同步。')
            elif abs(lag) > max(45, 1000/fps):
                flag(0, '口播偏移', f'成片相对口播分轨偏移 {lag:+g} 毫秒。')
        rms = _db(_rms(samples))
        if rms < -60:
            flag(0, '接近静音', '本段整体电平低于 −60 dBFS，请确认是否为留白。')
        if np.max(np.abs(samples)) >= 1:
            flag(round(np.argmax(np.abs(samples)) / 2 * fps/SR), '峰值风险', '分析副本样本峰值达到满刻度，需检查原文件真峰值。')
        levels = _balance(voice, bed, fx, fps, flag)
        events = _events(unit, seg, fps, motion[offset:offset+n], y, fx, voice, bed, flag)
        matched = sum(e['mix_onset_frame'] is not None for e in events)
        summary = f'均方根 {rms:g} dBFS'
        if lag is not None:
            summary += f'，口播偏移 {lag:+g} ms'
        if events:
            summary += f'，匹配起音 {matched}/{len(events)}' if fx is not None else '，未提供音效分轨'
        summary += f'，{len(flags)} 处提示'
        result['sections'].append(dict(id=unit.get('id', j+1), offset=offset, frames=n,
            summary=summary, flags=sorted(flags,key=lambda item:item['frame']),
            events=events, quiet_windows=_quiet(unit, bed, fps), voice_lag_ms=lag, voice_corr=corr, rms_dbfs=rms, balance=levels))
        offset += n
    return result
