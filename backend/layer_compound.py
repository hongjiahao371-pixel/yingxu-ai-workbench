"""0.53 • frame-indexed multi-input compositions. Source references live server-side.
Changes to the public transform are staged in a new cache and committed together.
"""
from pathlib import Path
import math
import numpy as np
import cv2 as cv
from PIL import Image,ImageOps
from contextlib import ExitStack
from .layer_origin import _check
from . import layer_origin, layer_compound16 as precision

def _get(x,j):
    return x[j] if isinstance(x,list) and x and isinstance(x[0],list) else x

def _quad(box):
    _check(isinstance(box,(list,tuple)) and len(box)==4 and all(type(n) in (int,float) and abs(n)<=64000 for n in box),'合成框超出范围')
    a,b,w,h=map(round,box)
    _check(1<=w<=16384 and 1<=h<=16384 and w*h<=50000000,'合成框宽高无效')
    return a,b,w,h

def validate(paths,r):
    _check(isinstance(r,dict) and r.get('version')==2)
    n=r['frames']
    _check(type(n)==int and 1<=n<=54000 and 0<len(paths)<=48 and 1<=len(r['layers'])<=64)
    _check(type(r['width'])==type(r['height'])==int,'画幅应为整数')
    _check(2<=r['width']<=8192 and 2<=r['height']<=8192 and r['width']*r['height']<=4096*2160)
    ranges=[]
    for l in r['layers']:
        a,b=l.get('start',0),l.get('end',n)
        _check(type(a)==type(b)==int and 0<=a<b<=n,'合成图层范围越界')
        if 'hold' in l:
            _check(a>0 and l['hold']==a-1)
            ranges.append((a,b))
        if 'src' in l:
            _check(type(l['src'])==int and 0<=l['src']<len(paths))
            ranges.append((a,b))
        if 'ids' in l:
            _check(len(l['ids'])==b-a and all(type(v)==int and 0<=v<100000000 for v in l['ids']),'源帧数不符')
        _check(l.get('fit','cover') in ('cover','contain','stretch'))
        _check(0<=l.get('blur',0)<=250)
    end=0
    for a,b in sorted(ranges):
        _check(a<=end,'合成中缺少原始媒体')
        end=max(end,b)
    _check(end==n,'素材未覆盖整段')
    return n

class Source:
    def __init__(self,path,stack):
        self.last=-1
        self.frame=None
        self.still=Path(path).suffix.lower() in ('.jpg','.jpeg','.png','.webp','.bmp','.tiff')
        if self.still:
            with Image.open(path) as im:
                im=ImageOps.exif_transpose(im)
                alpha='A' in im.getbands() or 'transparency' in im.info
                self.frame=cv.cvtColor(np.asarray(im.convert('RGBA' if alpha else 'RGB')),cv.COLOR_RGBA2BGRA if alpha else cv.COLOR_RGB2BGR)
        else:
            self.v=cv.VideoCapture(str(path),cv.CAP_FFMPEG,[cv.CAP_PROP_N_THREADS,3]) if hasattr(cv,'CAP_PROP_N_THREADS') else cv.VideoCapture(str(path))
            stack.callback(self.v.release)
            _check(self.v.isOpened(),'无法解码合成原片')
    def read(self,n):
        if self.still:return self.frame
        if n==self.last:return self.frame
        if n<self.last or n-self.last>40:
            _check(self.v.set(cv.CAP_PROP_POS_FRAMES,n),'合成原片定位失败')
            self.last=n-1
        while self.last<n:
            _check(self.v.grab(),'合成原片长度不足')
            self.last+=1
        ok,im=self.v.retrieve()
        _check(ok and abs(self.v.get(cv.CAP_PROP_POS_FRAMES)-n-1)<.51,'合成源帧解码异常')
        self.frame=im
        return im

def _fit(im,w,h,fit):
    ih,iw=im.shape[:2]
    if iw==w and ih==h:return im
    if fit=='cover':
        ratio=min(iw/w,ih/h)
        x,y=round((iw-w*ratio)/2),round((ih-h*ratio)/2)
        im=im[y:y+max(1,round(h*ratio)),x:x+max(1,round(w*ratio))]
    if fit=='contain':
        c=min(w/iw,h/ih)
        nw,nh=max(1,round(iw*c)),max(1,round(ih*c))
        a=np.zeros((h,w,im.shape[2]),im.dtype)
        x,y=(w-nw)//2,(h-nh)//2
        a[y:y+nh,x:x+nw]=cv.resize(im,(nw,nh))
        return a
    return cv.resize(im,(w,h),interpolation=cv.INTER_AREA if im.shape[1]>w else cv.INTER_LINEAR)

def _blur(im,s):
    if s<=0:return im
    h,w=im.shape[:2]
    scale=max(1,s/4)
    down=cv.resize(im,(max(1,round(w/scale)),max(1,round(h/scale))),interpolation=cv.INTER_AREA)
    return cv.resize(cv.GaussianBlur(down,(0,0),s/scale),(w,h))

def _paint(canvas,img,l,j,edit):
    H,W=canvas.shape[:2]
    x,y,w,h=_quad(_get(l.get('box',[0,0,W,H]),j))
    k=edit.get('zoom',1)
    x+=round(edit.get('dx',0)+(1-k)*w/2)
    y+=round(edit.get('dy',0)+(1-k)*h/2)
    x,y,w,h=_quad((x,y,w*k,h*k))
    a,b,c,d=max(0,x),max(0,y),min(W,x+w),min(H,y+h)
    if c<=a or d<=b:return
    region=canvas[b:d,a:c]
    alpha=l.get('opacity',1)
    alpha=(alpha[j] if isinstance(alpha,list) else alpha)*edit.get('opacity',1)
    if alpha<=0:return
    if 'mask' in l:
        s=max(1,min(256,l.get('strength',40)))
        src=_blur(region,s) if l['mask']=='blur' else cv.resize(cv.resize(region,(max(1,round((c-a)/s)),max(1,round((d-b)/s))),interpolation=cv.INTER_AREA),(c-a,d-b),interpolation=cv.INTER_NEAREST)
    elif 'color' in l:
        src=np.empty_like(region)
        src[:]=np.asarray(list(bytes.fromhex(l['color'].lstrip('#')))[::-1])*(257 if canvas.dtype==np.uint16 else 1)
    elif img.ndim==3 and img.shape[2]==4 and canvas.dtype==np.uint16:
        src=_fit(_blur(precision.premultiply(img),l.get('blur',0)),w,h,l.get('fit','cover'))[b-y:d-y,a-x:c-x]
        opacity=src[:,:,3:4]*(alpha/65535.)
        region[:]=np.rint(np.clip(src[:,:,:3]*alpha+region*(1-opacity),0,65535))
        return
    else:
        src=_fit(_blur(img,l.get('blur',0)),w,h,l.get('fit','cover'))[b-y:d-y,a-x:c-x]
    if src.shape[2]==4:
        plane=src[:,:,3:4].astype('f')*(alpha/np.iinfo(src.dtype).max)
        region[:]=src[:,:,:3]*plane+region*(1-plane)
    elif alpha>=1:region[:]=src
    else:cv.addWeighted(src,alpha,region,1-alpha,0,dst=region)

def frames(paths,recipe,only=None,*,high=False,gpu=False):
    n=validate(paths,recipe)
    W,H=recipe['width'],recipe['height']
    with ExitStack() as stack:
        inputs={};cache={}
        for f in range(n) if only is None else only:
            _check(0<=f<n)
            dst=np.zeros((H,W,3),np.uint16 if high else np.uint8)
            for i,l in enumerate(recipe['layers']):
                start=l.get('start',0)
                if not start<=f<l.get('end',n):continue
                j=f-start
                edit=l.get('edit',{})
                if 'hold' in l:
                    if l['hold'] not in cache:
                        partial=dict(recipe)
                        partial.pop('grade',None)
                        cache[l['hold']]=next(frames(paths,partial,[l['hold']],high=high,gpu=gpu))
                    dst=cache[l['hold']].copy()
                    continue
                if l.get('linen') or 'print' in l or 'decorate' in l:
                    from . import layer_print
                    if l.get('linen'):
                        dst=layer_print.linen(high=high)
                        continue
                    if 'decorate' in l:
                        layer_print.decorate(dst,l['decorate'][j]);continue
                if 'diagram' in l:
                    from . import layer_diagram
                    layer_diagram.draw(dst,l['diagram'],j,cache,paths,stack)
                    continue
                im=None
                if 'src' in l:
                    if 'subrecipe' in l:
                        if i not in inputs or inputs[i][1]>j:
                            cfg=l['subrecipe']
                            layer_origin.validate(cfg)
                            run=precision.depth.frames(paths[l['src']],cfg,gpu) if high else layer_origin._frames(paths[l['src']],cfg)
                            stack.callback(run.close)
                            inputs[i]=[run,-1,None]
                        src=inputs[i]
                        while src[1]<j:
                            src[2]=next(src[0]);src[1]+=1
                        im=src[2]
                    else:
                        if i not in inputs:
                            path=paths[l['src']]
                            inputs[i]=precision.Source(path,stack,gpu) if high else Source(path,stack)
                        im=inputs[i].read(l['ids'][j] if 'ids' in l else 0)
                    if 'device' in l:
                        from . import layer_print
                        layer_print.device(dst,im,l['device'][j],edit)
                        continue
                    if 'screen' in l:
                        from . import layer_screen
                        im=layer_screen.process(im,l['screen'],j)
                    if 'matrices' in l:
                        m=np.float64(_get(l['matrices'],j))
                        rgba=high and im.shape[2]==4
                        if rgba:im=precision.premultiply(im)
                        im=cv.warpAffine(im,m.reshape(2,3),(W,H),borderMode=cv.BORDER_REPLICATE)
                        if rgba:im=precision.straight(im)
                    if 'crop' in l:
                        x,y,w,h=_quad(_get(l['crop'],j))
                        _check(0<=x<im.shape[1] and 0<=y<im.shape[0])
                        im=im[y:y+h,x:x+w]
                    if 'curves' in l:
                        im=precision.curves(im,l['curves'])
                    if 'color_matrix' in l:im=precision.transform(im,l['color_matrix'])
                    if 'print' in l:
                        p=dict(l['print'][j])
                        for k,t in [('cx','dx'),('cy','dy')]:
                            if k in p:p[k]+=edit.get(t,0)
                        if 'z' in p:p['z']*=edit.get('zoom',1)
                        weight=edit.get('opacity',1)
                        if weight:
                            dst2=dst if weight==1 else dst.copy()
                            layer_print.stamp(dst2,im,p)
                            if weight!=1:cv.addWeighted(dst2,weight,dst,1-weight,0,dst=dst)
                        continue
                _paint(dst,im,l,j,edit)
            yield precision.transform(dst,recipe["grade"]) if "grade" in recipe else dst

def rebuild(paths,recipe,destination,progress=None,processor=None):
    n=validate(paths,recipe)
    return layer_origin.rebuild(paths,dict(recipe,ids=range(n)),destination,progress,processor)
