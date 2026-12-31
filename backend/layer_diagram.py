"""Animated reticle and sample-sequence overlays. Thumbnail samples come from the master."""
from pathlib import Path
from functools import lru_cache
import math
import cv2 as cv
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from .layer_compound import Source
from .layer_compound16 import vector,curves,Source as Source16
W,H=3840,2160
def typeface():
    for path in (Path.home()/'AppData/Local/Microsoft/Windows/Fonts/SourceHanSansCN-Heavy.otf', Path('C:/Windows/Fonts/msyhbd.ttc'),Path('C:/Windows/Fonts/simhei.ttf')):
        if path.exists():return str(path)
    raise ValueError('图解需要中文黑体或微软雅黑')
def ease(t):
    t=float(np.clip(t,0,1))
    return t*t*(3-2*t)
def value(n,a,b):
    return ease((n-a)/(b-a))
@lru_cache(maxsize=12)
def tone(look):
    # Black point, shadow separation and upper mids handled independently per scene.
    knots=[0,8,16,24,32,48,64,96,128,160,192,216,235,255]
    values={
        'grey':[1,10,25,38,49,66,83,113,141,169,198,218,236,254],
        'window':[1,10,21,32,43,63,80,111,141,168,195,216,234,253],
        'play':[1,8,16,24,33,50,68,103,136,167,197,219,236,253],
        'bowl':[1,10,22,32,41,59,76,107,137,166,197,219,236,254],
    }
    offset={'grey':(-1,0,2),'window':(-3,0,2),'play':(2,0,-1),'bowl':(-1,0,1)}[look]
    s=np.interp(np.arange(256),knots,values[look])
    local=np.sin(np.arange(256)/255*np.pi)
    return np.stack([np.clip(s+t*local,0,255).round().astype('uint8') for t in offset],axis=1).reshape(256,1,3)
def ray(im,p1,p2,a,b,w,c):
    p1=np.array(p1); d=np.array(p2)-p1
    start=tuple(np.round(p1+a*d).astype(int))
    end=tuple(np.round(p1+b*d).astype(int))
    vector(im,'line',(start,end),c,w)
    vector(im,'circle',(start,w//2),c)
    vector(im,'circle',(end,w//2),c)
GOLD=(85,228,255)
MINT=(215,243,117)
CREAM=(244,254,255)
DARK=(29,32,19)
GHOST=(144,154,146)
F1=[26,48,70,92,114,136,158]
F2=[18,36,54,72,90,108,126]
CELLS=[(200+494*i,1278,476,318) for i in range(7)]

def thumbs(cache,paths,stack,d,high=False):
    if 'tiles' in cache:return cache['tiles']
    camera=(Source16 if high else Source)(paths[d['src']],stack)
    unit=257 if high else 1
    tiles=[curves(cv.resize(camera.read(i)[100:1450,845:2865],(476,318),interpolation=cv.INTER_LANCZOS4),tone('bowl')[:,0].T.tolist()) for i in d['samples']]
    out=[]
    for im in tiles:
        muted=cv.cvtColor(cv.cvtColor(im,cv.COLOR_BGR2GRAY),cv.COLOR_GRAY2BGR)
        muted=cv.addWeighted(muted,.37,im,.11,6*unit)
        normal=cv.addWeighted(im,1.09,cv.GaussianBlur(im,(0,0),.85),-.09,3*unit)
        missed=cv.addWeighted(muted,.44,im,.045,4.*unit)
        out.append((muted,normal,missed))
    cache["tiles"]=out
    return out
@lru_cache(maxsize=16)
def raster(t,size,c):
    font=ImageFont.truetype(typeface(),size)
    l,u,r,b=font.getbbox(t)
    mask=Image.new('L',(r-l+84,b-u+110))
    ImageDraw.Draw(mask).text((42-l,44-u),t,255,font=font)
    a=np.asarray(mask).copy()
    sub=np.roll(cv.GaussianBlur(a,(0,0),9),8,axis=0)
    sub=cv.addWeighted(sub,.9,np.roll(cv.GaussianBlur(a,(0,0),2),3,axis=0),.22,0)
    return a,sub,c
def band_text(im,t,x,y,size,c,alpha):
    if alpha<=0:return
    main,shadow,color=raster(t,size,c)
    h,w=main.shape
    roi=im[y-h//2:y-h//2+h,x-42:x-42+w]
    for mask,col in ((shadow,(9,8,5)),(main,color)):
        af=mask.astype(np.float32)[:,:,None]*(alpha/255)
        color16=np.asarray(col,dtype='f')*(257 if im.dtype==np.uint16 else 1)
        roi[:]=np.rint(roi*(1.-af)+color16*af)
@lru_cache(maxsize=2)
def shades(high=False):
    x=np.arange(1710,dtype='f')[None,:]
    y=np.arange(1200,dtype='f')[:,None]
    left=(np.exp(-((x-327)/1010)**2-((y-494)/620)**4)*.77)
    left*=np.minimum((1710.-x)/300,1)*np.minimum((1200.-y)/260,1)
    y=np.arange(H-930,dtype='f')[:,None]
    back=np.zeros_like(y)
    u=np.clip((y-115.)/300,0,1)
    back=.75*u*u*(3-2*u)
    back-=.5*np.clip((y-711.)/435.,0,1)
    if high:return left,back
    return np.round(255*left).astype('uint8'),np.round(255*back).astype('uint8')
def darken(crop,mask,al):
    if al<=0:return
    if crop.dtype==np.uint16:
        for i in range(0,len(crop),128):
            part=slice(i,i+128)
            alpha=mask[part,:,None]*al
            crop[part]=np.rint(crop[part]*(1-alpha)+np.float32(DARK)*(257*alpha))
        return
    alpha=cv.convertScaleAbs(mask,alpha=al)
    if mask.shape[1]==1:alpha=cv.repeat(alpha,1,crop.shape[1])
    mask3=cv.cvtColor(alpha,cv.COLOR_GRAY2BGR)
    cv.add(cv.multiply(crop,cv.bitwise_not(mask3),scale=1/255),cv.multiply(mask3,DARK,scale=1/255),dst=crop)
def lerp(c,d,t):
    return tuple(round(a+(b-a)*t) for a,b in zip(c,d))
def hline(im,x,y,z,color,width):
    vector(im,'line',((round(x),round(y)),(round(z),round(y))),color,width)
def cross(im,x,y,t,c):
    if t<=0:return
    for k in (1,-1):
        val=ease(t*1.45-(.45 if k==-1 else 0))
        if val<=0:continue
        a=(x-44,y-44*k);b=(x+44,y+44*k)
        ray(im,a,b,0,val,24,DARK)
        ray(im,a,b,0,val,15,c)
def lineband(im,start,n,tiles):
    ts=F1 if start==6832 else F2
    skip=(start==6832)
    color=GOLD if skip else MINT
    step=ts[1]-ts[0]
    pos=(n-ts[0])/step
    f=value(n,7 if skip else -4,22 if skip else 10)
    if f==0:return
    yshift=round(94*(1-f))
    y=1192+yshift
    sy=1278+yshift
    # Position is the exact playback time mapped to the seven source photographs.
    # In the old mode the time cursor moves, but the sampled line is interrupted.
    cx=lambda j:438+494*j
    p=round(cx(max(-.46,min(pos,6.46))))
    l,r=200,3640
    roi=im[1000:1784,:]
    if f<1:before=roi.copy()
    hline(im,l,y,r,GHOST,5)
    if not skip or pos<=3:
        hline(im,l,y,p,color,11)
    else:
        end=min(cx(3)+55,p)
        hline(im,l,y,end,color,11)
        for xx in range(cx(3)+70,min(p,cx(6)-70),49):
            hline(im,xx,y,min(xx+16,p),lerp(DARK,GOLD,.72),7)
        if p>cx(6)-55:hline(im,cx(6)-55,y,p,color,11)
    for j,((x,_,w,h),pool) in enumerate(zip(CELLS,tiles)):
        muted,normal,missed=pool
        shot=ts[j]
        got=value(n,shot-4,shot+4)
        off=skip and j in (4,5)
        tile=cv.addWeighted(muted,1-got,missed if off else normal,got,0)
        cur=max(0.,1-abs(pos-j))
        # A single flat contact sheet, not independent panels.
        im[sy:sy+h,x:x+w]=tile
        if off:
            cross(im,cx(j),sy+h//2,value(n,shot-4,shot+5),color)
        if not off and got>0:
            hline(im,x,sy+h+10,x+w-1,lerp(DARK,color,got),12)
        if cur>.05:
            vector(im,'rectangle',((x-1,sy-1),(x+w,sy+h)),lerp(DARK,color,ease(cur)),round(cur*9+1))
        px=cx(j)
        if off and got>.15:
            vector(im,'circle',((px,y),29),DARK)
            ray(im,(px-17,y+21),(px+17,y-21),0.,1.,11,lerp(GHOST,color,got))
        else:
            vector(im,'circle',((px,y),23),DARK)
            vector(im,'circle',((px,y),round(13+7*got)),lerp(GHOST,color,got))
    # Arrow cursor travels at a fixed speed, avoiding misleading measurements.
    if n<=ts[-1]+7:
        u=round(42*(1-value(n,ts[-1]+1,ts[-1]+8)))
        if u>1:
            tri=np.int32([[p-u,y-92],[p+u,y-92],[p,y-35]])
            vector(im,'closed',tri,DARK,10)
            vector(im,'triangle',tri,color)
    if f<1:cv.addWeighted(roi,f,before,1-f,0,dst=roi)
def compose(img,start,n,tiles):
    skip=start==6832
    color=GOLD if skip else MINT
    t=value(n,0,36) if skip else 1
    z=1.06+.176*t
    view=cv.warpAffine(img,np.array([[z,0,(1-z)*W*.065],[0,z,(1-z)*H*.938]],dtype='d'),(W,H),flags=cv.INTER_LINEAR,borderMode=cv.BORDER_REPLICATE)
    base=value(n,0,18) if skip else 1
    field=value(n,22,68) if skip else value(n,0,26)
    left,down=shades(img.dtype==np.uint16)
    darken(view[:1200,:1710],left,base*.63+field*.37)
    darken(view[930:],down,base)
    # A small optical mark identifies both segments as explanations.
    mark=value(n,4,16) if skip else value(n,-5,6)
    band_text(view,'原理示意',290,184,85,CREAM,mark)
    if mark:
        for j in range(3):
            x=184+27*j
            vector(view,'line',((x,211),(x+19,157)),color,round(13*mark)+1)
    p1=value(n,70,87) if skip else value(n,34,51)
    p2=value(n,116,127) if skip else value(n,81,96)
    band_text(view,'画面变化小' if skip else '开始追踪后',185,518,128,CREAM,p1)
    band_text(view,'跳过部分识别' if skip else '持续识别',179,725,162,color,p2)
    lineband(view,start,n,tiles)
    return view
def bound(x):return min(1,max(0,x))
def ease(x):x=bound(x);return x*x*(3-2*x)
def snap(x):return 1-(1-bound(x))**3
def ramp(n,a,b):return ease((n-a)/(b-a))
gold=(85,228,255);mint=(215,243,117);white=(244,254,255);ink=(34,35,21);black=(17,16,11)
@lru_cache(64)
def font(n,which):return ImageFont.truetype(typeface(),n)
@lru_cache(192)
def sprite(t,n,col,which,edge):
 f=font(n,which);sz=f.getbbox(t,stroke_width=edge);w=sz[2]-sz[0]+20;h=sz[3]-sz[1]+20
 pic=Image.new('RGBA',(w,h));d=ImageDraw.Draw(pic)
 d.text((10-sz[0],10-sz[1]),t,font=f,fill=tuple(col[::-1])+(255,),stroke_width=edge,stroke_fill=(12,23,25,255))
 return cv.cvtColor(np.asarray(pic),cv.COLOR_RGBA2BGRA)
def stamp(im,pic,x,y,alpha=1,scale=1,anchor=.5):
 if alpha<=0 or scale<.01:return
 if im.dtype==np.uint16:pic=pic.astype(np.uint16)*257
 if abs(scale-1)>.005:pic=cv.resize(pic,None,fx=scale,fy=scale)
 h,w=pic.shape[:2];x=round(x-w*anchor);y=round(y-h*.5)
 x1,y1=max(x,0),max(y,0);x2,y2=min(im.shape[1],x+w),min(im.shape[0],y+h)
 if x2<=x1 or y2<=y1:return
 p=pic[y1-y:y2-y,x1-x:x2-x];roi=im[y1:y2,x1:x2]
 a=p[:,:,3:].astype(np.float32)*(alpha/np.iinfo(pic.dtype).max)
 roi[:]=np.rint(p[:,:,:3]*a+roi*(1-a))
def label(im,t,x,y,n=128,c=white,style=0,e=7,m=1,scale=1,anchor=.5):stamp(im,sprite(t,n,c,style,e),x,y,m,scale,anchor)
def bracket(im,rect,prog=1,col=mint,L=108,w=13):
 if prog<=0:return
 x,y,b,h=map(round,rect);l=int(prog*L)
 for px,u in ((x,1),(x+b,-1)):
  for py,v in ((y,1),(y+h,-1)):
   pts=np.int32([(px+l*u,py),(px,py),(px,py+l*v)])
   for c,size in [(ink,w+7),(col,w)]:vector(im,'path',pts,c,size)

def draw(dst,d,j,cache,paths,stack):
 out=dst
 if d['type'] in ('sample','continuous'):
  dst[:]=compose(dst,6832 if d['type']=='sample' else 7102,j,thumbs(cache,paths,stack,d,dst.dtype==np.uint16))
  return
 if d['type']=='detect':
  m=snap((j-6)/12)
  t=ramp(j,30,77)
  l=1740-3290*ramp(j,25,77)
  bracket(out,(l,93,1210+1630*ramp(j,28,50),1540+121*t),m*(1-ramp(j,58,68)),mint)
  label(out,d['title'],632,268,116,white,e=8,m=m)
  if j>=38:label(out,'检测到猫',642,500,157,mint,e=10,m=snap((j-38)/8)*(1-ramp(j,67,79)))
 elif d['type']=='wait':
  m=snap(j/10)
  bracket(out,(1015,244,1342,1220),m*(1-ramp(j,58,68)),mint)
  label(out,d['title'],3075,429,153,white,e=9,m=m)
  if j>34:label(out,'≠ 在喝水',3060,693,193,gold,e=10,m=snap((j-34)/8))
 elif d['type']=='reticle':
  p=snap(j/12)
  bracket(out,(1254,722,936,610),p,mint,L=105)
  if j>=37:
   for i in range(8):
    x=294+122*i;y=1340
    on=j>38+i*11
    vector(out,'circle',((x,y),30),ink);vector(out,'circle',((x,y),22),mint if on else (112,116,119))
   label(out,d['title'],726,1113,159,white,m=snap((j-37)/11))
