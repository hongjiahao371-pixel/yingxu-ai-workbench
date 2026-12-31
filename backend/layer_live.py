"""Local moving subjects and neutral streams. Frame numbers refer to the plate
before the new grade; this is always downstream of the built-in privacy layers.
"""
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import threading
import zipfile
from pathlib import Path

import av
import cv2 as cv
import numpy as np
from . import core, layer_rebuild as rb, layer_color_flow as flow
from .layer_origin import _check

_guard=threading.Lock()


def folder(pid,row):
    return core.project_dir(pid)/'layers'/row['directory']


def _token_ok(s):
    return isinstance(s,str) and re.fullmatch('[0-9a-f]{16,64}',s) is not None


def _identity(spec):
    return hashlib.sha256(json.dumps([spec.get('source'),spec.get('recipe'),
        [s.get('bytes') for s in [spec.get('master',{}),*spec.get('extra',[])]]],
        ensure_ascii=False,sort_keys=True).encode('utf8')).hexdigest()


def _root(pid):
    return core.project_dir(pid)/'layers'/'color55'


def serve(pid,key):
    _check(isinstance(key,str) and re.fullmatch(r'(subject|neutral|small)-[0-9a-f]{16,64}',key),'调色文件编号无效')
    root=_root(pid).resolve()
    path=(root/(key+'.mp4')).resolve()
    _check(path.parent==root and path.is_file() and not root.is_symlink(),'需要重建调色预览')
    return path


def validate_points(points,allow_empty=False):
    _check(isinstance(points,list) and (allow_empty or points) and len(points)<=24 and
        all(isinstance(p,list) and len(p)==2 and all(type(v) in (float,int) and 0<=v<=1 for v in p) for p in points),
        '主体点需位于画面内，每类最多 24 个')
    return [list(p) for p in points]


def validate_subject(s):
    fields={'token','url','offset','fps','width','height','frames','points','negative','feather'}
    _check(type(s)==dict and set(s)==fields and _token_ok(s.get('token')),'无效主体引用')
    _check(all(type(s[k])==int and 0<s[k]<=limit for k,limit in [('width',8192),('height',8192),('frames',900)])
           and s['width']*s['height']<=4096*2160 and type(s['offset'])==int and 0<=s['offset']<=100000000
           and type(s['fps']) in (float,int) and 1<=s['fps']<=240 and type(s['feather'])in (int,float)
           and 0<=s['feather']<=32,'主体范围错误')
    _check(type(s['url'])==str and re.fullmatch('/api/projects/[a-zA-Z0-9_-]+/layers/files/color55/subject-'+s['token'],s['url']),'无效主体预览')
    validate_points(s['points']);validate_points(s['negative'],True)
    return json.loads(json.dumps(s))


def bind(pid,spec,cfg):
    """A matte is not a path, and cannot be transplanted to a different source."""
    refs={}
    for m in cfg.get('masks',[]):
        if 'subject' not in m:continue
        s=validate_subject(m['subject'])
        token=s['token']
        root=_root(pid)
        path=root/(token+'.json')
        z=root/(token+'.zip')
        _check(path.is_file() and z.is_file() and not z.is_symlink() and not path.is_symlink(),'主体数据缺失，请重新选择主体')
        data=json.loads(path.read_text('utf8'))
        _check(data.get('source')==_identity(spec) and data['subject']==s,'画面来源或主体已变化，请重新分割')
        serve(pid,'subject-'+token)
        refs[token]=z
    def read(s,n):
        index=n-s['offset']
        if not 0<=index<s['frames']:return np.zeros((s['height'],s['width']),np.uint8)
        with zipfile.ZipFile(refs[s['token']]) as z:
            raw=z.read('%05d.png'%index)
        alpha=cv.imdecode(np.frombuffer(raw,np.uint8),cv.IMREAD_GRAYSCALE)
        _check(alpha is not None and alpha.shape==(s['height'],s['width']),'主体解码失败')
        return alpha
    return read


def _checked_movie(path,frames,fps):
    with av.open(str(path)) as h:
        v=h.streams.video[0]
        _check(v.frames==frames and abs(float(v.average_rate)-fps)<.002 and not h.streams.audio,'预览时长与镜头不符')
        return v.width,v.height


def store(pid,spec,images,offset,fps,points,negative,feather):
    from .layer_render import _rate
    from .layer_origin import _check
    root=_root(pid);root.mkdir(exist_ok=True,parents=True)
    token=core.uid()
    with tempfile.TemporaryDirectory(dir=root,prefix='mask-') as td:
        temp=Path(td)
        count=0
        with zipfile.ZipFile(temp/'mask.zip','x',compression=zipfile.ZIP_STORED) as pack:
            for j,img in enumerate(images):
                _check(j<900 and img is not None and img.ndim==2 and img.dtype==np.uint8,'主体画面无效')
                if j==0:shape=img.shape
                _check(img.shape==shape,'主体尺寸发生变化')
                name='%05d.png'%j
                ok,buf=cv.imencode('.png',img,[cv.IMWRITE_PNG_COMPRESSION,2]);_check(ok)
                pack.writestr(name,buf.tobytes())
                # Export and CPU grading use the lossless native PNGs. The browser
                # uses a separate luminance movie with the same frame indices.
                sample=img
                h,w=shape
                if max(h,w)>1280 or w%2 or h%2:
                    scale=min(1.,1280/max(h,w))
                    size=tuple(max(2,2*round(v*scale/2)) for v in (w,h))
                    sample=cv.resize(img,size,interpolation=cv.INTER_AREA)
                    ok,buf=cv.imencode('.png',sample,[cv.IMWRITE_PNG_COMPRESSION,1]);_check(ok)
                (temp/name).write_bytes(buf.tobytes())
                count+=1
        _check(count>0,'没有主体画面')
        movie=temp/'mask.mp4'
        subprocess.run(['ffmpeg','-nostdin','-v','error','-threads','2','-framerate',str(_rate(fps)),
            '-i',str(temp/'%05d.png'),'-an','-threads','4','-c:v','libx264','-preset','veryfast','-crf','10',
            '-g','6','-bf','0','-pix_fmt','yuv420p','-movflags','+faststart','-video_track_timescale',str(_rate(fps).numerator),
            str(movie)],capture_output=True,check=True,timeout=360)
        preview=_checked_movie(movie,count,fps)
        _check(preview==sample.shape[::-1],'主体预览分辨率发生变化')
        h,w=shape
        subject=validate_subject(dict(token=token,url=f'/api/projects/{pid}/layers/files/color55/subject-{token}',
            offset=offset,fps=fps,width=w,height=h,frames=count,points=points,negative=negative,feather=feather))
        metadata=temp/'mask.json'
        metadata.write_text(json.dumps(dict(source=_identity(spec),subject=subject)),'utf8')
        (temp/'mask.zip').rename(root/(token+'.zip'))
        movie.rename(root/('subject-'+token+'.mp4'))
        metadata.rename(root/(token+'.json'))
    return subject


def _small(src,dst,fps,count):
    from .layer_native import proxy
    proxy(src,dst,fps)
    return _checked_movie(dst,count,fps)


def neutral(pid,row,item,spec,quality):
    """Generate once from neutral source. Never export a treatment onto itself."""
    source=item['source']
    meta=row['doc']['media'][source]
    fps=row['doc']['fps']
    token=_identity(spec)[:32]
    root=_root(pid);root.mkdir(parents=True,exist_ok=True)
    proxy=quality=='proxy'
    path=root/('neutral-'+token+'.mp4')
    light=root/('small-'+token+'.mp4')
    from . import layer_native,layer_store
    ref=row['files'][source]
    if not spec.get('color') and meta['kind']=='video' and not meta.get('forceProxy') and abs(meta.get('fps',fps)-fps)<.002 and (not proxy or meta.get('proxyUrl')):
        name=('px-' if proxy else '')+source
        video=layer_store.media_file(pid,row['directory'],name)
        w,h=_checked_movie_noaudiooptional(video,meta['frames'],fps)
        return video,meta['proxyUrl' if proxy else 'url'],w,h
    with _guard:
        if not path.exists() and not (proxy and light.exists()):
            from . import layer_compound,layer_origin
            _check(meta['frames']<=54000,'调色台暂不支持此长度的源视频')
            r=rb.unpack(spec['recipe'])
            original=rb._check_all(pid,row,spec)
            with tempfile.TemporaryDirectory(dir=root) as td:
                out=Path(td)/'neutral.mp4'
                if spec.get('depth')==10 or spec.get('parts'):
                    from . import layer_depth
                    layer_depth.rebuild(original,r,Path(td)/'ten.mp4',preview=out)
                else:layer_origin.rebuild(original,r,out)
                _checked_movie(out,meta['frames'],fps)
                out.replace(path)
        if proxy:
            if not light.exists():_small(path,light,fps,meta['frames'])
            path=light
    w,h=_checked_movie(path,meta['frames'],fps)
    return path,f'/api/projects/{pid}/layers/files/color55/{path.stem}',w,h


def _checked_movie_noaudiooptional(path,frames,fps):
    with av.open(str(path)) as h:
        v=h.streams.video[0]
        _check(abs(float(v.average_rate)-fps)<.002 and v.frames in (0,frames),'调色播放帧率或帧数不符')
        return v.width,v.height


def live(pid,row,body):
    item=flow.lookup(row,body.get('id'))
    spec=flow.base(pid,row,item)
    fps=row['doc']['fps']
    if body['action']=='colorLive':
        _check(set(body)=={'action','version','id','quality'} and body['quality'] in ('proxy','raw'),'选择调色预览清晰度')
        _,url,w,h=neutral(pid,row,item,spec,body['quality'])
        return dict(url=url,width=w,height=h,offset=item['offset'],fps=fps,version=body['version'])
    from . import layer_subject
    _check(not item['locked'] and set(body)<={'action','version','frame','points','negative','feather','id','refine'},'请选择未锁定的主镜头')
    frame=body.get('frame')
    count=item['end']-item['start']
    _check(type(frame)==int and item['start']<=frame<item['end'] and count<=900,'请选择不超过900帧的镜头')
    first=item['offset']
    anchor=frame-item['start']
    points=validate_points(body.get('points'))
    neg=validate_points(body.get('negative',[]),True)
    feather=body.get('feather',3)
    _check(type(feather) in (float,int) and 0<=feather<=32,'主体羽化超出范围')
    old=body.get('refine')
    lo,hi=0,count-1
    if old is not None:
        previous=bind(pid,spec,{'masks':[{'subject':old}]})
        _check(old['offset']<=first and first+count<=old['offset']+old['frames'],'原蒙版没有覆盖该镜头，请重新分割')
        lo,hi=max(0,anchor-12),min(count-1,anchor+12)
    # Work from the actual neutral plate, never from a cached 720p look.
    # Store only lossless motion guides for reverse propagation. A second
    # sequential read supplies the original pixels to the native matte solver.
    path,_,width,height=neutral(pid,row,item,spec,'raw')
    _check(width*height<=4096*2160 and max(width,height)<=8192,
           '主体分割支持最高 4096 × 2160 的画面')
    from .layer_subject_native import frames as native_frames, refine
    native_anchor=None
    with tempfile.TemporaryDirectory(dir=_root(pid),prefix='track-') as td:
        temp=Path(td)
        for n,img in enumerate(native_frames(path,first+lo,first+hi+1,fps),lo):
            small=layer_subject._working(img)
            if n==anchor:native_anchor=img
            ok,buf=cv.imencode('.png',small,[cv.IMWRITE_PNG_COMPRESSION,1])
            _check(ok,'无法保存运动参考帧')
            (temp/f'plate-{n}.png').write_bytes(buf.tobytes())
        del img
        def load(n):
            return cv.imdecode(np.frombuffer((temp/f'plate-{n}.png').read_bytes(),np.uint8),cv.IMREAD_COLOR)
        center=load(anchor)
        tracker=layer_subject.Tracker(center,points,neg,feather,guide=native_anchor)
        del native_anchor
        initial=tracker.alpha.copy()
        conf=[]
        def save(n,alpha,score=None):
            conf.append([n,round(float(tracker.confidence if score is None else score),4)])
            (temp/f'{n}.png').write_bytes(cv.imencode('.png',alpha,[cv.IMWRITE_PNG_COMPRESSION,1])[1].tobytes())
        save(anchor,initial)
        if old is not None:
            prior_size=old['width'],old['height']
            _check(prior_size in ((width,height),initial.shape[::-1]) or
                   (max(prior_size)<=1280 and abs(prior_size[0]*height-prior_size[1]*width)<=2*max(width,height)),
                   '主体分辨率已变化，请重新分割')
            def earlier(n):
                matte=previous(old,first+n)
                if matte.shape==initial.shape:return matte
                return cv.resize(matte,initial.shape[::-1],interpolation=cv.INTER_AREA)
            for a,b in ((lo,anchor),(anchor,hi)):
                if a==b:continue
                left=initial if a==anchor else earlier(a)
                right=initial if b==anchor else earlier(b)
                images=[load(j) for j in range(a,b+1)]
                if left.max()<=127 or right.max()<=127:
                    # An invisible endpoint must not revive a previously hidden subject.
                    for j in range(a,b+1):
                        if j==anchor:continue
                        u=abs(j-anchor)/(b-a)
                        save(j,cv.addWeighted(initial,1-u,earlier(j),u,0),0.)
                    continue
                for i,alpha,score in layer_subject.interpolate(images,left,right,feather):
                    if i+a!=anchor:
                        save(i+a,alpha,score)
        else:
            backward=tracker.fork() if anchor else None
            for step in (1,-1):
                if step<0 and anchor:tracker=backward
                for n in range(anchor+step,count if step>0 else -1,step):
                    save(n,tracker.step(load(n)))
        def images():
            nonlocal initial
            needs_detail=(width,height)!=initial.shape[::-1]
            decoder=native_frames(path,first+lo,first+hi+1,fps) if needs_detail else None
            try:
                for n in range(count):
                    raw=next(decoder) if decoder and lo<=n<=hi else None
                    if old is not None and n!=anchor and (n<=lo or n>=hi):
                        # Enforce byte-for-byte stability beyond correction
                        # endpoints for native mattes, including on occlusion.
                        matte=previous(old,first+n)
                        if matte.shape!=(height,width):matte=cv.resize(matte,(width,height))
                    else:
                        coarse=cv.imdecode(np.frombuffer((temp/f'{n}.png').read_bytes(),np.uint8),0)
                        matte=refine(raw,coarse,feather) if raw is not None else coarse
                    if n==anchor:initial=matte
                    yield matte
            finally:
                if decoder is not None:decoder.close()
        subject=store(pid,spec,images(),first,fps,points,neg,feather)
    return dict(subject=subject,matte=flow._jpeg(initial),frame=frame,version=body['version'],
                uncertain=sorted({n+item['start']for n,x in conf if x<.48}))
