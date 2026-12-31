"""Shot-local, display-referred SDR grading for the BT.709 BGR24 rebuild path.

There is no decoder state, model download or face identity data. All geometry is
evaluated at the media's presentation frame. A Processor instance can be reused
to grade the full source; a neutral recipe is an exact pass through.
"""
from __future__ import annotations

import bisect
import math
from functools import lru_cache

import cv2 as cv
import numpy as np


_BASE = ('exposure','temp','tint','contrast','sat','shadows','highlights','blacks','whites')
_WHEELS = ('lift', 'mid', 'gain', 'curve')
_POS = dict(cx=(.5, 0, 1), cy=(.5, 0, 1), rx=(.25, .001, 2), ry=(.25, .001, 2),
            angle=(0, -180, 180))
_GEO = set(_POS) | {'feather','keys'}
_LOCAL = set(_BASE) | _GEO | {'name','enabled','shape','invert','opacity','subject'}
_GLOBAL = set(_BASE) | set(_WHEELS) | {'skin','skinRegions','masks'}
_Y = np.float32([[.0722,.7152,.2126]])


def _check(ok, field='参数'):
    if not ok:
        raise ValueError(f'调色{field}无效或超出范围')


def _dict(d, fields):
    _check(type(d) is dict and d.keys() <= fields, '字段')


def _num(v, lo=-100, hi=100):
    _check(type(v) in (int,float) and lo <= v <= hi, '数值')
    return v


def _basic(d):
    return {k:_num(d.get(k,0),-2,2) if k=='exposure' else _num(d.get(k,0)) for k in _BASE}


def _geometry(d,local=False):
    geo = {k:_num(d.get(k,v),lo,hi) for k,(v,lo,hi) in _POS.items()}
    keys = d.get('keys',[])
    _check(type(keys) is list and len(keys)<=10000, '关键帧')
    rows = []
    for p in keys:
        _dict(p, set(_POS)|({'frame','opacity'} if local else {'frame'}))
        f = p.get('frame')
        _check(type(f) is int and 0 <= f < 100_000_000, '关键帧')
        rows.append(dict(frame=f, **{k:_num(p.get(k,geo[k]),lo,hi) for k,(_,lo,hi) in _POS.items()}))
        if local and 'opacity' in p:rows[-1]['opacity']=_num(p['opacity'],0)
    rows.sort(key=lambda p:p['frame'])
    _check(all(a['frame']<b['frame'] for a,b in zip(rows, rows[1:])), '重复关键帧')
    return dict(geo, feather=_num(d.get('feather',30),0), keys=rows)


def normalize(cfg):
    """Validate and materialize a portable recipe; never mutate editor objects."""
    _dict(cfg, _GLOBAL)
    out = _basic(cfg)
    for field in _WHEELS:
        values = cfg.get(field,[0,0,0])
        _check(type(values) is list and len(values)==3, '曲线或色轮')
        out[field] = [_num(x) for x in values]
    out['skin'] = _num(cfg.get('skin',0),0)
    for group in ('skinRegions','masks'):
        items = cfg.get(group,[])
        _check(type(items) is list and len(items)<=12, '蒙版数量')
        out[group] = []
        for m in items:
            local = group=='masks'
            _dict(m, _LOCAL if local else _GEO)
            geo = _geometry(m,local)
            if local:
                if 'subject' in m:
                    from .layer_live import validate_subject
                    geo['subject']=validate_subject(m['subject'])
                    _check(sum('subject' in v for v in out[group])<3,'主体数量')
                name, shape = m.get('name',''),m.get('shape','ellipse')
                enabled, invert = m.get('enabled',True),m.get('invert',False)
                _check(type(name) is str and len(name)<=96 and shape in ('rect','ellipse'), '蒙版名称或形状')
                _check(type(enabled) is bool and type(invert) is bool,'蒙版开关')
                geo.update(_basic(m), name=name,shape=shape,enabled=enabled,invert=invert,
                           opacity=_num(m.get('opacity',100),0))
            out[group].append(geo)
    return out


def _position(m, f):
    keys = m['keys']
    if not keys:
        return tuple(m[k] for k in _POS)
    i = bisect.bisect_right(keys,f,key=lambda p:p['frame'])
    if i==0 or i==len(keys):
        return tuple(keys[max(0,i-1)][k] for k in _POS)
    a,b = keys[i-1], keys[i]
    t = (f-a['frame'])/(b['frame']-a['frame'])
    # Treat 179 -> -179 as a two degree motion, never a full spin.
    delta = (b['angle']-a['angle']+180)%360-180
    return tuple(a[k]+t*(delta if k=='angle' else b[k]-a[k]) for k in _POS)


def _opacity(m, frame):
    base=m['opacity']
    keys=m['keys']
    if not keys:return base
    i=bisect.bisect_right(keys,frame,key=lambda p:p['frame'])
    if i==0 or i==len(keys):return keys[max(0,i-1)].get('opacity',base)
    a,b=keys[i-1],keys[i]
    t=(frame-a['frame'])/(b['frame']-a['frame'])
    return a.get('opacity',base)*(1-t)+b.get('opacity',base)*t


def _curve(x, values):
    # Positive monotone slopes and Hermite interpolation avoid derivative steps.
    y = np.r_[0., .25*np.arange(1,4) + .0012*np.array(values),1.]
    dy = np.diff(y)
    tangents = np.r_[dy[0],2*dy[:-1]*dy[1:]/(dy[:-1]+dy[1:]),dy[-1]]
    k = np.minimum((x*4).astype(np.int32),3)
    t = x*4-k
    return (y[k]+(t*t*(3-2*t))*dy[k]+t*(1-t)*((1-t)*tangents[k]-t*tangents[k+1]))


def _compile(d):
    # One BGR LUT per shot or secondary. Keep float precision until final codes.
    x = np.arange(256, dtype=np.float64)/255
    gain = 2**(d['exposure']/2.2)
    x *= gain
    if gain>1:
        # Rational, tangent shoulder at 65% output. White maps to white.
        t = np.maximum(x-.65,0)
        x = np.minimum(x,.65)+t/(1+t*(1/.35-1/(gain-.65)))
    x = np.clip((x-.45)*2**(d['contrast']/105)+.45,0,1)
    if any(d.get('curve',[])):
        x = _curve(x,d['curve'])
    # Smooth broad tone zones anchored to black and white. Avoid tone reversal
    # at aggressive settings by enforcing nondecreasing codes at the end.
    y = (x + d['shadows']*.0039*4*x*(1-x)**3
         + d['highlights']*.0039*4*x**3*(1-x)
         + d['blacks']*.00145*(1-x)**4 + d['whites']*.00145*x**4)
    warm, magenta = d['temp']*.00175, d['tint']*.0015
    wb = np.array([-warm+magenta,-magenta,warm+magenta])
    wb -= (_Y@wb)[0]
    rgb = y[:,None]*np.exp(wb)
    for name, weight in (('lift',(1-x)**2),('mid',4*x*(1-x)),('gain',x**2)):
        if name in d and any(d[name]):
            rgb += weight[:,None]*np.asarray(d[name][::-1])*.00135
    lut = np.clip(np.rint(np.maximum.accumulate(rgb,axis=0)*255),0,255).astype(np.uint8)
    lut = None if np.all(lut==np.arange(256)[:,None]) else lut.reshape(256,1,3)
    s = d['sat']/100
    sat = np.float32((1+s)*np.eye(3)-s*_Y) if s else None
    return None if lut is sat is None else (lut,sat)


def _grade(image, compiled):
    if compiled is None:
        return image
    lut, sat = compiled
    if lut is not None:
        image = cv.LUT(image,lut)
    if sat is not None:
        image = cv.transform(image,sat)
    return image


def _zone(shape, m, frame):
    h,w = shape[:2]
    cx,cy,rx,ry,a = _position(m,frame)
    return (w,h,cx,cy,rx,ry,a,m['feather'],m.get('shape','ellipse'),m.get('invert',False))


def _bounds(spec):
    w,h,cx,cy,rx,ry,angle,_,_,invert = spec
    if invert:
        return 0,0,w,h
    co,si = abs(math.cos(math.radians(angle))), abs(math.sin(math.radians(angle)))
    dx,dy = rx*w*co+ry*h*si,ry*h*co+rx*w*si
    return (max(0,int(cx*w-dx)-1), max(0,int(cy*h-dy)-1),
            min(w,math.ceil(cx*w+dx)+1), min(h,math.ceil(cy*h+dy)+1))


@lru_cache(maxsize=12)
def _zone_map(spec):
    """Compact spatial matte. Hard edges stay pixel-accurate in output space."""
    w,h,cx,cy,rx,ry,angle,feather,shape,invert = spec
    x0,y0,x1,y1 = _bounds(spec)
    width,height = x1-x0,y1-y0
    co,si = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    # Downsample only if the feather still spans at least eight samples.
    step = min(6,max(1,int(feather*min(rx*w,ry*h)/800)))
    nx,ny = math.ceil(width/step),math.ceil(height/step)
    x = x0+(np.arange(nx,dtype=np.float32)+.5)*(width/nx)-cx*w
    y = y0+(np.arange(ny,dtype=np.float32)[:,None]+.5)*(height/ny)-cy*h
    u = (co*x+si*y)/(rx*w)
    v = (co*y-si*x)/(ry*h)
    r = np.maximum(np.abs(u),np.abs(v)) if shape=='rect' else cv.magnitude(u,v)
    if feather:
        t = np.clip((1-r)*(100/feather),0,1)
        alpha = np.rint(t*t*(3-2*t)*255).astype('uint8')
    else:
        alpha = (r<=1).astype('uint8')*255
    return 255-alpha if invert else alpha


def _alpha(spec):
    x0,y0,x1,y1 = _bounds(spec)
    a = _zone_map(spec)
    if a.shape!=(y1-y0,x1-x0):
        a = cv.resize(a,(x1-x0,y1-y0))
    return a


def _weight(a, strength):
    w = cv.multiply(a, strength/25500., dtype=cv.CV_32F)
    return w,cv.subtract(1.,w)


# Soft skin qualification; wrap red hue around HSV's 180-bin boundary.
def _key(knots, weights):
    return np.rint(255*np.interp(np.arange(256),knots,weights)).astype(np.uint8)


_QUALIFIER = np.stack([
    _key([0,17,30,168,177,180],[1,1,0,0,1,1]),
    _key([10,40,145,215],[0,1,1,0]),
    _key([20,68,255],[0,1,1]),
],axis=-1).reshape(256,1,3)


def _skin(image, regions, frame):
    h,w = image.shape[:2]
    zones = [_zone(image.shape,m,frame) for m in regions]
    if zones:
        bounds = [_bounds(z) for z in zones]
        x0,y0,x1,y1 = (f(s) for f,s in zip((min,min,max,max),zip(*bounds)))
    else:
        x0,y0,x1,y1 = 0,0,w,h
    pic = image[y0:y1,x0:x1]
    step = max(1,round(max(w,h)/1280))
    if step>1:
        pic = cv.resize(pic, (max(1,(x1-x0)//step),max(1,(y1-y0)//step)),interpolation=cv.INTER_AREA)
    hue,sat,val = cv.split(cv.LUT(cv.cvtColor(pic,cv.COLOR_BGR2HSV),_QUALIFIER))
    a = cv.multiply(cv.multiply(hue,sat,scale=1/255),val,scale=1/255)
    a = cv.GaussianBlur(a,(5,5),1.05)
    if step>1:
        a = cv.resize(a,(x1-x0,y1-y0))
    if zones:
        region = np.zeros_like(a)
        for z in zones:
            l,t,r,b = _bounds(z)
            dest = region[t-y0:b-y0,l-x0:r-x0]
            cv.max(dest,_alpha(z),dst=dest)
        a = cv.multiply(a,region,scale=1/255)
    return np.s_[y0:y1,x0:x1],a


def _validate_input(image, frame):
    _check(isinstance(image,np.ndarray) and image.ndim==3 and image.shape[2]==3 and
           image.dtype==np.uint8 and min(image.shape[:2])>0, '画面')
    _check(type(frame) is int and frame>=0,'媒体帧')


class Processor:
    """Compile once per shot. Calls retain no previous frames."""
    def __init__(self,cfg,matte=None):
        self.subject_matte=matte
        self.cfg = d = normalize(cfg)
        self.primary = _compile(d)
        self.local = []
        for m in d['masks']:
            if m['enabled'] and (m['opacity'] or any(k.get('opacity') for k in m['keys'])):
                adjustment = _compile(m)
                if adjustment:
                    self.local.append((m,adjustment))
        self.active = bool(self.primary or self.local)

    def matte(self,image,frame=0):
        _validate_input(image,frame)
        roi,a = _skin(image,self.cfg['skinRegions'],frame)
        result = np.zeros(image.shape[:2],np.uint8)
        result[roi] = a
        return result

    def __call__(self,image,frame=0):
        _validate_input(image,frame)
        if not self.active:
            return image
        result = _grade(image,self.primary)
        if result is image:
            result = image.copy()
        for m,compiled in self.local:
            amount=_opacity(m,frame)
            if not amount:continue
            if m.get('subject') is not None:
                _check(callable(self.subject_matte),'主体蒙版不可用')
                alpha=self.subject_matte(m['subject'],frame)
                if alpha.shape!=image.shape[:2]:alpha=cv.resize(alpha,image.shape[1::-1],interpolation=cv.INTER_LINEAR)
                if m['invert']:alpha=cv.bitwise_not(alpha)
                x,y,w,h=cv.boundingRect(alpha)
                if not w or not h:continue
                src=result[y:y+h,x:x+w]
                weights=_weight(alpha[y:y+h,x:x+w],amount)
                cv.blendLinear(_grade(src,compiled),src,*weights,dst=src)
                continue
            spec = _zone(image.shape,m,frame)
            x0,y0,x1,y1 = _bounds(spec)
            src = result[y0:y1,x0:x1]
            w,w0 = _weight(_alpha(spec),amount)
            cv.blendLinear(_grade(src,compiled),src,w,w0,dst=src)
        if self.cfg['skin']:
            roi,a = _skin(image,self.cfg['skinRegions'],frame)
            if cv.countNonZero(a):
                # Rebuild protected samples from the source chroma at graded
                # BT.709 luma. The subject keeps the new light, not a dull face.
                src,dst = image[roi],result[roi]
                delta = cv.subtract(cv.transform(dst,_Y),cv.transform(src,_Y),dtype=cv.CV_16S)
                protected = cv.add(src,cv.merge([delta]*3),dtype=cv.CV_8U)
                w,w0 = _weight(a,self.cfg['skin'])
                cv.blendLinear(protected,dst,w,w0,dst=dst)
        return result

    process = __call__


def process(image_bgr_uint8,cfg,frame=0):
    return Processor(cfg)(image_bgr_uint8,frame)


def matte(image_bgr,cfg,frame=0):
    return Processor(cfg).matte(image_bgr,frame)
