"""Local, frame-addressed camera reconform. No paths or executable filters in recipes.

The caller resolves the registered original and commits the new cache only after
its own revision check. Frame ids are native, zero-based CFR presentation frames.
The output is a silent, limited-range BT.709 timeline asset.
"""
from __future__ import annotations

import math
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

import av
import cv2 as cv
import numpy as np


def _check(ok, message='原片重建配方无效'):
    if not ok:
        raise ValueError(message)


def _number(x, low, high):
    return type(x) in (int, float) and low <= x <= high


def validate(recipe):
    """Validate the portable numeric schema before decoding any media."""
    required = {'version', 'width', 'height', 'fps', 'source_fps', 'ids', 'matrices', 'curves'}
    _check(isinstance(recipe, dict) and required <= recipe.keys() <= required | {'color_matrix', 'blend', 'rays'})
    _check(type(recipe['version']) is int and recipe['version'] == 1)
    w, h = recipe['width'], recipe['height']
    _check(all(type(c) is int and 2 <= c <= 8192 and not c % 2 for c in (w, h)) and w*h <= 4096*2160)
    fps = recipe['fps']
    _check(type(fps) is list and len(fps) == 2 and all(type(i) is int and 1 <= i <= 1_000_000 for i in fps)
           and 1 <= fps[0]/fps[1] <= 120 and _number(recipe['source_fps'], 1, 240))
    ids = recipe['ids']
    _check(type(ids) is list and 1 <= len(ids) <= 54_000 and
           all(type(i) is int and 0 <= i < 100_000_000 for i in ids) and
           all(0 <= b - a <= 2400 for a, b in zip(ids, ids[1:])), '原片帧表无效')
    curves = recipe['curves']
    _check(type(curves) is list and len(curves) == 3 and
           all(type(ch) is list and len(ch) == 256 and all(type(v) is int and 0 <= v < 256 for v in ch)
               for ch in curves), '原片调色曲线无效')
    mat = recipe['matrices']
    _check(type(mat) is list and len(mat) == len(ids) and
           all(type(row) is list and len(row) == 6 and
               all(_number(v, -65536, 65536) for v in row) and
               .001 <= abs(row[0]*row[4] - row[1]*row[3]) <= 256 and
               all(abs(row[c]) <= 32 for c in [0, 1, 3, 4]) for row in mat), '逐帧构图矩阵无效')
    if 'color_matrix' in recipe:
        matrix = recipe['color_matrix']
        _check(type(matrix) is list and len(matrix) == 3 and
               all(type(r) is list and len(r) == 4 and all(_number(x, -255, 255) for x in r) for r in matrix))
    blends = recipe.get('blend', [])
    _check(type(blends) is list and len(blends) <= len(ids))
    last = -1
    for b in blends:
        _check(type(b) is list and len(b) == 3 and type(b[0]) is int and last < b[0] < len(ids)
               and type(b[1]) is int and ids[b[0]] <= b[1] < 100_000_000 and _number(b[2], 0, 1))
        last = b[0]
    rays = recipe.get('rays', [])
    _check(type(rays) is list and len(rays) <= 32 and
           all(type(l) is list and len(l) == 5 and all(type(x) is int and 0 <= x <= 65536 for x in l)
               for l in rays))
    return len(ids)


def _read_frames(path, ids, cfg, gpu=False):
    """Seek once per contiguous run, check PTS, never approximate a missing frame."""
    options={}
    if gpu:
        from av.codec.hwaccel import HWAccel
        options['hwaccel']=HWAccel('cuda',allow_software_fallback=True)
    with av.open(str(path), mode='r', **options) as handle:
        stream = handle.streams.video[0]
        stream.thread_count = 3
        _check((stream.width, stream.height) == (cfg['width'], cfg['height']), '原片尺寸与重建配方不符')
        rate = stream.average_rate
        _check(rate and abs(float(rate) - cfg['source_fps']) < .001, '原片帧率与重建配方不符')
        origin = stream.start_time or 0
        run = None
        last = -100_000
        pic = None
        for target in ids:
            if target == last:
                yield pic
                continue
            if run is None or target - last > 45:
                handle.seek(origin + int(target / rate / stream.time_base), stream=stream, backward=True)
                run = handle.decode(stream)
            for frm in run:
                _check(frm.pts is not None, '原片没有可核对的时间戳')
                n = (frm.pts - origin) * stream.time_base * rate
                if round(n) < target:
                    continue
                _check(abs(n - target) < .25, f'未找到原片第 {target} 帧')
                pic = frm.to_ndarray(format='bgr24', src_colorspace='ITU709')
                last = target
                yield pic
                break
            else:
                raise ValueError(f'原片长度不足，缺少第 {target} 帧')


def _rays(image, rays, n):
    def ease(t):
        t = min(1., max(0., t))
        return t*t*(3-2*t)
    for j, (first, x1, y1, x2, y2) in enumerate(rays):
        k = n - first - (1, 0, 2)[j % 3]
        if not 0 <= k < 12:
            continue
        def endpoint(t):
            return round(x1 + (x2 - x1)*t), round(y1 + (y2 - y1)*t)
        a, b = endpoint(ease((k-7)/5)), endpoint(ease((k+1)/5))
        width = round((20 if j % 3 == 1 else 16)*min(1., (12-k)/3))
        for size, color in [(width+10, (30, 41, 34)), (width, (73, 219, 255))]:
            cv.line(image, a, b, color, size, cv.LINE_AA)
            for center in [a, b]:
                cv.circle(image, center, size//2, color, -1, cv.LINE_AA)


def _frames(path, recipe, gpu=False):
    if recipe.get('version')==2:
        from .layer_compound import frames
        yield from frames(path,recipe)
        return
    lut = np.uint8(recipe['curves']).T.reshape(256, 1, 3).copy()
    matrix = np.float32(recipe['color_matrix']) if 'color_matrix' in recipe else None
    rays = recipe.get('rays', [])
    reads = _read_frames(path, recipe['ids'], recipe, gpu)
    blends = {i: (other, weight) for i, other, weight in recipe.get('blend', [])}
    secondary = _read_frames(path, [t[0] for t in blends.values()], recipe, gpu)
    try:
        for j, image in enumerate(reads):
            if j in blends:
                _, alpha = blends[j]
                image = cv.addWeighted(image, 1-alpha, next(secondary), alpha, 0)
            affine = recipe['matrices'][j]
            if affine != [1, 0, 0, 0, 1, 0]:
                image = cv.warpAffine(image, np.float64(affine).reshape(2, 3),
                                      (recipe['width'], recipe['height']),
                                      flags=cv.INTER_LINEAR, borderMode=cv.BORDER_REPLICATE)
            image = cv.LUT(image, lut)
            if matrix is not None:
                image = cv.transform(image, matrix)
            if rays:
                _rays(image, rays, j)
            yield image
    finally:
        reads.close()
        secondary.close()


def _encode(path, recipe, dst, codec, progress, processor=None):
    rate = Fraction(*recipe['fps'])
    with av.open(str(dst), 'w', options={'video_track_timescale':str(rate.numerator),
                                         'movie_timescale':str(rate.numerator), 'movflags':'+faststart'}) as mux:
        stream = mux.add_stream(codec, rate=rate)
        stream.width, stream.height = recipe['width'], recipe['height']
        stream.pix_fmt = 'yuv420p'
        stream.time_base = 1/rate
        cc = stream.codec_context
        cc.color_range = cc.color_primaries = cc.color_trc = cc.colorspace = 1
        cc.gop_size = 6
        cc.max_b_frames = 0
        if codec == 'libx264':
            stream.options = {'preset':'veryfast', 'crf':'15'}
            cc.thread_count = 6
        else:
            cc.bit_rate = 0
            stream.options = {'preset':'p4', 'cq':'14', 'rc':'vbr'}
        mux.start_encoding()
        for n, image in enumerate(_frames(path, recipe, codec=='h264_nvenc')):
            if processor is not None: image=processor(image,n)
            frame = av.VideoFrame.from_ndarray(image, format='bgr24').reformat(
                format='yuv420p', src_colorspace='ITU709', dst_colorspace='ITU709')
            frame.pts, frame.time_base = n, 1/rate
            frame.color_range = frame.colorspace = frame.color_primaries = frame.color_trc = 1
            for packet in stream.encode(frame):
                mux.mux(packet)
            if progress:
                progress(n+1, len(recipe['ids']))
        for packet in stream.encode(None):
            mux.mux(packet)


def rebuild(path, recipe, destination, progress=None, processor=None):
    """Rebuild a new, non-overwriting cache MP4 from one verified source.

    The optional progress callback accepts completed and total frame counts.
    A failed decode or validation leaves the old timeline asset untouched.
    """
    dst = Path(destination)
    if recipe.get('version')==2:
        from .layer_compound import validate as validate_layers
        count=validate_layers(path,recipe)
        src=path
    else:
        src=Path(path)
        count = validate(recipe)
        _check(src.is_file() and src.suffix.lower() in ('.mp4', '.m4v', '.mov', '.mkv', '.avi'), '原片不存在或格式无效')
    _check(dst.suffix.lower() == '.mp4' and not dst.exists() and not dst.is_symlink(), '请为重建缓存提供新路径')
    dst.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='reconform-', dir=dst.parent) as folder:
        tmp = Path(folder) / 'source.mp4'
        try:
            _encode(src, recipe, tmp, 'h264_nvenc', progress, processor)
        except (av.FFmpegError, av.codec.codec.UnknownCodecError):
            tmp.unlink(missing_ok=True)
            _encode(src, recipe, tmp, 'libx264', progress, processor)
        with av.open(str(tmp)) as check:
            stream = check.streams.video[0]
            rate = Fraction(*recipe['fps'])
            _check(stream.frames == count and stream.average_rate == rate and not check.streams.audio
                   and (stream.width, stream.height) == (recipe['width'], recipe['height'])
                   and stream.duration*stream.time_base == count/rate, '重建缓存的时间基或尺寸有误')
        # Exclusive creation remains safe if two workers complete concurrently.
        import shutil
        with dst.open('xb') as out:
            try:
                with tmp.open('rb') as source:
                    shutil.copyfileobj(source, out, 1 << 20)
                out.flush()
            except BaseException:
                out.close()
                dst.unlink(missing_ok=True)
                raise
    return dst
