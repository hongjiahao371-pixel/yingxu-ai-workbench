"""Shared high-precision operators. BGR samples are unsigned, full-range 16 bit.
Graphics are rasterized as coverage planes before compositing onto camera RGB.
"""
from functools import lru_cache
from pathlib import Path

import av
import cv2 as cv
import numpy as np
from PIL import Image, ImageOps

from . import layer_depth as depth
from .layer_origin import _check


class Source:
    """Select source frames by ordinal. A VFR stream is counted from the start."""
    def __init__(self, path, stack, gpu=False):
        self.path=Path(path)
        self.stack=stack
        self.last=-1
        self.frame=None
        self.still=self.path.suffix.lower() in ('.jpg','.jpeg','.png','.webp','.bmp','.tiff','.tif')
        if self.still:
            self.frame=still_image(self.path)
            return
        options={}
        if gpu:
            from av.codec.hwaccel import HWAccel
            options['hwaccel']=HWAccel('cuda',allow_software_fallback=True)
        self.gpu=gpu
        self.f=stack.enter_context(av.open(str(path),mode='r',**options))
        self.stream=s=self.f.streams.video[0]
        s.thread_count=3
        self.rate=s.average_rate
        self.cfr=(self.rate and self.rate==s.base_rate and s.duration and s.frames
                  and abs(s.duration*s.time_base*self.rate-s.frames)<.1)
        self.origin=s.start_time or 0
        self.run=self.f.decode(s)
        self.conv=av.video.reformatter.VideoReformatter()
        comp=s.codec_context.format.components
        self.deep=any(c.bits>8 for c in comp)
        self.alpha=any(c.is_alpha for c in comp)

    def _seek(self,n):
        self.f.seek(self.origin+int(n/self.rate/self.stream.time_base),stream=self.stream,backward=True)
        self.run=self.f.decode(self.stream)

    def read(self,n):
        _check(type(n)==int and n>=0,'源画面索引越界')
        if self.still or n==self.last:return self.frame
        seek=self.cfr and (n<self.last or n-self.last>45)
        if seek:self._seek(n)
        elif n<self.last:
            self.f.seek(self.origin,stream=self.stream,backward=True)
            self.run=self.f.decode(self.stream)
            self.last=-1
        for frm in self.run:
            if seek:
                _check(frm.pts is not None,'源画面缺少时间戳')
                index=(frm.pts-self.origin)*self.stream.time_base*self.rate
                self.last=round(index)
                if self.last<n:continue
                if abs(index-n)>.25:
                    # Nominal CFR container with non-uniform sample durations.
                    self.cfr=False
                    self.last=n+1
                    return self.read(n)
            else:self.last+=1
            if self.last<n:continue
            depth._check_sdr(frm)
            if self.gpu and self.deep and max(c.bits for c in frm.format.components)<=8:
                raise RuntimeError('硬件解码降低了原片精度')
            fmt='bgra64le' if self.alpha else 'bgr48le'
            rgb=depth._convert(self.conv,frm,fmt)
            channels=4 if self.alpha else 3
            self.frame=np.ndarray((rgb.height,rgb.width,channels),dtype='<u2',buffer=rgb.planes[0],
                              strides=(rgb.planes[0].line_size,2*channels,2))
            return self.frame
        raise ValueError('合成原片长度不足，无法定位指定帧')


def still_image(path):
    # IMREAD_UNCHANGED preserves 16-bit PNG/TIFF and does not apply EXIF rotation.
    with Image.open(path)as source:
        orientation=source.getexif().get(274,1)
        palette_alpha='transparency' in source.info
    img=cv.imdecode(np.fromfile(path,np.uint8),cv.IMREAD_UNCHANGED)
    if img is None or palette_alpha and (img.ndim!=3 or img.shape[2]!=4):
        with Image.open(path)as source:
            img=cv.cvtColor(np.asarray(ImageOps.exif_transpose(source).convert('RGBA')),cv.COLOR_RGBA2BGRA)
            orientation=1
    _check(img.dtype in (np.uint8,np.uint16),'仅支持整数 SDR 图像')
    if img.ndim==2:img=cv.cvtColor(img,cv.COLOR_GRAY2BGR)
    if orientation in (5,6,7,8):img=cv.transpose(img)
    flip={2:1,3:-1,4:0,6:1,7:-1,8:0}.get(orientation)
    if flip is not None:img=cv.flip(img,flip)
    return img if img.dtype==np.uint16 else img.astype(np.uint16)*257


@lru_cache(24)
def _curve(knots):
    return depth._source_lut(knots)


def curves(im,knots):
    if im.shape[2]==4:
        result=im.copy()
        result[:,:,:3]=curves(im[:,:,:3],knots)
        return result
    if im.dtype==np.uint8:
        return cv.LUT(im,np.uint8(knots).T.reshape(256,1,3))
    lut=_curve(tuple(tuple(c) for c in knots))
    return depth._lut(im,lut)


def transform(im,mat):
    if im.shape[2]==4:
        result=im.copy()
        result[:,:,:3]=transform(im[:,:,:3],mat)
        return result
    matrix=np.asarray(mat,np.float32)
    if im.dtype==np.uint16 and matrix.shape==(3,4):
        matrix=matrix.copy()
        matrix[:,3]*=257.
    return cv.transform(im,matrix)


def premultiply(src):
    """Interpolate associated color to avoid leaking hidden RGB into the edge."""
    result=src.astype(np.float32)
    result[:,:,:3]*=result[:,:,3:]/65535.
    return result


def straight(src):
    a=src[:,:,3:]
    result=np.empty(src.shape,np.uint16)
    result[:,:,3:]=np.rint(np.clip(a,0,65535))
    color=src[:,:,:3]*(65535./np.maximum(a,1e-8))
    result[:,:,:3]=np.rint(np.clip(color,0,65535))
    return result


def vector(im,shape,geometry,bgr,width=-1):
    """OpenCV anti-aliasing is implemented on 8-bit coverage only."""
    if im.dtype==np.uint8:
        _paint(im,shape,geometry,bgr,width)
        return
    if shape=='circle':
        p,r=geometry
        pts=np.array([np.subtract(p,r),np.add(p,r)])
    else:pts=np.asarray(geometry)
    lo=np.maximum(pts.min(axis=0)-abs(width)-3,0)
    hi=np.minimum(pts.max(axis=0)+abs(width)+4,im.shape[1::-1])
    if np.any(hi<=lo):return
    x,y=lo
    region=im[y:hi[1],x:hi[0]]
    coverage=np.zeros(region.shape[:2],np.uint8)
    points=(tuple(np.subtract(p,lo)),r) if shape=='circle' else np.int32(pts-lo)
    _paint(coverage,shape,points,255,width)
    alpha=coverage.astype(np.float32)[...,None]/255.
    region[:]=np.rint(region*(1-alpha)+np.asarray(bgr,np.float32)*257.*alpha)


def _paint(im,shape,g,c,w):
    if shape=='circle':cv.circle(im,g[0],g[1],c,w,cv.LINE_AA)
    elif shape=='line':cv.line(im,g[0],g[1],c,w,cv.LINE_AA)
    elif shape=='rectangle':cv.rectangle(im,g[0],g[1],c,w,cv.LINE_AA)
    elif shape=='triangle':cv.fillConvexPoly(im,g,c,cv.LINE_AA)
    else:cv.polylines(im,[g],shape=='closed',c,w,cv.LINE_AA)
