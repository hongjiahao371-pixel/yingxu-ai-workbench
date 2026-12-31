"""BT.709 high precision shot reconstruction and Main 10 cache creation.

Single-camera and multi-input originals are decoded to unsigned BGR48. Every source curve is interpolated
at 16-bit precision, including inherited 256-knot curves. No browser cache is
used as input. Graphics mattes are weights, never a substitute for source RGB.
"""
from __future__ import annotations

from contextlib import ExitStack, closing
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import shutil

import av
import cv2 as cv
import numpy as np

from . import layer_color as color, layer_origin as origin
from .layer_origin import _check


def _lut(image, table):
    if table is None:
        return image
    # The OpenCV 4.x fallback uses the same table, never an 8-bit reduction.
    if _NATIVE_LUT:
        return cv.LUT(image,table)
    return cv.merge([table[:,0,c][image[:,:,c]] for c in range(3)])


try:
    cv.LUT(np.zeros((1,1),np.uint16),np.zeros(65536,np.uint16))
    _NATIVE_LUT=True
except cv.error:
    _NATIVE_LUT=False


def _table(values):
    codes = np.clip(np.rint(values),0,65535).astype(np.uint16)
    if np.all(codes==np.arange(65536)[:,None]):
        return None
    return np.ascontiguousarray(codes.reshape(65536,1,3))


def _source_lut(curves):
    # A source knot at code 1.0 (8 bit) lives at code 257.0 (16 bit).
    grid = np.arange(65536)/257.
    knots = np.arange(256)
    return _table(np.stack([np.interp(grid,knots,c)*257. for c in curves],axis=-1))


def _compile(d):
    # Same transfer as the SDR preview, evaluated prior to any output rounding.
    x = np.arange(65536,dtype=np.float64)/65535.
    gain = 2**(d['exposure']/2.2)
    x *= gain
    if gain>1:
        t = np.maximum(x-.65,0)
        x = np.minimum(x,.65)+t/(1+t*(1/.35-1/(gain-.65)))
    x = np.clip((x-.45)*2**(d['contrast']/105)+.45,0,1)
    if any(d.get('curve',[])):
        x = color._curve(x,d['curve'])
    y = (x + d['shadows']*.0039*4*x*(1-x)**3
         + d['highlights']*.0039*4*x**3*(1-x)
         + d['blacks']*.00145*(1-x)**4 + d['whites']*.00145*x**4)
    warm,magenta = d['temp']*.00175,d['tint']*.0015
    wb = np.array([-warm+magenta,-magenta,warm+magenta])
    wb -= (color._Y@wb)[0]
    bgr = y[:,None]*np.exp(wb)
    for name,weight in (('lift',(1-x)**2),('mid',4*x*(1-x)),('gain',x**2)):
        if name in d and any(d[name]):
            bgr += weight[:,None]*np.asarray(d[name][::-1])*.00135
    lut = _table(np.maximum.accumulate(bgr,axis=0)*65535.)
    s = d['sat']/100.
    sat = np.float32((1+s)*np.eye(3)-s*color._Y) if s else None
    return None if lut is sat is None else (lut,sat)


def _grade(pic, correction):
    if correction is None:
        return pic
    lut,sat = correction
    out = _lut(pic,lut)
    if sat is not None:
        out = cv.transform(out,sat)
    return out


def _mix(dst,src,alpha,amount):
    # blendLinear only supports 8U or 32F, and biases matched pixels by epsilon.
    # Interpolate a signed difference in small strips to bound peak RAM on UHD.
    for start in range(0,len(dst),256):
        rows=slice(start,start+256)
        weight=cv.multiply(alpha[rows],amount/25500.,dtype=cv.CV_32F)
        delta=cv.subtract(src[rows],dst[rows],dtype=cv.CV_32F)
        cv.multiply(delta,cv.merge([weight]*3),dst=delta)
        cv.add(delta,dst[rows],dst=dst[rows],dtype=cv.CV_16U)


def _subject(mask,matte,frame,size):
    _check(callable(matte),'主体蒙版离线，不能导出')
    alpha=matte(mask['subject'],frame)
    _check(isinstance(alpha,np.ndarray) and alpha.ndim==2 and alpha.dtype==np.uint8 and alpha.size>0,
           '主体蒙版缺帧或格式错误')
    if alpha.shape[::-1]!=size:
        alpha=cv.resize(alpha,size,interpolation=cv.INTER_LINEAR)
    if mask['invert']:
        alpha=cv.bitwise_not(alpha)
    x,y,w,h=cv.boundingRect(alpha)
    return np.s_[y:y+h,x:x+w],alpha[y:y+h,x:x+w]


class Processor:
    def __init__(self,cfg,matte=None):
        self.cfg=d=color.normalize({} if cfg is None else cfg)
        self.matte=matte
        self.primary=_compile(d)
        self.local=[]
        for m in d['masks']:
            if m['enabled'] and (m['opacity'] or any(k.get('opacity') for k in m['keys'])):
                adjustment=_compile(m)
                if adjustment:self.local.append((m,adjustment))
        self.active=bool(self.primary or self.local)

    def __call__(self,image,frame=0):
        _check(isinstance(image,np.ndarray) and image.dtype==np.uint16 and
               image.ndim==3 and image.shape[2]==3 and min(image.shape[:2])>0,'高精度调色需要 BGR48')
        _check(type(frame)==int and frame>=0,'请指定有效的素材帧号')
        if not self.active:return image
        out=_grade(image,self.primary)
        if out is image:out=out.copy()
        for mask,correction in self.local:
            amount=color._opacity(mask,frame)
            if not amount:continue
            if mask.get('subject') is not None:
                roi,a=_subject(mask,self.matte,frame,image.shape[1::-1])
                if not a.size:continue
            else:
                spec=color._zone(image.shape,mask,frame)
                x0,y0,x1,y1=color._bounds(spec)
                roi=np.s_[y0:y1,x0:x1]
                a=color._alpha(spec)
            src=out[roi]
            _mix(src,_grade(src,correction),a,amount)
        if self.cfg['skin']:
            # Only the classifier consumes an 8-bit copy. Both inputs to the
            # protected-color calculation still carry all original RGB bits.
            roi,a=color._skin(cv.convertScaleAbs(image,alpha=1/257.),self.cfg['skinRegions'],frame)
            if cv.countNonZero(a):
                src,dst=image[roi],out[roi]
                delta=cv.subtract(cv.transform(dst,color._Y),cv.transform(src,color._Y),dtype=cv.CV_32F)
                protected=cv.add(src,cv.merge([delta]*3),dtype=cv.CV_16U)
                _mix(dst,protected,a,self.cfg['skin'])
        return out

    process=__call__


def process(image_bgr_uint16,cfg,frame=0,matte=None):
    return Processor(cfg,matte)(image_bgr_uint16,frame)


def _check_sdr(video):
    _check(video.color_trc not in (16,18) and video.color_primaries!=9 and video.colorspace not in (9,10),
           '本流程只支持 SDR，HDR 或 BT.2020 原片需先做色彩管理')


def check_sdr_file(path):
    # Check the registered, active video rather than relying on the browser
    # proxy, whose metadata may no longer describe the original transfer.
    with av.open(str(path),mode='r') as f:
        _check(len(f.streams.video)>0,'导出素材缺少视频流')
        _check_sdr(f.streams.video[0].codec_context)


def _convert(converter,picture,fmt):
    source='ITU601' if picture.colorspace in (5,6) else 'ITU709'
    kwargs=dict(format=fmt,src_colorspace=source,dst_colorspace='ITU709')
    try:
        return converter.reformat(picture,threads=4,**kwargs)
    except TypeError:
        return converter.reformat(picture,**kwargs)


def _read(path,ids,recipe,gpu):
    if not ids:return
    options={}
    if gpu:
        from av.codec.hwaccel import HWAccel
        options['hwaccel']=HWAccel('cuda',allow_software_fallback=True)
    with av.open(str(path),mode='r',**options) as f:
        stream=f.streams.video[0]
        stream.thread_count=3
        _check((stream.width,stream.height)==(recipe['width'],recipe['height']),'原片尺寸与重建配方不符')
        rate=stream.average_rate
        _check(rate and abs(float(rate)-recipe['source_fps'])<.001,'原片帧率与重建配方不符')
        base=stream.start_time or 0
        run=pic=None
        last=-100000
        conv=av.video.reformatter.VideoReformatter()
        for target in ids:
            if target==last:
                yield pic
                continue
            if run is None or target-last>45 or target<last:
                f.seek(base+int(target/rate/stream.time_base),stream=stream,backward=True)
                run=f.decode(stream)
            for frm in run:
                _check(frm.pts is not None,'原片没有可核对的时间戳')
                n=(frm.pts-base)*stream.time_base*rate
                if round(n)<target:continue
                _check(abs(n-target)<.25,f'未找到原片第 {target} 帧')
                _check_sdr(frm)
                if gpu and any(c.bits>8 for c in stream.codec_context.format.components):
                    if max(c.bits for c in frm.format.components)<=8:
                        raise RuntimeError('硬件解码降低了原片精度')
                rgb=_convert(conv,frm,'bgr48le')
                pic=np.ndarray((rgb.height,rgb.width,3),dtype='<u2',buffer=rgb.planes[0],
                               strides=(rgb.planes[0].line_size,6,2))
                last=target
                yield pic
                break
            else:
                raise ValueError(f'原片长度不足，缺少第 {target} 帧')


def _render_rays(image,rays,n):
    # Recover alpha by drawing against black and white, without ever sending
    # the underlying shot through OpenCV's 8-bit antialiased line renderer.
    active=[r for j,r in enumerate(rays) if 0<=n-r[0]-(1,0,2)[j%3]<12]
    if not active:return image
    xs=[x for r in active for x in (r[1],r[3])]
    ys=[y for r in active for y in (r[2],r[4])]
    x0,x1=max(0,min(xs)-24),min(image.shape[1],max(xs)+24)
    y0,y1=max(0,min(ys)-24),min(image.shape[0],max(ys)+24)
    if x1<=x0 or y1<=y0:return image
    local=[(t,x-x0,y-y0,u-x0,v-y0) for t,x,y,u,v in rays]
    roi=image[y0:y1,x0:x1]
    black=np.zeros(roi.shape,np.uint8)
    white=np.full(roi.shape,255,np.uint8)
    origin._rays(black,local,n)
    origin._rays(white,local,n)
    remaining=cv.subtract(white,black)
    bg=cv.multiply(remaining,roi,scale=1/255.,dtype=cv.CV_16U)
    result=image.copy()
    result[y0:y1,x0:x1]=cv.add(bg,black.astype(np.uint16)*257)
    return result


def frames(path,recipe,gpu=False):
    """Decode and evaluate source transforms at 16 bits, before secondary grading."""
    if recipe.get('version')==2:
        from . import layer_compound
        _check(isinstance(path,(list,tuple)), '合成需要可用的原片列表')
        yield from layer_compound.frames(path,recipe,high=True,gpu=gpu)
        return
    if isinstance(path,(list,tuple)):
        _check(len(path)==1,'单源重建仅可使用一个原片')
        path=path[0]
    origin.validate(recipe)
    lut=_source_lut(recipe['curves'])
    matrix=np.float32(recipe['color_matrix']) if 'color_matrix' in recipe else None
    if matrix is not None:matrix[:,3]*=257.
    blends={i:(other,w) for i,other,w in recipe.get('blend',[])}
    rays=recipe.get('rays',[])
    with closing(_read(path,recipe['ids'],recipe,gpu)) as feed, \
            closing(_read(path,[v[0] for v in blends.values()],recipe,gpu)) as secondary:
        for n,src in enumerate(feed):
            if n in blends:
                _,w=blends[n]
                src=cv.addWeighted(src,1-w,next(secondary),w,0)
            affine=recipe['matrices'][n]
            if affine!=[1,0,0,0,1,0]:
                src=cv.warpAffine(src,np.float64(affine).reshape(2,3),(recipe['width'],recipe['height']),
                                  flags=cv.INTER_LINEAR,borderMode=cv.BORDER_REPLICATE)
            image=_lut(src,lut)
            if matrix is not None:
                image=cv.transform(image,matrix)
            if rays:
                image=_render_rays(image,rays,n)
            yield image


class _Writer:
    def __init__(self,stack,path,recipe,ten,hardware):
        self.rate=Fraction(*recipe['fps'])
        self.mux=stack.enter_context(av.open(str(path),'w',options={
            'video_track_timescale':str(self.rate.numerator),
            'movie_timescale':str(self.rate.numerator),'movflags':'+faststart'}))
        name=(('hevc_nvenc' if ten else 'h264_nvenc') if hardware else ('libx265' if ten else 'libx264'))
        s=self.stream=self.mux.add_stream(name,rate=self.rate)
        s.width,s.height=recipe['width'],recipe['height']
        self.fmt=s.pix_fmt=('p010le' if hardware else 'yuv420p10le') if ten else 'yuv420p'
        s.time_base=1/self.rate
        cc=s.codec_context
        cc.color_range=cc.color_primaries=cc.color_trc=cc.colorspace=1
        cc.gop_size=30 if ten else 6
        cc.max_b_frames=0
        if ten:s.codec_context.codec_tag='hvc1'
        if hardware:
            cc.bit_rate=0
            opts={'preset':'p4' if ten else 'p3','cq':'11' if ten else '14','rc':'vbr'}
            if ten:opts['profile']='main10'
        else:
            opts={'preset':'veryfast','crf':'12' if ten else '15'}
            if ten:opts['x265-params']='log-level=error:pools=4:frame-threads=2'
            cc.thread_count=4
        s.options=opts
        self.conv=av.video.reformatter.VideoReformatter()
        self.mux.start_encoding()

    def write(self,img,n):
        try:
            frame=av.VideoFrame.from_numpy_buffer(np.ascontiguousarray(img),format='bgr48le')
        except (AttributeError,ValueError):
            frame=av.VideoFrame.from_ndarray(img,format='bgr48le')
        frame=_convert(self.conv,frame,self.fmt)
        frame.pts,frame.time_base=n,1/self.rate
        frame.color_range=frame.colorspace=frame.color_primaries=frame.color_trc=1
        for packet in self.stream.encode(frame):self.mux.mux(packet)

    def finish(self):
        for packet in self.stream.encode(None):self.mux.mux(packet)


def _encode(path,recipe,files,processor,progress,hardware):
    with ExitStack() as stack:
        outputs={name:_Writer(stack,dst,recipe,name=='master',hardware) for name,dst in files.items()}
        feed=stack.enter_context(closing(frames(path,recipe,hardware)))
        for n,src in enumerate(feed):
            img=processor(src,n)
            for name,output in outputs.items():
                output.write(src if name=='neutral' else img,n)
            if progress:progress(n+1,recipe['frames'] if recipe.get('version')==2 else len(recipe['ids']))
        for output in outputs.values():output.finish()


def rebuild(path,recipe,destination,progress=None,*,cfg=None,matte=None,neutral=None,preview=None):
    """Render the 10-bit shot and optional browser plates in one source pass.

    All destinations must be new .mp4 files. Inputs and outputs must be resolved
    by the host beforehand. A failed or incomplete export publishes no file.
    """
    if recipe.get('version')==2:
        from . import layer_compound
        _check(isinstance(path,(list,tuple)), '合成需要可用的原片列表')
        count=layer_compound.validate(path,recipe)
    else:count=origin.validate(recipe)
    processor=Processor(cfg,matte)
    paths={'master':Path(destination)}
    if neutral is not None:paths['neutral']=Path(neutral)
    if preview is not None:paths['preview']=Path(preview)
    _check(len(set(p.resolve() for p in paths.values()))==len(paths),'导出路径不能重复')
    for p in paths.values():
        _check(p.suffix.lower()=='.mp4' and not p.exists() and not p.is_symlink(),'请指定新建的 MP4 缓存文件')
        p.parent.mkdir(exist_ok=True,parents=True)
    with TemporaryDirectory(dir=paths['master'].parent,prefix='highdepth-') as tmp:
        files={name:Path(tmp)/(name+'.mp4') for name in paths}
        hardware=os.environ.get('AICUT_VIDEO_ENCODER')!='cpu' and min(recipe['width'],recipe['height'])>=160
        try:
            _encode(path,recipe,files,processor,progress,hardware)
        except (av.FFmpegError,av.codec.codec.UnknownCodecError,RuntimeError,ImportError):
            if not hardware:raise
            for p in files.values():p.unlink(missing_ok=True)
            _encode(path,recipe,files,processor,progress,False)
        rate=Fraction(*recipe['fps'])
        for name,p in files.items():
            with av.open(str(p)) as h:
                s=h.streams.video[0]
                ten=name=='master'
                _check(len(h.streams)==1 and s.average_rate==rate and s.frames==count and
                       (s.width,s.height)==(recipe['width'],recipe['height']) and
                       s.duration*s.time_base==count/rate and s.codec_context.name==('hevc' if ten else 'h264')
                       and s.codec_context.format.name==('yuv420p10le' if ten else 'yuv420p')
                       and s.codec_context.colorspace==s.codec_context.color_primaries==s.codec_context.color_trc==1
                       and s.codec_context.color_range==1
                       and (not ten or (s.profile=='Main 10' and s.codec_context.codec_tag=='hvc1')),
                       '视频位深、时长或色彩标签不符合目标')
        created=[]
        try:
            for name,p in files.items():
                with paths[name].open('xb') as dst:
                    created.append(paths[name])
                    with p.open('rb') as src:shutil.copyfileobj(src,dst,1<<20)
        except BaseException:
            for p in created:p.unlink(missing_ok=True)
            raise
    return paths['master']
