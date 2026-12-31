"""Render one short picture trial and measure its decoded first second."""
from hashlib import sha256
from pathlib import Path
from fractions import Fraction
import subprocess
import tempfile

import cv2
import numpy as np


_FF = ['ffmpeg','-nostdin','-v','error','-y']
_W, _H = 640, 360


def _frames(path, asset, shot, fps):
    from .render import _apply_motion
    _, start, count, rate, move, _ = shot
    moving = move in ('in','out')
    motion = dict(kind='zoom_'+move,amount=.069) if moving else {}
    w,h = (684,384) if moving else (_W,_H)
    args = _FF + ['-threads','3','-filter_threads','2']
    still = asset.get('still')
    if not still:
        args += ['-ss', str(start)]
    args += ['-i',str(path)]
    roles = set(asset.get('roles',()))
    filters = []
    if still:
        crop = asset.get('trial_crop')
        if not crop and 'feeding' in roles:
            crop = (.8,.78,0,.14)
        if not crop and 'recovery' in roles:
            crop = (1,.81,0,.19)
        if crop:
            a,b,x,y = map(float,crop)
            filters.append(f'crop=iw*{a}:ih*{b}:iw*{x}:ih*{y}')
        filters.append(f'split=2[a][b];[a]scale=480:270:force_original_aspect_ratio=increase,'
                       f'crop=480:270,gblur=sigma=24,eq=brightness=-0.125,scale={w}:{h}[bg];'
                       f'[b]scale=-2:{h}[fg];[bg][fg]overlay=(W-w)/2:0')
    else:
        filters.extend([f'setpts=(PTS-STARTPTS)/{rate}',f'fps={fps}',
                        f'scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos',f'crop={w}:{h}'])
    if move == 'tight':
        filters.extend([f'scale={round(w*1.13/2)*2}:{round(h*1.13/2)*2}',f'crop={w}:{h}'])
    args += ['-an','-vf',','.join(filters),'-frames:v',str(1 if still else count),
             '-pix_fmt','bgr24','-f','rawvideo','pipe:1']
    with subprocess.Popen(args,stdout=subprocess.PIPE) as proc:
        try:
            for j in range(count):
                if not still or not j:
                    buf = proc.stdout.read(w*h*3)
                    if len(buf) == w*h*3:
                        image = np.frombuffer(buf,np.uint8).reshape(h,w,3)
                    elif j == 0 or j < count-1 or buf:
                        raise ValueError(f'{shot[0]} 原片不足 {count} 帧')
                yield _apply_motion(image,motion,j,count,_W,_H)
        finally:
            proc.stdout.close()
        if proc.wait():
            raise ValueError(f'{shot[0]} 试剪解码失败')


def _measure(path, fps, frames):
    cap = cv2.VideoCapture(str(path))
    bright, sharp, diff = [], [], []
    last = None
    n = 0
    try:
        while True:
            ok,img = cap.read()
            if not ok:
                break
            if n < round(fps):
                gray = cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
                bright.append(gray.mean())
                sharp.append(cv2.Laplacian(gray,cv2.CV_32F).var())
                if last is not None:
                    diff.append(cv2.absdiff(gray,last).mean())
                last = gray
            n += 1
    finally:
        cap.release()
    if not n or n != frames:
        raise ValueError(f'试剪回读 {n} 帧，应为 {frames} 帧')
    def avg(values):
        return round(float(np.mean(values)),4) if values else 0.
    return dict(frames=n, brightness=avg(bright), detail=avg(sharp), motion=avg(diff))


def make_renderer(paths,directory,voices=None):
    """Voice tracks are unit-local. Source camera audio remains muted as in the master."""
    directory = Path(directory)
    directory.mkdir(parents=True,exist_ok=True)

    def make(cfg,u,segment,index):
        from .render import _apply_transition_in
        fps = Fraction(cfg['fps']).limit_denominator(100000)
        n = u['frames']
        if sum(x[2] for x in segment['shots']) != n:
            raise ValueError('试剪长度与口播帧数不一致')
        voice = (voices or {}).get(str(u['id']))
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            out = Path(tmp)/'trial.mp4'
            args = _FF + ['-f','rawvideo','-pixel_format','bgr24','-video_size',f'{_W}x{_H}',
                          '-framerate',str(fps),'-i','pipe:0']
            if voice:
                args += ['-i',str(voice),'-map','0:v','-map','1:a:0','-af',
                         f'apad,atrim=duration={float(n/fps):.9f}','-c:a','aac','-b:a','192k']
            args += ['-c:v','libx264','-threads','4','-preset','veryfast','-crf','17',
                     '-pix_fmt','yuv420p','-movflags','+faststart',str(out)]
            with subprocess.Popen(args,stdin=subprocess.PIPE) as enc:
                prev = None
                for shot in segment['shots']:
                    key,tr = shot[0],shot[5]
                    steps = {'fade':6,'snap':3}.get(tr,0)
                    mode = 'slide_left' if tr=='snap' else 'dissolve'
                    for j,img in enumerate(_frames(paths[key],cfg['assets'][key],shot,fps)):
                        if j < steps:
                            img = _apply_transition_in(img,prev,mode,(j+1)/(steps+1))
                        enc.stdin.write(img.tobytes())
                    prev = img
                enc.stdin.close()
                if enc.wait():
                    raise ValueError('试剪合成失败')
            measured = _measure(out,float(fps),n)
            digest = sha256(out.read_bytes()).hexdigest()
            target = directory/f'trial-{int(index)}-{digest[:16]}.mp4'
            out.replace(target)
            return dict(file=target.name,sha256=digest,**measured)
    make.directory=directory
    return make
