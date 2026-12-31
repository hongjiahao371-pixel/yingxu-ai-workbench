"""Two-pass stabilization of a retimed shot. Never duplicate a missing frame."""
from __future__ import annotations
from contextlib import contextmanager
import math
import subprocess
import cv2
import numpy as np
from scipy.ndimage import gaussian_filter1d
from . import media

ENGINE = 'tracked-yuv-v1'


def movement(prev, cur):
    """Estimate motion around the frame center, ignoring a moving foreground."""
    h, w = prev.shape
    pts = cv2.goodFeaturesToTrack(prev, 260, .009, max(5, min(w, h) / 50), blockSize=7)
    if pts is None or len(pts) < 14:
        return None
    nxt, ok, err = cv2.calcOpticalFlowPyrLK(prev, cur, pts, None, winSize=(19, 19), maxLevel=3)
    valid = (ok.ravel() == 1) & (err.ravel() < 19)
    if valid.sum() < 12:
        return None
    mat, mask = cv2.estimateAffinePartial2D(pts[valid], nxt[valid],
        ransacReprojThreshold=1.3, maxIters=300)
    if mat is None or mask.sum() < max(10, .48 * len(pts)):
        return None
    span = np.ptp(pts[valid][mask.ravel() != 0, 0, :], axis=0)
    if span[0] < .3 * w or span[1] < .26 * h:
        return None
    center = np.array([(w-1)/2, (h-1)/2])
    dx, dy = mat[:, :2] @ center + mat[:, 2] - center
    angle = math.atan2(mat[1, 0], mat[0, 0])
    if (abs(math.hypot(*mat[0, :2])-1) > .035 or abs(angle) > .05
            or abs(dx) > .09*w or abs(dy) > .09*h):
        return None
    return dx / w, dy / h, angle


def corrections(steps, fps, w, h):
    """Do not smooth across cuts. Odd reflection preserves a constant pan."""
    delta = np.zeros((len(steps)+1, 3))
    sigma = min(24., max(2., .23*fps))
    start = 0
    for i, step in enumerate([*steps, None]):
        if step is not None:
            continue
        if i-start >= 2:
            path = np.vstack([np.zeros(3), np.cumsum(steps[start:i], axis=0)])
            k = math.ceil(4*sigma)
            padded = np.pad(path, ((k,k),(0,0)), mode='reflect', reflect_type='odd')
            delta[start:i+1] = gaussian_filter1d(padded, sigma, axis=0)[k:-k] - path
        start = i+1
    delta[:, :2] *= (w,h)
    # Keep a constant framing for the entire shot. Ease off instead of
    # exposing reflected edges or zooming in and out on a large movement.
    extent = np.array([w-2,h-2], float)
    demand = (2*np.abs(delta[:, :2]) + np.abs(delta[:, 2:])*extent[::-1])/extent
    peak = float(np.max(demand))
    if peak < 1e-5:
        return np.zeros_like(delta), 1.
    margin = min(.04, peak+.001)
    delta *= np.minimum(1., (margin-.0005)/np.maximum(1e-9,demand.max(axis=1,keepdims=True)))
    return delta, 1/(1-margin)


@contextmanager
def _process(args, folder, task, name, writing=False):
    task.check()
    with (folder / (name+'.log')).open('wb') as log:
        proc = subprocess.Popen(args, cwd=folder, creationflags=media.FLAGS, stderr=log,
            stdin=subprocess.PIPE if writing else subprocess.DEVNULL,
            stdout=subprocess.DEVNULL if writing else subprocess.PIPE)
        pipe = proc.stdin if writing else proc.stdout
        task.process = proc
        try:
            yield pipe
            pipe.close()
            result = proc.wait(timeout=600)
            task.check()
            if result:
                raise ValueError('增稳媒体处理失败，请检查 '+name+'.log')
        except (BrokenPipeError, subprocess.TimeoutExpired) as exc:
            task.check()
            raise ValueError('增稳编码中断，请检查 '+name+'.log') from exc
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            try:
                pipe.close()
            except OSError:
                pass
            if task.process is proc:
                task.process = None


def _frame(pipe, size, task):
    task.check()
    data = pipe.read(size)
    task.check()
    if len(data) != size:
        raise ValueError('增稳时实际解码帧数不足，不使用定格补足')
    return np.frombuffer(data, np.uint8)


def _warp(plane, adjustment, scale, subsample):
    dx, dy, rotation = adjustment
    h, w = plane.shape
    center = ((w-1)*.5, (h-1)*.5)
    mat = cv2.getRotationMatrix2D(center, -math.degrees(rotation), scale)
    mat[:, 2] += np.array([dx,dy]) * scale / subsample
    return cv2.warpAffine(plane, mat, (w,h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def render(source, filters, n, fps, w, h, encoding, folder, task):
    """Analyze and render the exact same timed frames. Keep YUV range intact."""
    ratio = min(1., 800/max(w,h))
    pw, ph = (max(4,round(x*ratio/2)*2) for x in (w,h))
    def decode(vf, fmt):
        return [*source,'-vf',','.join(vf),'-frames:v',str(n),'-an','-sn',
                '-fps_mode','passthrough','-pix_fmt',fmt,'-f','rawvideo','pipe:1']
    steps = []
    prev = None
    with _process(decode([*filters, f'scale={pw}:{ph}:flags=area'], 'gray'),folder,task,'motion') as pipe:
        for _ in range(n):
            cur = _frame(pipe,pw*ph,task).reshape(ph,pw)
            if prev is not None:
                steps.append(movement(prev,cur))
            prev = cur
    delta, scale = corrections(steps,fps,w,h)
    encode = ['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','yuv420p',
              '-s',f'{w}x{h}','-framerate',str(fps),'-i','pipe:0',*encoding]
    with _process(decode(filters,'yuv420p'), folder,task,'decode') as pipe:
        with _process(encode, folder,task,'stabilize',writing=True) as out:
            area = w*h
            for vector in delta:
                data = _frame(pipe,area*3//2,task)
                if scale == 1:
                    out.write(data)
                    continue
                y = data[:area].reshape(h,w)
                u,v = data[area:].reshape(2,h//2,w//2)
                for plane,sub in ((y,1),(u,2),(v,2)):
                    out.write(_warp(plane,vector,scale,sub))
