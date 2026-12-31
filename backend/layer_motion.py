"""Bounded transparent layers for tracked overlays and contour strokes.

Keep all sample coordinates in the timeline canvas. Only decode the requested
source interval and only encode the area touched by the layer in this batch.
"""
from __future__ import annotations
import math

import av
import cv2
import numpy as np
from PIL import Image, ImageColor, ImageOps
from .layer_effects import sample, draw_panel


def shape(row, frame):
    key = frame - row['start']
    if row.get('track'):
        x,y,w,h,a=row['track'][key][:5]
    else:
        x,y,w,h,a=row['x'],row['y'],row['w'],row['h'],row.get('rotation',0)
    dx,dy,s,angle,_=sample(row.get('keyframes'),key)
    return x+dx,y+dy,w*s,h*s,a+angle


def crop(row, start, end, size):
    width, height = size
    left, top, right, bottom = width, height, 0, 0
    for n in range(start, end):
        x, y, w, h, angle = shape(row, n)
        rad = math.radians(angle)
        cs, sn = abs(math.cos(rad)), abs(math.sin(rad))
        rx, ry = .5*(cs*w+sn*h), .5*(cs*h+sn*w)
        left, right = min(left, x-rx), max(right, x+rx)
        top, bottom = min(top, y-ry), max(bottom, y+ry)
    a, b = max(0, math.floor(left/2)*2-2), max(0, math.floor(top/2)*2-2)
    c, d = min(width, math.ceil(right/2)*2+2), min(height, math.ceil(bottom/2)*2+2)
    return a, b, c-a, d-b


def _samples(path, info, offset, count, rate, high=False):
    if info.get('kind') == 'image':
        if high:
            from .layer_gpu import _still
            picture=_still(path)
            if picture.dtype==np.uint8:picture=picture.astype(np.uint16)*257
            else:picture=np.rint(picture*65535.).astype(np.uint16)
        else:
            with Image.open(path) as img:
                picture = np.asarray(ImageOps.exif_transpose(img).convert('RGBA'))
        for _ in range(count):
            yield picture
        return
    with av.open(str(path)) as inp:
        stream = inp.streams.video[0]
        stream.codec_context.thread_count = 2
        base = stream.start_time or 0
        if offset and stream.time_base:
            start = int(offset / rate / stream.time_base)
            inp.seek(base + start, stream=stream, backward=True)
        # Hold the most recent frame until the next presentation timestamp.
        # One decoded frame after the requested range is sufficient.
        current = None
        index = 0
        picture = None
        for frame in inp.decode(stream):
            if frame.pts is None:
                raise ValueError('贴层视频缺少可靠的帧时间戳')
            pts = (frame.pts - base) * stream.time_base
            while (offset+index)/rate + stream.time_base/2 < pts:
                if current is None:
                    raise ValueError('无法定位跟踪贴层的视频入点')
                if picture is None:
                    picture = current.to_ndarray(format='rgba64le' if high else 'rgba')
                yield picture
                index += 1
                if index == count:
                    return
            current, picture = frame, None
        if current is None:
            raise ValueError('贴层视频超出可用帧范围')
        duration = (current.duration or 0)*stream.time_base
        if duration <= 0:
            duration = 1/(stream.average_rate or rate)
        end = (current.pts-base)*stream.time_base+duration
        picture = current.to_ndarray(format='rgba64le' if high else 'rgba')
        for n in range(index,count):
            if (offset+n)/rate >= end:
                raise ValueError('贴层视频长度不足')
            yield picture


def _alpha(row, frame):
    a = row.get('fadeIn',0)
    b = row.get('fadeOut',0)
    opacity=sample(row.get('keyframes'),frame-row['start'])[4]
    return row['opacity'] * opacity * min(1, (frame-row['start'])/a if a else 1,
                                (row['end']-1-frame)/b if b else 1)


def _sticker(row, frame, box, source):
    x,y,w,h,angle = shape(row,frame)
    dx,dy,cw,ch = box
    # OpenCV uses screen coordinates. Positive angles here turn clockwise.
    rad = math.radians(angle)
    cs, sn = math.cos(rad), math.sin(rad)
    sx,sy = w/source.shape[1], h/source.shape[0]
    transform = np.array([[cs*sx,-sn*sy,x-dx-.5],
                          [sn*sx, cs*sy,y-dy-.5]], dtype=np.float64)
    transform[:,2] -= transform[:,:2] @ ((np.array(source.shape[1::-1])-1)*.5)
    image = cv2.warpAffine(source,transform,(cw,ch),flags=cv2.INTER_LINEAR)
    alpha = _alpha(row,frame)
    if alpha < 1:
        image[:,:,3] = np.rint(image[:,:,3]*alpha).astype(image.dtype)
    return image


def _stroke(row, frame, box):
    x,y,w,h,angle = shape(row,frame)
    dx,dy,cw,ch = box
    stroke = max(1,round(row['size']))
    center = round((x-dx-.5)*16), round((y-dy-.5)*16)
    axes = max(1,round((w-stroke)*8)), max(1,round((h-stroke)*8))
    arcs = row.get('arcs')
    a,b = arcs[frame-row['start']] if arcs else (0,360)
    alpha = np.zeros((ch,cw), np.uint8)
    if b > a:
        cv2.ellipse(alpha,center,axes,angle,a,b,255,stroke,cv2.LINE_AA,shift=4)
    # Constant RGB with a separate coverage mask keeps AA edges straight-alpha.
    picture = Image.new('RGBA',(cw,ch),ImageColor.getrgb(row['color']))
    picture.putalpha(Image.fromarray(alpha))
    return np.asarray(picture)


def render(row, start, end, size, rate, path, source=None, info=None, high=False):
    box = crop(row,start,end,size)
    x,y,w,h = box
    if w<2 or h<2:
        return None
    sequence = None
    card=None
    if row.get('panel'):
        card=np.asarray(draw_panel(row['panel']))
        if high:card=card.astype(np.uint16)*257
    elif row['kind'] == 'overlay':
        sequence = _samples(source, info, row['offset']+start-row['start'], end-start, rate, high=high)
    try:
        with av.open(str(path), 'w') as out:
            video = out.add_stream('ffv1' if high else 'qtrle',rate=rate)
            video.width,video.height,video.pix_fmt = w,h,'gbrap16le' if high else 'argb'
            video.time_base = 1/rate
            # Cache exactly one *raster*, never a timeline position. Duplicate
            # frames are still encoded and receive distinct PTS. A moving
            # video sticker must always read the matching source sample.
            previous = None
            for i,frame in enumerate(range(start,end)):
                state = None
                if card is not None:
                    state = (*shape(row,frame), _alpha(row,frame))
                elif sequence is None:
                    arcs = row.get('arcs')
                    state = (*shape(row,frame), *(arcs[frame-row['start']] if arcs else (0,360)))
                if state is None or state!=previous:
                    if card is not None:
                        arr = _sticker(row,frame,box,card)
                    elif sequence is None:
                        arr = _stroke(row,frame,box)
                    else:
                        arr = _sticker(row,frame,box,next(sequence))
                    if high:
                        if arr.dtype==np.uint8:arr=arr.astype(np.uint16)*257
                        image=av.VideoFrame.from_ndarray(arr,format='rgba64le').reformat(format='gbrap16le')
                    else:
                        image = av.VideoFrame.from_ndarray(arr,format='rgba').reformat(format='argb')
                    previous = state
                image.pts,image.time_base = i,1/rate
                for packet in video.encode(image):
                    out.mux(packet)
            for packet in video.encode():
                out.mux(packet)
    finally:
        if sequence is not None:
            sequence.close()
    return x,y
