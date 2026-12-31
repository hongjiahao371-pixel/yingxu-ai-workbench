"""Spatial and temporal effect operations for 3840x2160 camera sources. Coordinates lie
in source pixels unless marked 'output'. The operator cannot access project files."""
import cv2 as cv
import numpy as np
from . import layer_compound16 as precision


def _weight(z):
    return 257 if z.dtype==np.uint16 else 1


def _apply(z,table):
    if z.dtype==np.uint8:return cv.LUT(z,table.astype(np.uint8).reshape(256,1,3))
    return precision.depth._lut(z,precision.depth._table(table*257.))


def _blend(a,b,m):
    if a.dtype==np.uint8:return cv.blendLinear(a,b,m,1-m)
    # blendLinear does not accept uint16. Use float coverage without
    # converting either image to eight bits and bound the working set.
    out=np.empty_like(a)
    for y in range(0,len(a),128):
        idx=slice(y,y+128)
        alpha=m[idx,:,None]
        out[idx]=np.rint(a[idx]*alpha+b[idx]*(1-alpha))
    return out


def _selection(z,threshold,span,strength,blur):
    diff=cv.subtract(z[:,:,0],z[:,:,2])
    a=diff.astype(np.float32)/_weight(z)
    return cv.GaussianBlur(np.clip((a-threshold)/span,0,1)*strength,(0,0),blur)


def _cover(z,points,strength,kind):
    pts=np.int32(points)
    x,y,w,h=cv.boundingRect(pts)
    l,t=max(x-70,0),max(y-70,0)
    patch=z[t:y+h+70,l:x+w+70]
    if not patch.size:raise ValueError('遮挡区无效')
    alpha=np.zeros(patch.shape[:2],np.uint8)
    cv.fillConvexPoly(alpha,pts-[l,t],255)
    if kind=='fill':
        # Fit the bar shading using surrounding highlights, with a solid-fill fallback.
        yy,xx=np.where((alpha==0)&(patch[:,:,0]>185*_weight(z)))
        if len(yy)<48:
            patch[alpha>0]=[220*_weight(z)]*3
            return
        plane=np.linalg.lstsq(np.stack([xx,yy,np.ones_like(yy)],1),patch[yy,xx],rcond=None)[0]
        yy,xx=np.where(alpha)
        patch[yy,xx]=np.clip(np.stack([xx,yy,np.ones_like(yy)],1)@plane,0,255*_weight(z))
        return
    if kind=='pixelate':
        roi=z[y:y+h,x:x+w]
        roiAlpha=alpha[y-t:y-t+h,x-l:x-l+w]
        res=cv.resize(cv.resize(roi,(8,4),interpolation=cv.INTER_AREA),(w,h),interpolation=cv.INTER_NEAREST)
        roi[roiAlpha!=0]=res[roiAlpha!=0]
        return
    feather=cv.GaussianBlur(alpha.astype('float32'),(41,41),8)
    r=max(12,min(64,strength))
    a=cv.resize(patch,None,fx=1/r,fy=1/r,interpolation=cv.INTER_AREA)
    a=cv.GaussianBlur(a,(9,9),1.8)
    b=cv.resize(a,(patch.shape[1],patch.shape[0]),interpolation=cv.INTER_CUBIC)
    weight=feather[...,None].astype('float32')/255
    patch[:]=np.rint(b*weight+patch*(1-weight))

def _loupe(z,xy,r,zoom,progress):
    x,y=xy
    d=int(r*1.26)
    l=max(0,x-d);t=max(0,y-d);a=z[t:y+d,l:x+d]
    v,u=np.indices(a.shape[:2],dtype=np.float32)
    u-=x-l;v-=y-t
    dist=np.hypot(u,v)
    uv=np.float32(1+(zoom-1)*progress)
    samp=cv.remap(a,u/uv+(x-l),v/uv+(y-t),cv.INTER_CUBIC,borderMode=cv.BORDER_REPLICATE)
    samp=cv.addWeighted(samp,1.53,cv.GaussianBlur(samp,(0,0),11.4),-.53,0)
    alpha=np.clip((r-dist)/4+0.5,0,1)*progress
    shade=np.clip(1-(np.hypot(u,v-16)-r)/48,0,1)**2*progress*.38
    ring=np.clip(1.7-abs(dist-r)/4,0,1)*progress
    surf=samp*alpha[...,None]+a*((1-alpha)*(1-shade))[...,None]
    a[:]=np.rint(surf*(1-ring[...,None])+np.float32([166,245,47])*_weight(z)*ring[...,None])

def process(frame_bgr,screen,j):
    if frame_bgr.shape!=(2160,3840,3):raise ValueError('屏幕特效需 4K 源文件')
    active=[m for m in screen.get('masks',()) if m['start']<=j<m['end']]
    z=frame_bgr.copy() if active or screen.get('sharpen') else frame_bgr
    for m in active:
        if not m.get('output'):_cover(z,m['points'],m['strength'],m.get('kind','blur'))
    sharp=screen.get('sharpen')
    if sharp and j<sharp['end']:
        x,y,w,h=sharp['box']
        patch=z[y:y+h,x:x+w]
        cv.addWeighted(patch,1.46,cv.GaussianBlur(patch,(0,0),2.3),-.46,0,patch)
    if 'transform' in screen:
        M=np.asarray(screen['transform'][j],dtype=np.float64).reshape(3,3)
        z=cv.warpPerspective(z,M,(3840,2160),flags=cv.INTER_CUBIC,borderMode=cv.BORDER_REPLICATE)
    elif active and z is frame_bgr:
        z=z.copy()
    for m in active:
        if m.get('output'):_cover(z,m['points'],m['strength'],m.get('kind','blur'))
    grade=screen.get('screenGrade')
    if grade and grade['amount'][j]>0:
        amt=grade['amount'][j]
        pivot=grade['pivot']
        a=np.arange(255*_weight(z)+1,dtype=np.float32)[:,None]/_weight(z)
        ramp=np.clip((a-grade['low'])/100,0,1)
        lut=np.clip(a+(a-pivot)*amt*ramp*(np.float32(grade['gain'])-1),0,252)
        orig=z
        z=_apply(z,lut)
        if 'detail' in grade and grade['detail'][j]>0:
            clean=_apply(orig,np.clip(237+(a-np.float32([228,203,197]))*2.75,0,252))
            sel=_selection(orig,1,11,grade['detail'][j],6.)
            z=_blend(clean,z,sel)
        if 'shade' in grade and grade['shade'][j]>0:
            y=np.arange(2160,dtype='float32')/4
            shade=1-grade['shade'][j]*.48*np.maximum(np.clip((125-y)/32,0,1),np.clip((y-315)/34,0,1))
            if z is frame_bgr:z=z.copy()
            for c in range(3):z[:,:,c]=cv.multiply(z[:,:,c],np.broadcast_to(shade[:,None],(2160,3840)),dtype=cv.CV_16U if z.dtype==np.uint16 else cv.CV_8U)
    if screen.get('selective') and screen['selective'][j]>0:
        mask=_selection(z,4,10,screen['selective'][j],6.4)
        a=np.arange(255*_weight(z)+1,dtype=np.float32)[:,None]/_weight(z)
        b=230+(a-np.float32([232,213,207]))*1.98
        lut=np.clip(a+np.clip((a-72)/110,0,1)*(b-a),0,250)
        z=_blend(_apply(z,lut),z,mask)
    for m in screen.get('focus',()):
        amt=m['amount'][j]
        if amt>0:
            if z is frame_bgr:z=z.copy()
            if 'zoom' in m:_loupe(z,m['xy'],m['r'],m['zoom'],amt)
            else:
                layer=z.copy()
                precision.vector(layer,'circle',(tuple(m['xy']),m['radius'][j]),(166,245,47),10)
                cv.addWeighted(layer,amt,z,1-amt,0,z)
    if 'panel' in screen:z=_panel(z.copy() if z is frame_bgr else z,screen['panel'],j)
    if 'curves' in screen:
        z=precision.curves(z,screen['curves'])
    return z


from functools import lru_cache
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont

@lru_cache(24)
def _font(size,style):
    win=Path('C:/Windows/Fonts')
    local=Path.home()/'AppData/Local/Microsoft/Windows/Fonts'
    name={'bold':'msyhbd.ttc','mono':'consolab.ttf','latin':'arialbd.ttf','sans':'msyh.ttc'}.get(style,'msyhbd.ttc')
    if style in ('Heavy','Medium'):
        f=local/f'SourceHanSansCN-{style}.otf'
        if f.is_file():return ImageFont.truetype(str(f),size)
    return ImageFont.truetype(str(win/name),size)

def _stamp(z,art,x,y,amt):
    im=np.asarray(art)
    roi=z[y:y+im.shape[0],x:x+im.shape[1]]
    alpha=im[:,:,3:4].astype('float32')*(amt/255.)
    roi[:]=np.rint(roi*(1-alpha)+im[:,:,2::-1]*alpha*_weight(z))

def _panel(z,p,j):
    if p['kind']=='note':
        box=Image.new('RGBA',(632,213))
        d=ImageDraw.Draw(box)
        d.rounded_rectangle((0,0,631,212),16,(33,36,35,255))
        for i,label in enumerate(p['lines']):
            d.text((18,57+96*i),label,'white',_font(85,'Medium'),anchor='lm')
        _stamp(z,box,56,440,1)
    elif p['kind']=='value':
        amt=1.-(1-max(0,min(1,(j-5)/14)))**3
        if amt:
            box=Image.new('RGBA',(1430,670))
            d=ImageDraw.Draw(box)
            d.text((715,190),p['value'],(21,35,34,255),_font(208,'Heavy'),anchor='mm')
            d.text((715,481),p['caption'],(4,87,92,255),_font(143,'Heavy'),anchor='mm')
            _stamp(z,box,2059,679,amt)
    elif p['kind']=='command':
        if 'curves' in p:z=precision.curves(z,p['curves'])
        sm=cv.resize(z,(384,216),interpolation=cv.INTER_AREA)
        sm=cv.multiply(cv.GaussianBlur(sm,(0,0),3.5),(.63,.63,.63,0))
        z=cv.resize(sm,(3840,2160))
        a=Image.new('RGBA',(2870,1130));r=ImageDraw.Draw(a)
        teal='#6af2d6'
        r.rounded_rectangle((3,3,2866,1126),94,(11,26,30,246),outline='#657875',width=4)
        r.text((184,194),p['heading'],'#f7fbf9',_font(127,'bold'),anchor='lm')
        r.text((2684,194),p['tool'],teal,_font(97,'latin'),anchor='rm')
        r.line((180,367,2695,367),'#375357',5)
        r.text((190,630),'$',teal,_font(165,'mono'),anchor='lm')
        shown=p['command'][:int((j+9)*.68)]
        r.text((370,640),shown,'#fffdf5',_font(167,'mono'),anchor='lm')
        if j<26:
            x=376+round(_font(167,'mono').getlength(shown))
            r.rectangle((x,549,x+15,720),fill=teal)
        if j>24:
            t=min(1,(j-24)/9);tint=round(255*t*t*(3-2*t))
            r.text((380,912),p['caption'],(135,235,213,tint),_font(93,'bold'),anchor='lm')
        t=1-(1-min(1,(j+5)/13))**3
        _stamp(z,a,485,round(412+115*(1-t)),t)
    return z
