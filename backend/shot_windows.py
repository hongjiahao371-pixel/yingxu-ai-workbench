"""Local, image-free candidate windows. Technical cues never assert what a shot depicts."""
from pathlib import Path
from math import ceil, isfinite
import subprocess
import cv2
import numpy as np

RATE = 4
WIDTH, HEIGHT = 192, 108

def _observe(frames):
    # Changes of translation can indicate shake. A steady pan alone does not.
    rows = []
    prev = shift = None
    hann = cv2.createHanningWindow((frames.shape[2], frames.shape[1]), cv2.CV_32F)
    for f in frames:
        lum = f.astype(np.float32)
        sharp = float(cv2.Laplacian(lum, cv2.CV_32F).var()) ** .5
        clipped = float(((f <= 6) | (f >= 249)).mean())
        change = jitter = 0.
        current = None
        if prev is not None:
            change = float(np.abs(lum - prev).mean())
            if change > .2:
                (dx, dy), confidence = cv2.phaseCorrelate(prev.copy(), lum.copy(), hann)
                if confidence > .22 and abs(dx) < WIDTH/5 and abs(dy) < HEIGHT/5:
                    current = np.array([dx, dy])
                    if shift is not None:
                        jitter = float(np.linalg.norm(current - shift))
        rows.append([sharp, clipped, change, jitter])
        prev, shift = lum, current
    return np.asarray(rows)

def candidates(frames, start, end, seconds=2.5, limit=3):
    """Rank exclusive-end windows in source seconds. Input starts at start at RATE Hz."""
    if not all(isfinite(v) for v in (start,end,seconds)) or not (0 <= start < end and seconds >= 1 and 1 <= limit <= 12):
        raise ValueError('检查源区间、候选时长和个数（1 至 12）')
    frames = frames[:ceil((end-start)*RATE)]
    if not len(frames):
        raise ValueError('源区间内没有可分析画面')
    end = min(end, start + len(frames)/RATE)
    n = min(len(frames), round(seconds * RATE))
    raw = _observe(frames)
    reference = max(3., float(np.percentile(raw[:, 0], 85)))
    options = []
    for i in range(len(frames)-n+1):
        part = raw[i:i+n]
        sharp = min(1., float(np.percentile(part[:,0], 25)) / reference)
        exposure = float(part[:,1].mean())
        change = float(part[1:,2].mean()) if n >= 2 else 0.
        shake = float(part[2:,3].mean()) if n >= 3 else 0.
        # A static shot may be ideal for reading. Only a small bonus for motion.
        quality = (62 + 31*sharp - 48*exposure - 18*min(1,shake/3)
                   - 20*min(1,max(0, change-16)/28) + min(5,change*1.7))
        detail = '细节偏弱' if sharp < .6 else '细节较好' if sharp > .8 else '细节中等'
        motion = ('位移反复' if shake >= 1.8 else '变化较快' if change > 16 else
                  '近静止' if change < 1.1 else '有变化')
        reason = '，'.join([detail, motion] + (['极暗或极亮占比较高'] if exposure > .22 else []))
        sample = cv2.resize(frames[i+n//2], (24, 14), interpolation=cv2.INTER_AREA).astype(np.float32)
        options.append((float(np.clip(quality,0,100)), i, sample, reason))
    selected = []
    while options and len(selected) < limit:
        def score(item):
            if not selected:
                return item[0]
            distance = min(float(np.abs(other[2]-item[2]).mean()) for other in selected)
            separation = min(abs(other[1]-item[1]) for other in selected)
            return item[0] - 12*max(0,1-distance/12) + 4*separation/len(frames)
        best = max(options,key=score)
        selected.append(best)
        # Prefer fewer alternatives over three almost identical copies.
        options = [x for x in options if abs(x[1]-best[1]) >= .8*n and
                   (np.abs(x[2]-best[2]).mean() >= 1.25 or abs(x[0]-best[0]) > 7)]
    return [dict(start=max(start,round(start+i/RATE,6)),end=min(end,round(start+(i+n)/RATE,6)),
                 quality=round(q),reason=why) for q,i,_,why in selected]

def scan(path, start, end, seconds=2.5, limit=3):
    """Read at most ten minutes of a local video, without writing any frames."""
    if not (isfinite(start) and isfinite(end) and 0 <= start < end <= start+600):
        raise ValueError('请指定 0 至 600 秒长的有效区间')
    p = Path(path).resolve(strict=True)
    if not p.is_file():
        raise ValueError('仅支持本地视频文件')
    filters = f'trim=duration={end-start:.9f},fps={RATE}:round=up,scale={WIDTH}:{HEIGHT}:flags=area,format=gray'
    args = ['ffmpeg','-nostdin','-v','error','-xerror','-threads','4','-protocol_whitelist','file',
            '-ss',str(start),'-t',str(end-start),'-i',str(p),'-map','0:v:0','-an','-sn','-dn',
            '-filter_threads','1','-vf',filters,'-frames:v',str(ceil((end-start)*RATE)),
            '-f','rawvideo','-pix_fmt','gray','pipe:1']
    data = subprocess.check_output(args, timeout=max(60, 6*(end-start)))
    frames = np.frombuffer(data, np.uint8).reshape(-1, HEIGHT, WIDTH)
    return candidates(frames, start, end, seconds, limit)
