"""Offscreen OpenGL compositor. Source clocks and overlays use global edit frames.

Kept separate from encoding so a GL driver failure can restart the *entire*
range on the reference renderer. The framebuffer stores BT.709 Y'CbCr in
32-bit floats. Even for SDR 8-bit output there is only one 4:2:0 packing pass.
"""
from __future__ import annotations
import math
import os
import time
from contextlib import ExitStack,closing,contextmanager
from fractions import Fraction
from collections import Counter
from queue import Queue,Full
from threading import Event,Thread

import av
import numpy as np
from PIL import Image,ImageOps
from . import layer_motion as motion

VERT = """#version 430
out vec2 uv;
void main(){
  uv=vec2((gl_VertexID<<1)&2,gl_VertexID&2);
  gl_Position=vec4(uv*2.-1.,0.,1.);
}"""
BASE = """#version 430
in vec2 uv;
out vec4 col;
uniform {T} yPlane,uPlane,vPlane;
uniform vec2 imageSize;
uniform vec4 window;
uniform vec2 scale;
uniform vec3 grade;
vec3 raw(ivec2 p){
   ivec2 h=p/2;
   return (vec3(float(texelFetch(yPlane,p,0).r),CHROMA)*CONVERT-vec3(64,512,512))/vec3(876,896,896);
}
void main(){
  vec2 at=(uv-.5)*scale+.5;
  vec3 x=vec3(0);
  if(all(greaterThanEqual(at,vec2(0))) && all(lessThan(at,vec2(1)))){
    vec2 pixel=window.xy+at*window.zw;
    ivec2 p=clamp(ivec2(pixel),ivec2(0),ivec2(imageSize)-1);
    x=raw(p);
    if(any(greaterThan(abs(pixel-(vec2(p)+.5)),vec2(.003)))){
       vec2 pos=clamp(pixel-.5,window.xy,window.xy+window.zw-1.);
       ivec2 a=ivec2(pos),b=min(a+1,ivec2(imageSize)-1);
       vec2 f=fract(pos);
       x=mix(mix(raw(a),raw(ivec2(b.x,a.y)),f.x),mix(raw(ivec2(a.x,b.y)),raw(b),f.x),f.y);
    }
  }
  col=vec4(x*grade.xzz+vec3(grade.y,0.,0.),1.);
}"""
OVER = """#version 430
uniform sampler2D sticker;
uniform vec2 center,invSize,rot;
uniform float opacity;
out vec4 col;
void main(){
 vec2 d=gl_FragCoord.xy-center;
 vec2 uv=vec2(dot(d,rot),dot(d,vec2(-rot.y,rot.x)))*invSize+.5;
 if(any(lessThan(uv,vec2(0)))||any(greaterThanEqual(uv,vec2(1))))discard;
 vec4 s=texture(sticker,uv);
 float y=dot(s.rgb,vec3(.2126,.7152,.0722));
 col=vec4(y,(s.b-y)/1.8556,(s.r-y)/1.5748,s.a*opacity);
}"""
RING = """#version 430
uniform vec2 center,radii,rot,arc;
uniform float stroke;
uniform vec3 ink;
out vec4 col;
void main(){
 vec2 d=gl_FragCoord.xy-center;
 vec2 p=vec2(dot(d,rot),dot(d,vec2(-rot.y,rot.x)));
 vec2 v=p/radii;
 float dist=abs(length(v)-1.)/max(1e-7,length(v/radii)/max(length(v),1e-7));
 float sweep=mod(atan(v.y,v.x)-arc.x,6.28318531);
 if(sweep>arc.y){
    vec2 a=vec2(cos(arc.x),sin(arc.x))*radii;
    vec2 b=vec2(cos(arc.x+arc.y),sin(arc.x+arc.y))*radii;
    dist=min(length(p-a),length(p-b));
 }
 float y=dot(ink,vec3(.2126,.7152,.0722));
 float op=1.-smoothstep(stroke*.5-.7,stroke*.5+.7,dist);
 col=vec4(y,(ink.b-y)/1.8556,(ink.r-y)/1.5748,op);
}"""
PACK = """#version 430
layout(local_size_x=16,local_size_y=8) in;
layout(std430, binding=0) writeonly buffer Pixels{uint data[];};
uniform sampler2D picture;
uint pair(vec2 v){
 uvec2 n=uvec2(roundEven(v));
 return (n.x<<6u)|(n.y<<22u);
}
void main(){
 ivec2 p=ivec2(gl_GlobalInvocationID.xy),s=textureSize(picture,0);
 if(any(greaterThanEqual(p,s/2)))return;
 ivec2 o=p*2;
 vec3 a=texelFetch(picture,o,0).rgb,b=texelFetch(picture,o+ivec2(1,0),0).rgb;
 vec3 c=texelFetch(picture,o+ivec2(0,1),0).rgb,d=texelFetch(picture,o+ivec2(1,1),0).rgb;
 vec4 y=clamp(vec4(a.x,b.x,c.x,d.x),0.,1.)*876.+64.;
 int k=p.y*s.x+p.x;
 data[k]=pair(y.xy); data[k+s.x/2]=pair(y.zw);
 data[(s.x*s.y+p.y*s.x)/2+p.x]=pair(clamp((a+b+c+d).yz*.25,-.5,.5)*896.+512.);
}"""


def _frames(path,offset,count,rate,hardware=False):
    """Display the last frame on or before a timeline sample, including 60→30."""
    kwargs={}
    if hardware and os.environ.get('AICUT_VIDEO_ENCODER')!='cpu':
        try:
            from av.codec.hwaccel import HWAccel
            kwargs['hwaccel']=HWAccel('cuda',allow_software_fallback=True)
        except (ImportError,ValueError):pass
    try:handle=av.open(str(path),**kwargs)
    except (av.FFmpegError,RuntimeError):
        if not kwargs:raise
        handle=av.open(str(path))
    with handle as ctx:
        v=ctx.streams.video[0]
        v.thread_count=3
        fmt=v.codec_context.format
        deep=bool(fmt and any(c.bits>8 for c in fmt.components))
        base=v.start_time or 0
        if offset:ctx.seek(base+int(offset/rate/v.time_base),stream=v,backward=True)
        # Coarse container clocks (e.g. 1 ms Matroska) round CFR PTS.
        tolerance=min(Fraction(1,20),v.time_base*rate/2)
        stream=ctx.decode(v)
        head=next(stream,None)
        frame=None
        for n in range(offset,offset+count):
            while head is not None and (head.pts-base)*v.time_base*rate<=n+tolerance:
                frame=head
                head=next(stream,None)
            if frame is None:raise ValueError('无法读取原片入点')
            if head is None:
                duration=frame.duration*v.time_base if frame.duration else 1/(v.average_rate or rate)
                if n+tolerance >= ((frame.pts-base)*v.time_base+duration)*rate:
                    raise ValueError('原片时间戳缺口或视频过短')
            if head is not None and frame.duration and n>(frame.pts-base+frame.duration)*v.time_base*rate+tolerance:
                raise ValueError('原片时间戳缺口或视频过短')
            if deep and max(c.bits for c in frame.format.components)<=8:
                raise RuntimeError("原片解码精度意外降低")
            yield frame


def _source(spans,files,meta,rate):
    for src,offset,a,b,crop in spans:
        info=meta.get(src,{})
        if src is None:
            for n in range(a,b):yield n,None,(),info
        elif info.get('kind')=='image':
            array=_still(files[src])
            if array.dtype==np.float32:
                pixels=np.ascontiguousarray(np.rint(array[:,:,:3]*65535.),dtype=np.uint16)
                photo=av.VideoFrame.from_ndarray(pixels,format='rgb48le')
            else:
                photo=av.VideoFrame.from_ndarray(np.ascontiguousarray(array[:,:,:3]),format='rgb24')
            photo=photo.reformat(format='yuv420p10le',dst_colorspace='ITU709',dst_color_range=1)
            for n in range(a,b):yield n,photo,crop,info
        else:
            with closing(_frames(files[src],offset,b-a,rate,hardware=info.get('width',0)>=1920)) as pictures:
                for n,p in enumerate(pictures,a):
                    if p.colorspace not in (1,2) or p.color_range==2 or p.format.name not in ('yuv420p','yuv420p10le','nv12','p010le'):
                        if p.color_trc in (16,18) or p.color_primaries==9:raise ValueError('请先转换 HDR 原片')
                        p=p.reformat(format='yuv420p10le',src_colorspace='ITU601' if p.colorspace in (5,6) else 'ITU709',
                                     dst_colorspace='ITU709',dst_color_range=1)
                    yield n,p,crop,info


@contextmanager
def _ahead(stream):
    done=Event();q=Queue(maxsize=4)
    def offer(obj):
        while not done.is_set():
            try:q.put(obj,timeout=.15);return
            except Full:pass
    def work():
        try:
            for row in stream:
                if done.is_set():break
                offer(row)
        except Exception as e:offer(e)
        finally:stream.close();offer(None)
    def take():
        while True:
            x=q.get()
            if x is None:return
            if isinstance(x,Exception):raise x
            yield x
    t=Thread(target=work,daemon=True);t.start()
    try:yield take()
    finally:done.set();t.join(timeout=10)


def _still(path):
    # Pillow is used for EXIF as well as palette/transparency decoding.
    import cv2
    if path.suffix.lower() in ('.png','.tif','.tiff'):
        array=cv2.imdecode(np.fromfile(path,np.uint8),cv2.IMREAD_UNCHANGED)
        if array is not None and array.dtype==np.uint16:
            mode=cv2.COLOR_BGRA2RGBA if array.ndim==3 else cv2.COLOR_GRAY2RGBA
            if path.suffix.lower()=='.png':
                with Image.open(path) as im:
                    orientation=im.getexif().get(274,1)
                if orientation==2:array=array[:,::-1]
                elif orientation==3:array=array[::-1,::-1]
                elif orientation==4:array=array[::-1]
                elif orientation==5:array=array.swapaxes(0,1)
                elif orientation==6:array=np.rot90(array,3)
                elif orientation==7:array=array.swapaxes(0,1)[::-1,::-1]
                elif orientation==8:array=np.rot90(array,1)
            return cv2.cvtColor(array,mode).astype('f4')/65535.
    with Image.open(path) as im:
        return np.asarray(ImageOps.exif_transpose(im).convert('RGBA'))


class Stack:
    def __init__(self,ctx,size):
        import moderngl as gl
        self.gl,self.ctx,self.size=gl,ctx,size
        w,h=size
        self.color=ctx.texture(size,4,dtype='f4')
        self.target=ctx.framebuffer([self.color])
        self.out=ctx.buffer(reserve=w*h*3)
        self.pack=ctx.compute_shader(PACK)
        self.sticker=self.program(OVER)
        self.stroke=self.program(RING)
        self.planes=[];self.layout=None;self.programs={}
        self.bank={};self.stats=Counter();self.streams={}
        self.target.use()
        ctx.disable(gl.DEPTH_TEST)
        ctx.blend_func=gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA

    def program(self,frag):
        shader=self.ctx.program(vertex_shader=VERT,fragment_shader=frag)
        return shader,self.ctx.vertex_array(shader,[])

    def background(self,p,crop,info,grades):
        w,h=self.size;ctx=self.ctx
        ctx.scissor=None;ctx.disable(self.gl.BLEND)
        if p is None:self.target.clear(0,0,0,1);return
        key=p.format.name
        self.stats[key]+=1
        ten=key in ('yuv420p10le','p010le')
        split=len(p.planes)==3
        if key not in self.programs:
            chroma='float(texelFetch(uPlane,h,0).r),float(texelFetch(vPlane,h,0).r)' if split else 'vec2(texelFetch(uPlane,h,0).rg)'
            shader=BASE.replace('{T}','usampler2D' if ten else 'sampler2D').replace('CHROMA',chroma).replace('CONVERT',{'p010le':'(1./64.)','yuv420p10le':'1.'}.get(key,'1020.'))
            self.programs[key]=self.program(shader)
        prog,vao=self.programs[key]
        layout=(key,tuple((plane.line_size,plane.height) for plane in p.planes))
        if self.layout!=layout:
            for tex in self.planes:tex.release()
            self.layout=layout;self.planes=[]
            for i,plane in enumerate(p.planes):
                c=1 if split or i==0 else 2
                pitch=plane.line_size//((2 if ten else 1)*c)
                tex=ctx.texture((pitch,plane.height),c,dtype='u2' if ten else 'f1',alignment=1)
                tex.filter=(self.gl.NEAREST,self.gl.NEAREST)
                self.planes.append(tex)
        for i,tex in enumerate(self.planes):
            plane=p.planes[i]
            tex.write(memoryview(plane)[:plane.line_size*plane.height],alignment=1)
            tex.use(i)
            prog[['yPlane','uPlane','vPlane'][i]].value=i
        x,y,cw,ch=crop or (0,0,p.width,p.height)
        if x+cw>p.width or y+ch>p.height:raise ValueError('原片裁切越界')
        k=(min if info.get('fit')=='contain' else max)(w/cw,h/ch)
        prog['window'].value=x,y,cw,ch
        prog['imageSize'].value=p.width,p.height
        prog['scale'].value=w/(k*cw),h/(k*ch)
        f,s,c=1.,0.,1.
        for row in grades:
            a=(1+row['brightness'])*row['contrast']
            f*=a;s=s*a+.5*(1-row['contrast']);c*=a*row['saturation']
        prog['grade'].value=f,s,c
        vao.render(vertices=3)

    def put(self,token,load,pose=None,opacity=1):
        if opacity<=0:return
        if token not in self.bank:
            image,at=load()
            if image is None:return
            xh,xw=image.shape[:2]
            tex=self.ctx.texture((xw,xh),4,np.ascontiguousarray(image),dtype='f1' if image.dtype==np.uint8 else 'f4')
            tex.repeat_x=tex.repeat_y=False
            self.bank[token]=(tex,at)
        tex,at=self.bank[token]
        x,y,w,h,angle=pose or at
        if w<=0 or h<=0:return
        cs,sn=math.cos(math.radians(angle)),math.sin(math.radians(angle))
        rx=(abs(cs)*w+abs(sn)*h)/2+1
        ry=(abs(sn)*w+abs(cs)*h)/2+1
        l,t=max(0,int(x-rx)),max(0,int(y-ry))
        r,b=min(self.size[0],math.ceil(x+rx)),min(self.size[1],math.ceil(y+ry))
        if r<=l or b<=t:return
        self.ctx.scissor=(l,t,r-l,b-t)
        self.ctx.enable(self.gl.BLEND)
        prog,vao=self.sticker
        prog['center'].value=x,y
        prog['invSize'].value=1./w,1./h
        prog['rot'].value=cs,sn
        prog['opacity'].value=opacity
        tex.use(0);vao.render(vertices=3)

    def ring(self,row,n):
        from PIL import ImageColor
        a,b=row['arcs'][n-row['start']] if row.get('arcs') else (0,360)
        if b<=a:return
        x,y,w,h,angle=motion.shape(row,n)
        thick=max(1.,row['size'])
        prog,vao=self.stroke
        self.ctx.scissor=None
        self.ctx.enable(self.gl.BLEND)
        prog['center'].value=x,y
        prog['radii'].value=max(.5,(w-thick)/2),max(.5,(h-thick)/2)
        prog['arc'].value=math.radians(a),math.radians(b-a)
        prog['rot'].value=math.cos(math.radians(angle)),math.sin(math.radians(angle))
        prog['stroke'].value=thick
        prog['ink'].value=tuple(v/255 for v in ImageColor.getrgb(row['color']))
        vao.render(vertices=3)

    def release_unused(self,active):
        for token in list(self.bank):
            if token not in active:self.bank.pop(token)[0].release()

    def finish(self):
        w,h=self.size;ctx=self.ctx
        ctx.scissor=None;ctx.disable(self.gl.BLEND)
        self.color.use(0);self.out.bind_to_storage_buffer(0)
        self.pack.run((w+31)//32,(h+15)//16)
        ctx.memory_barrier()
        frame=av.VideoFrame(w,h,'p010le')
        for i,plane in enumerate(frame.planes):
            offset=0 if i==0 else w*h*2
            size=plane.height*w*2
            if plane.line_size==w*2:self.out.read_into(plane,size=size,offset=offset)
            else:
                data=np.frombuffer(self.out.read(size=size,offset=offset),np.uint16).reshape(plane.height,w)
                np.frombuffer(plane,np.uint16).reshape(plane.height,-1)[:,:w]=data
        return frame


def _title(size,row):
    from .layer_render import _draw
    image=Image.new('RGBA',size)
    _draw(image,row)
    bounds=image.getbbox()
    if not bounds:return None,None
    x,y,r,b=bounds
    return np.asarray(image.crop(bounds)),((x+r)*.5,(y+b)*.5,r-x,b-y,0)


def _video_sticker(stack,path,n,row):
    key=row['id']
    if key not in stack.streams:
        offset=row.get('offset',0)+n-row['start']
        stack.streams[key]=_frames(path,offset,row['end']-n,stack.rate)
    pic=next(stack.streams[key])
    matrix='ITU601' if pic.colorspace in (5,6) else 'ITU709'
    rgba=pic.to_ndarray(format='rgba64le',src_colorspace=matrix).astype('f4')/65535.
    if n+1==row['end']:stack.streams.pop(key).close()
    return rgba,None


def _paint(stack,row,frame,files,meta):
    kind=row['kind']
    key=row['id']
    if kind in ('caption','label'):
        stack.put(key,lambda:_title(stack.size,row))
    elif kind=='ring':
        stack.ring(row,frame)
    else:
        src=row.get('source')
        info=meta.get(src,{})
        if row.get('panel'):load=lambda:(np.asarray(motion.draw_panel(row['panel'])),None)
        elif info.get('kind')=='image':load=lambda:(_still(files[src]),None)
        else:
            key=(key,frame)
            load=lambda:_video_sticker(stack,files[src],frame,row)
        stack.put(key,load,motion.shape(row,frame),motion._alpha(row,frame))
    return key


def _writer(path,rate,size,depth,codec,frames):
    hardware=codec.endswith('_nvenc')
    with av.open(str(path),'w',options={'video_track_timescale':str(rate.numerator),
                     'movie_timescale':str(rate.numerator),'movflags':'+faststart'}) as out:
        s=out.add_stream(codec,rate=rate)
        s.width,s.height=size;s.time_base=1/rate
        cc=s.codec_context
        cc.gop_size=30;cc.max_b_frames=0
        cc.colorspace=cc.color_primaries=cc.color_trc=cc.color_range=1
        s.pix_fmt=('p010le' if hardware else 'yuv420p10le') if depth==10 else 'yuv420p'
        if depth==10:cc.codec_tag='hvc1'
        if hardware:
            cc.bit_rate=0
            s.options={'preset':'p5','rc':'vbr','cq':'13','b':'0',**({'profile':'main10'} if depth==10 else {})}
        else:
            cc.thread_count=4
            s.options={'preset':'fast','crf':'14',**({'x265-params':'log-level=error:pools=4'} if depth==10 else {})}
        out.start_encoding()
        n=0
        for frame in frames:
            if s.pix_fmt!='p010le':frame=frame.reformat(format=s.pix_fmt)
            frame.pts=n;frame.time_base=1/rate
            frame.colorspace=frame.color_range=1
            for packet in s.encode(frame):out.mux(packet)
            n+=1
        for packet in s.encode():out.mux(packet)
        return n


def composite(spans,rows,files,meta,size,rate,path,depth,codec,progress):
    """Draw every frame to the same float target. No CPU-composited bypass."""
    import moderngl
    from concurrent.futures import ThreadPoolExecutor
    target=moderngl.create_standalone_context(require=430)
    when=time.monotonic()
    renderer=target.info['GL_RENDERER']
    try:
        if any(x in renderer.lower() for x in ('swiftshader','llvmpipe','software','softpipe','gdi generic')):
            raise RuntimeError('没有硬件 OpenGL 上下文')
        stack=Stack(target,size);stack.rate=rate
        ranks={'overlay':0,'ring':1,'label':2,'caption':3}
        layers=sorted((r for r in rows if r['kind'] in ranks),key=lambda r:(ranks[r['kind']],r.get('z',0)))
        grading=[r for r in rows if r['kind']=='grade']
        first,last=spans[0][2],spans[-1][3]
        draws=Counter()
        q=Queue(3)
        def feed(frame):
            while not task.done():
                try:q.put(frame,timeout=.1);return
                except Full:pass
            task.result()
            raise RuntimeError('输出提前结束')
        with ThreadPoolExecutor(max_workers=1) as pool,_ahead(_source(spans,files,meta,rate)) as sequence:
            task=pool.submit(_writer,path,rate,size,depth,codec,iter(q.get,None))
            try:
                for n,p,crop,info in sequence:
                    grades=[g for g in grading if g['start']<=n<g['end']]
                    stack.background(p,crop,info,grades)
                    active=set()
                    for row in layers:
                        if row['start']<=n<row['end']:
                            active.add(_paint(stack,row,n,files,meta))
                            draws[row['kind']]+=1
                    stack.release_unused(active)
                    draws['grade']+=len(grades)
                    feed(stack.finish())
                    if (n-first)%20==0:progress(10+int(76*(n+1-first)/(last-first)))
            finally:
                if not task.done():feed(None)
            count=task.result()
        if count!=last-first:raise ValueError('GPU 合成帧数错误')
        if target.error!='GL_NO_ERROR':raise RuntimeError('GPU 合成状态异常')
        return dict(renderer=renderer,precision='RGBA32F → P010',frames=count,inputs=dict(stack.stats),
                    draws=dict(draws),seconds=round(time.monotonic()-when,3))
    finally:
        if 'stack' in locals():
            for stream in stack.streams.values():stream.close()
        target.release()
