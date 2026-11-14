from __future__ import annotations
"""Full-video per-decoded-frame technical analysis (local, no API, no GPU).
Downscaled framewise numerical analysis only -- this is NOT a full semantic
review. Static shots may still be valuable content.
"""
import csv, json, math, os, re, subprocess
from pathlib import Path
import cv2
import numpy as np

from .core import DATA, fingerprint, write_json, Cancelled, Task

ALGORITHM_VERSION = 'analysis-v2'
W, H = 256, 144
FLAGS = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0

def _showinfo_path(log: str):
    """Parse pts_time values from ffmpeg showinfo stderr log."""
    return [float(m) for m in re.findall(r'pts_time:([-+0-9.eE]+)', log)]

def scan_video(path, folder, task: Task | None = None,
               progress_start: float = 0, progress_end: float = 90) -> dict:
    p = Path(path)
    if task: task.check()
    folder = Path(folder); folder.mkdir(parents=True, exist_ok=True)
    fp = fingerprint(p)
    base = fp
    metrics_path = folder / f"{base}_metrics.csv"
    summary_path = folder / f"{base}_summary.json"
    log_path = folder / f"{base}_ffmpeg.log"
    if summary_path.is_file() and metrics_path.is_file():
        cached = json.loads(summary_path.read_text(encoding='utf8'))
        if cached.get('fingerprint') == fp and cached.get('algorithm_version') == ALGORITHM_VERSION:
            cached['cached'] = True
            return cached
    # ffprobe metadata (do not clip duration arbitrarily)
    probe = subprocess.run(['ffprobe', '-v', 'error', '-show_format', '-of', 'json', str(p)],
                           capture_output=True, creationflags=FLAGS, timeout=60)
    if probe.returncode:
        raise ValueError('ffprobe 失败：' + probe.stderr.decode('utf8', 'replace')[-300:])
    fmt = json.loads(probe.stdout).get('format', {})
    try:
        duration = float(fmt.get('duration') or 0)
    except (TypeError, ValueError):
        duration = 0.0
    probe2 = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                             '-show_entries', 'stream=avg_frame_rate,r_frame_rate',
                             '-of', 'json', str(p)], capture_output=True, creationflags=FLAGS, timeout=60)
    fps = 0.0
    if probe2.returncode == 0:
        st = (json.loads(probe2.stdout).get('streams') or [{}])[0]
        for key in ('avg_frame_rate', 'r_frame_rate'):
            n, _, d = (st.get(key) or '0/1').partition('/')
            try:
                fps = float(n) / max(float(d or 1), 1e-6)
                if fps > 0:
                    break
            except ValueError:
                pass
    if fps <= 0:
        raise ValueError('无法确定视频帧率，无法进行逐帧分析')

    cmd = ['ffmpeg', '-nostdin', '-nostats', '-xerror', '-i', str(p), '-map', '0:v:0', '-an', '-sn', '-dn', '-vf',
           f'scale={W}:{H},format=gray,showinfo', '-fps_mode', 'passthrough',
           '-f', 'rawvideo', '-pix_fmt', 'gray', '-']
    with open(log_path, 'wb') as logf:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=logf, creationflags=FLAGS)
        if task:
            task.process = proc
        rows = []
        prev = None; prev_hist = None
        frame_size = W * H
        try:
            while True:
                if task:
                    task.check()
                buf = proc.stdout.read(frame_size)
                if not buf: break
                if len(buf) != frame_size: raise ValueError('解码返回了不完整帧')
                gray = np.frombuffer(buf, np.uint8).reshape(H, W)
                hist=cv2.calcHist([gray],[0],None,[32],[0,256]);hist/=hist.sum()
                histdiff=0.0 if prev_hist is None else float(cv2.compareHist(prev_hist,hist,cv2.HISTCMP_BHATTACHARYYA))
                diff = float(np.mean(np.abs(gray.astype(np.int16) - prev.astype(np.int16)))) / 255.0 if prev is not None else 0.0
                lap = float(cv2.Laplacian(gray, cv2.CV_64F).var())
                if prev is None:
                    dx = dy = local = 0.0
                else:
                    flow = cv2.calcOpticalFlowFarneback(prev, gray, None, .5, 3, 15, 3, 5, 1.2, 0)
                    inner = flow[12:-12, 12:-12]
                    dx = float(np.median(inner[..., 0]))
                    dy = float(np.median(inner[..., 1]))
                    local = float(np.median(np.hypot(inner[..., 0] - dx, inner[..., 1] - dy)))
                rows.append({'index': len(rows), 'dx': dx, 'dy': dy,
                             'global': float(np.hypot(dx, dy)), 'local': local,
                             'diff': diff, 'sharpness': lap, 'histdiff': histdiff})
                prev = gray; prev_hist = hist
                if task and len(rows) % 64 == 0:
                    frac = min(1.0, len(rows) / max(1.0, (duration * fps)))
                    task.update(progress_start + (progress_end - progress_start) * frac,
                                f'逐帧分析 {len(rows)} 帧')
            returncode=proc.wait(timeout=30)
            if task: task.check()
            if returncode: raise ValueError('视频解码未完整结束，请检查原文件')
        except BaseException:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill();proc.wait()
            raise
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill();proc.wait()
            if proc.stdout:
                proc.stdout.close()
            if task and task.process is proc:
                task.process = None
    if not rows:
        raise ValueError('未能解码出任何帧，无法分析该视频')
    logf_text = log_path.read_text(encoding='utf8', errors='replace') if log_path.is_file() else ''
    times = _showinfo_path(logf_text)
    if len(times) != len(rows):
        raise ValueError(f'showinfo 时间戳数量 ({len(times)}) 与解码帧数 ({len(rows)}) 不一致，'
                         '无法保证 VFR 时间轴准确，已明确失败而不假装全覆盖')
    if not times or not all(math.isfinite(t) for t in times) or any(b<=a for a,b in zip(times,times[1:])):
        raise ValueError('视频时间戳不连续，无法生成可靠的分析区间')
    origin=times[0];times=[t-origin for t in times]
    for i,(r, t) in enumerate(zip(rows, times)):
        r['t'] = t;r['dt']=times[i]-times[i-1] if i else 1/fps
    decoded_frames = len(rows)
    coverage = 'all_decoded_frames' if decoded_frames >= 2 else 'insufficient'
    duration_eff = times[-1] + (float(np.median(np.diff(times[-30:]))) if len(times)>1 else 1/fps)

    result = summarize_metrics(rows, duration_eff, fps)
    result.update({'path': str(p), 'fingerprint': fp, 'algorithm_version': ALGORITHM_VERSION,
                   'decoded_frames': decoded_frames, 'duration': duration_eff, 'fps': fps,
                   'coverage': coverage, 'metrics_path': str(metrics_path)})
    # compact per-frame CSV
    tmp_csv = metrics_path.with_suffix('.csv.tmp')
    with open(tmp_csv, 'w', newline='', encoding='utf8') as f:
        wtr = csv.DictWriter(f, fieldnames=['index', 't', 'dx', 'dy', 'global', 'local', 'diff', 'sharpness','histdiff','dt'])
        wtr.writeheader()
        for r in rows:
            wtr.writerow({k: round(float(r[k]), 5) for k in wtr.fieldnames})
    os.replace(tmp_csv, metrics_path)
    tmp_json = summary_path.with_suffix('.json.tmp')
    tmp_json.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False), encoding='utf8')
    os.replace(tmp_json, summary_path)
    result['cached'] = False
    return result

def _motion_px_per_sec(r, fps):
    """Normalize optical-flow pixel displacement to pixels/second."""
    return r['global'] / max(1e-6,r.get('dt',1/fps))

def _detect_cuts(rows, fps):
    """Candidate cuts: high global-motion delta AND histogram change, min 0.35s apart."""
    cuts = []
    last = -1e9
    for i in range(1, len(rows)):
        recent=rows[max(0,i-5):i]
        baseline=float(np.median([r['diff'] for r in recent]))
        change=rows[i]['diff']
        candidate=(change>.12 and rows[i].get('histdiff',0)>.12) or change>.28
        if candidate and change>baseline*2+.035 and rows[i]['t'] - last >= 0.35:
            cuts.append(rows[i]['t']); last = rows[i]['t']
    return cuts

def _shots(duration, cuts):
    bounds=[0.0]+[c for c in cuts if 0<c<duration]+[duration]
    return [{'start':round(a,4),'end':round(b,4)} for a,b in zip(bounds,bounds[1:])]

def _segments(rows, fps, cuts, duration):
    """Heuristic static/moving/unstable segmentation; flickers smoothed, cuts never bridged."""
    cut_set = cuts
    states = []
    for r in rows:
        px = _motion_px_per_sec(r, fps)
        residual=r['local']/max(1e-6,r.get('dt',1/fps))
        if px < 2.4 and residual < 4.0:
            states.append('static')
        elif px > 120.0 or residual > 100.0:
            states.append('unstable')
        else:
            states.append('moving')
    # smooth short flickers (<0.2s) not adjacent to a cut
    min_len = max(1, int(0.2 * fps))
    i = 0
    while i < len(states):
        j = i
        while j < len(states) and states[j] == states[i]:
            j += 1
        run = j - i
        t0, t1 = rows[i]['t'], rows[min(j, len(rows) - 1)]['t']
        near_cut = any(cut_set and c >= t0 - 0.2 and c <= t1 + 0.2 for c in cut_set)
        if run < min_len and not near_cut and i>0 and j<len(states) and states[i-1]==states[j]:
            for k in range(i, j):
                states[k] = states[i - 1]
            i = j
            continue
        i = j
    segs = []
    start = 0
    for i in range(1, len(states) + 1):
        if i == len(states) or states[i] != states[start] or rows[i]['t'] in cut_set:
            segs.append({'start': round(rows[start]['t'], 4), 'end': round(rows[i]['t'] if i<len(states) else duration, 4),
                         'kind': states[start], 'confidence': 'heuristic'})
            start = i
    return segs

def summarize_metrics(rows, duration, fps):
    """Deterministic aggregate from per-frame rows -> dict (pure function, testable)."""
    if not rows:
        return {}
    globals_ = [_motion_px_per_sec(r, fps) for r in rows]
    locals_ = [r['local'] for r in rows]
    diffs = [r['diff'] for r in rows]
    sharp = [r['sharpness'] for r in rows]
    cuts = _detect_cuts(rows, fps)
    shots = _shots(duration, cuts)
    segs = _segments(rows, fps, cuts, duration)
    # motion_start: initial static >=0.4s followed by >=0.5s sustained movement
    motion_start = 0.0
    if len(segs)>1 and segs[0]['kind'] == 'static' and segs[0]['end'] - segs[0]['start'] >= 0.4:
        rest = segs[1]
        if rest['kind']=='moving' and rest['end']-rest['start']>=.5 and not any(abs(c-rest['start'])<.1 for c in cuts):
            motion_start = rest['start']
    suggested = []
    for s in segs:
        if s['kind'] == 'moving' and s['end'] - s['start'] >= .5:
            suggested.append({'start': s['start'], 'end': s['end'],
                              'reason': '持续运动区间；与口播匹配时可优先选用'})
    med_shots = float(np.median([s['end'] - s['start'] for s in shots])) if shots else duration
    notes = ('逐帧分析基于 256x144 缩放灰度图的数值统计（光流/差分/清晰度），'
             '不是完整的语义审片；静态镜头也可能是有价值的内容，需人工判断。')
    return {'motion_median_px_s': round(float(np.median(globals_)), 3),
            'motion_p90_px_s': round(float(np.percentile(globals_, 90)), 3),
            'residual_local_median': round(float(np.median(locals_)), 4),
            'mean_diff_median': round(float(np.median(diffs)), 5),
            'sharpness_median': round(float(np.median(sharp)), 1),
            'shot_boundaries': [round(c, 3) for c in cuts],
            'shots': shots, 'shot_median_seconds': round(med_shots, 3),
            'motion_segments': segs, 'suggested_ranges': suggested,
            'motion_start': round(motion_start, 3), 'notes': notes}
