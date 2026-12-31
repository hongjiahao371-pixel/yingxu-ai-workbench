"""Independent procedural paper, moving prints and editorial vector overlays.

All positions are local to the 3840 x 2160 composite canvas. Nothing reads
the surrounding film or any final raster; inputs are decoded by layer_compound.
"""
from functools import lru_cache
from pathlib import Path

import cv2 as cv
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from .layer_compound16 import vector

W,H=3840,2160
@lru_cache(maxsize=2)
def _cloth(high=False):
    # Dark linen album. The soft diagonal light is fixed relative to the page.
    rng=np.random.default_rng(1873)
    y,x=np.mgrid[0:H,0:W].astype('float32')
    u=x*.987+y*.159
    v=y*.987-x*.159
    low=cv.resize(rng.normal(0,2.8,(53,94)).astype('f'),(W,H),interpolation=cv.INTER_CUBIC)
    flecks=rng.normal(0,3.5,(H,W)).astype('f')
    weave=(2.45*np.sin(.95*u+.09*low)+2.55*np.sin(1.05*v+.08*low)+
            2.9*np.sin(.49*u+.05*low)*np.cos(.53*v+.11*low))
    # Window light with a broad penumbra, applied to textured fibres.
    sun=cv.resize(rng.normal(0,3.25,(12,20)).astype('f'),(W,H),interpolation=cv.INTER_CUBIC)
    sun+=8.0*np.tanh((1950.-x-1.05*y)/260.)-6.0*np.tanh((2550.-x-1.05*y)/240.)
    sun+=14*np.tanh((3660.-x-y*.77)/250.)
    sun-=15*np.exp(-np.square((x+.92*y-820.)/168.))
    # subtle binding shadow at the far left edge, soft edge falloff
    sun-=13.5*np.exp(-np.square((x+.027*y-154.)/33.))
    sun+=5.3*np.exp(-np.square((x+.027*y-193.)/21.))
    lum=(low+weave+flecks+sun)-19*((x-1770)/2230)**2-15*((y-920)/1320)**2
    tone=np.clip(lum[...,None]*np.array([.78,.82,.90],dtype='f')+np.array([65,67,49],dtype='f'),0,255)
    return np.rint(tone*257).astype(np.uint16) if high else tone.astype(np.uint8)

def linen(high=False):
    """Allocate a private canvas. The static texture is shared read-only."""
    return _cloth(high).copy()


def stamp(dst, img, params):
    """Transform a photo/video with a paper margin and soft contact shadow."""
    x,y,angle,z,lift=[float(params.get(k,d)) for k,d in
                      (("cx",1920),("cy",1080),("angle",0),("z",1),("lift",0))]
    opacity=min(1.,max(0.,float(params.get('opacity',1))))
    if not 0<z<=10 or not 0<=lift<=1:raise ValueError("相纸缩放或离面高度异常")
    sw,sh=map(int,params['size'])
    if not 2<=sw<=4096 or not 2<=sh<=4096:raise ValueError('相纸尺寸越界')
    up,down,left,right=map(int,params.get('paper',[32,44,32,32]))
    if not all(0<=n<=300 for n in (up,down,left,right)):raise ValueError('相纸留白越界')
    high=dst.dtype==np.uint16
    unit=257 if high else 1
    style=params.get('style','portrait')
    if style=='video':
        img=cv.addWeighted(img,1.34,cv.GaussianBlur(img,(0,0),1.1),-.34,0)
    interpolation={'video':cv.INTER_CUBIC,'archive':cv.INTER_LANCZOS4}.get(style,cv.INTER_AREA)
    photo=cv.resize(img,(sw,sh),interpolation=interpolation)
    if style=='archive':
        photo=cv.addWeighted(photo,1.15,cv.GaussianBlur(photo,(0,0),1.25),-.17,3*unit)
    color=(236,245,248) if style=='archive' else (233,245,249)
    pic=cv.copyMakeBorder(photo,up,down,left,right,cv.BORDER_CONSTANT,value=tuple(c*unit for c in color))
    if style=='archive':
        # Soft, continuous exposure gradient across the print.
        yy,xx=np.ogrid[:pic.shape[0],:pic.shape[1]]
        shade=(np.minimum((yy-500)*.003,0)-np.maximum(0,xx-800)*.006).astype(np.float32)
        if high:
            for channel in range(3):
                pic[:,:,channel]=cv.add(pic[:,:,channel],shade*unit,dtype=cv.CV_16U)
        else:
            pic=np.clip(pic.astype('int16')+shade[:,:,None].round().astype(np.int16),0,255).astype('uint8')
    h,w=pic.shape[:2]
    # Axis-aligned crop around one print, including shadow.
    tw=round(z*(w+abs(h*angle/54)))+220
    th=round(z*(h+abs(w*angle/54)))+240
    l=max(0,int(x-tw*.5))
    r=min(W,int(x+tw*.5))
    u=max(0,int(y-th*.5))
    b=min(H,int(y+th*.5))
    if l>=r or u>=b:return
    T=cv.getRotationMatrix2D((w/2,h/2),angle,z)
    T[:,2]+=np.array([x-l-w/2,y-u-h/2])
    quad=np.array([[0,0],[w,0],[w,h],[0,h]],dtype='f')
    transformed=cv.transform(quad[None],T)[0]
    crop=dst[u:b,l:r]
    for dx,dy,sigma,amt in [(17+20*lift,23+30*lift,27+50*lift,.41),(4,9,8,.27*(1-lift))]:
        if amt<.005:continue
        s=5
        mat=np.zeros(((b-u+s-1)//s,(r-l+s-1)//s),dtype='uint8')
        ptr=np.rint((transformed+[dx,dy])/s*16).astype('int32')
        cv.fillConvexPoly(mat,ptr,(255 if high else int(255*amt*opacity)),lineType=cv.LINE_AA,shift=4)
        if high:mat=mat.astype(np.float32)*(amt*opacity/255.)
        mat=cv.GaussianBlur(mat,(0,0),sigma/s)
        a=cv.resize(mat,(r-l,b-u))
        mask=cv.cvtColor(a,cv.COLOR_GRAY2BGR)
        if high:cv.multiply(crop,1-mask,crop,dtype=cv.CV_16U)
        else:cv.subtract(crop,cv.multiply(crop,mask,scale=1/255),dst=crop)
    # Interpolation is performed on the intact print to avoid moving edge halos.
    if lift>0.05:pic=cv.GaussianBlur(pic,(0,0),max(.3,3.6*lift))
    p=cv.warpAffine(pic,T,(r-l,b-u),flags=cv.INTER_CUBIC,borderMode=cv.BORDER_REPLICATE)
    a=np.zeros((b-u,r-l),np.uint8)
    ptr=np.rint(transformed*16).astype('int32')
    cv.fillConvexPoly(a,ptr,(255 if high else round(255*opacity)),lineType=cv.LINE_AA,shift=4)
    if high:
        for i in range(0,len(crop),128):
            part=slice(i,i+128)
            mask=a[part,:,None].astype(np.float32)*(opacity/255.)
            crop[part]=np.rint(crop[part]*(1-mask)+p[part]*mask)
    else:
        mask=cv.cvtColor(a,cv.COLOR_GRAY2BGR)
        cv.add(cv.multiply(crop,cv.bitwise_not(mask),scale=1/255),cv.multiply(p,mask,scale=1/255),dst=crop)


gold=(85,228,255);mint=(215,243,117);white=(244,254,255);ink=(34,35,21);black=(17,16,11)
fontdir=Path.home()/'AppData/Local/Microsoft/Windows/Fonts'
@lru_cache(18)
def font(n,which):
    if n<1 or n>480:raise ValueError("文字尺寸越界")
    family=['SourceHanSansCN-Heavy.otf','SourceHanSansCN-Bold.otf','10 鸿雷板书简体-Regular.ttf','Alibaba-PuHuiTi-H.ttf'][which]
    for name in (fontdir/family, family, "msyhbd.ttc", "simhei.ttf", "DejaVuSans.ttf"):
        try:return ImageFont.truetype(str(name),n)
        except OSError:continue
    raise ValueError("找不到可用的合成文字字体")

@lru_cache(32)
def sprite(t,n,col,which,edge):
 f=font(n,which);sz=f.getbbox(t,stroke_width=edge);w=sz[2]-sz[0]+20;h=sz[3]-sz[1]+20
 pic=Image.new('RGBA',(w,h));d=ImageDraw.Draw(pic)
 d.text((10-sz[0],10-sz[1]),t,font=f,fill=tuple(col[::-1])+(255,),stroke_width=edge,stroke_fill=(12,23,25,255))
 return cv.cvtColor(np.asarray(pic),cv.COLOR_RGBA2BGRA)
def _sprite(im,pic,x,y,alpha=1,scale=1,anchor=.5):
 if alpha<=0 or scale<.01:return
 if im.dtype==np.uint16 and pic.dtype==np.uint8:pic=pic.astype(np.uint16)*257
 if abs(scale-1)>.005:pic=cv.resize(pic,None,fx=scale,fy=scale)
 h,w=pic.shape[:2];x=round(x-w*anchor);y=round(y-h*.5)
 x1,y1=max(x,0),max(y,0);x2,y2=min(im.shape[1],x+w),min(im.shape[0],y+h)
 if x2<=x1 or y2<=y1:return
 p=pic[y1-y:y2-y,x1-x:x2-x];roi=im[y1:y2,x1:x2]
 a=p[:,:,3:].astype(np.float32)*(alpha/np.iinfo(pic.dtype).max)
 roi[:]=np.rint(p[:,:,:3]*a+roi*(1-a))
def label(im,t,x,y,n=128,c=white,style=0,e=7,m=1,scale=1,anchor=.5):_sprite(im,sprite(t,n,c,style,e),x,y,m,scale,anchor)
def bracket(im,rect,prog=1,col=mint,L=108,w=13):
 if prog<=0:return
 x,y,b,h=map(round,rect);l=int(prog*L)
 for px,u in ((x,1),(x+b,-1)):
  for py,v in ((y,1),(y+h,-1)):
   pts=np.int32([(px+l*u,py),(px,py),(px,py+l*v)])
   for c,size in [(ink,w+7),(col,w)]:vector(im,'path',pts,c,size)

def decorate(dst,params):
    """Overlay a vector title, corner reticle or floating accent."""
    for q in params.get('items',[]):
        kind=q['kind']
        if kind=='text':
            if len(q['text'])>64:raise ValueError('图注过长')
            label(dst,q['text'],q['x'],q['y'],int(q['size']),tuple(q['bgr']),q.get('font',0),q.get('stroke',7),q.get('opacity',1),q.get('scale',1))
        elif kind=='corners':
            bracket(dst,q['rect'],q.get('progress',1),tuple(q.get('bgr',mint)),q.get('arm',83),q.get('width',12))
        elif kind=='line':
            a,b=tuple(q['from']),tuple(q['to'])
            w=int(q['width'])
            vector(dst,'line',(a,b),tuple(q['bgr']),w)
            vector(dst,'circle',(a,w//2),tuple(q['bgr']))
            vector(dst,'circle',(b,w//2),tuple(q['bgr']))
        else:raise ValueError("不支持的矢量图形")


@lru_cache(maxsize=3)
def _device_screen(text, progress):

 a=Image.new('RGBA',(774,1398));dr=ImageDraw.Draw(a)
 dr.rounded_rectangle((13,12,761,1387),123,'#0b1726',outline='#fefffa',width=16)
 dr.rounded_rectangle((36,35,738,1364),107,'#0c1732',outline='#80a4cd',width=5)
 m=Image.new('L',a.size);ImageDraw.Draw(m).rounded_rectangle((51,49,723,1349),98,fill=255)
 y,x=np.ogrid[:1398,:774]
 t=np.exp(-((x-198)**2+(y-760)**2)/(420**2))*.42+np.exp(-((x-522)**2+(y-1211)**2)/(380**2))*.78
 col=np.stack([18+4*t,31+84*t,55+146*t],axis=-1).astype(np.uint8)
 a.paste(Image.fromarray(col),(0,0),m)
 dr.rounded_rectangle((278,79,496,131),26,'#070b0e')
 dr.rounded_rectangle((281,1297,493,1311),7,'#d4e7ff')
 dr.rounded_rectangle((230,383,544,697),85,fill='#e2f9ff')
 dr.line([(298,466),(383,540),(298,617)],fill='#1660d3',width=37,joint='curve')
 dr.line([(391,611),(482,611)],fill='#1561d9',width=35)
 dr.text((387,805),text,font=font(143,0),fill='#ffffff',anchor='mm')
 dr.rounded_rectangle((151,979,623,1004),13,'#54729e')
 dr.rounded_rectangle((151,979,173+progress,1004),13,'#6bfade')
 return cv.cvtColor(np.asarray(a),cv.COLOR_RGBA2BGRA)

def device(dst,im,p,edit):
    """Animated foreground panel that transitions into the input video.

    All screen transforms, rays and progress are frame-local recipe fields.
    """
    cx=p['cx']+edit.get('dx',0)
    cy=p['cy']+edit.get('dy',0)
    rot=p['angle']
    z=p['z']*edit.get('zoom',1)
    opacity=edit.get('opacity',1)
    if not opacity:return
    out=dst if opacity==1 else dst.copy()
    ph=_device_screen(str(p.get('text',''))[:14],round(450*p['progress'])).copy()
    if dst.dtype==np.uint16:ph=ph.astype(np.uint16)*257
    if p['mix']>0:
        roi=ph[50:1350,52:723,:3]
        h,w=im.shape[:2]
        width=round(h*671/1300)
        x=round((w-width)/2)
        tile=cv.resize(im[:,x:x+width],(671,1300))
        roi[:]=cv.addWeighted(roi,1-p['mix'],tile,p['mix'],0)
    matrix=cv.getRotationMatrix2D((387,699),rot,z)
    matrix[:,2]+=(cx-387,cy-699)
    for a,b in p.get('rays',[]):
        for c,e in [(ink,28),(gold,17)]:
            vector(out,'line',(a,b),c,e)
    if 'window' in p:
        mask=cv.warpAffine(ph[:,:,3],matrix,(W,H),flags=cv.INTER_LINEAR)
        frame=cv.warpAffine(im,np.array(p['window'],dtype='float64').reshape(2,3),(W,H),borderMode=cv.BORDER_REPLICATE)
        if mask.dtype==np.uint16:
            for i in range(0,len(out),128):
                part=slice(i,i+128)
                alpha=mask[part,:,None].astype(np.float32)/65535.
                out[part]=np.rint(out[part]*(1-alpha)+frame[part]*alpha)
        else:cv.copyTo(frame,mask,out)
    else:
        # Only allocate the local bounding box of the moving foreground.
        corners=cv.transform(np.array([[[0.,0.],[774.,0.],[774.,1398.],[0.,1398.]]]),matrix)[0]
        a,b=np.maximum([0,0],np.floor(corners.min(0)).astype(int)-2)
        c,d=np.minimum([W,H],np.ceil(corners.max(0)).astype(int)+2)
        if c>a and d>b:
            matrix[:,2]-=(a,b)
            panel=cv.warpAffine(ph,matrix,(int(c-a),int(d-b)),flags=cv.INTER_LINEAR)
            _sprite(out,panel,(a+c)/2,(b+d)/2,p['alpha'])
    if opacity!=1:cv.addWeighted(out,opacity,dst,1-opacity,0,dst=dst)
