"""Local click-prompted semantic segmentation with bidirectional motion support.

The immutable bundled SlimSAM models are executed entirely on the host.
Coordinates are relative to the full input plate; alpha is an 8-bit plane.
"""
from __future__ import annotations
import hashlib
import math
from pathlib import Path
import threading

import cv2 as cv
import numpy as np

_LOCK = threading.RLock()
_SESSIONS = None
_SHA256 = {
    "encoder": "cce23c7b2e5d4f330932738fb67ba518e04b0d99ccdd1cccd22a7da4e01f2971",
    "decoder": "cb90b279f549d2cab7fd6e20c38522438c65d84bdcca3d2a764cff7d857fdce2",
}
_MEAN = np.array([.485, .456, .406], np.float32)
_STD = np.array([.229, .224, .225], np.float32)


def _models():
    global _SESSIONS
    with _LOCK:
        if _SESSIONS is None:
            try:
                import onnxruntime as ort
            except (ImportError, OSError) as exc:
                raise ValueError("缺少 ONNX Runtime，请先安装工作台依赖") from exc
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 4
            opts.inter_op_num_threads = 1
            opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
            opts.log_severity_level = 3
            sessions = []
            for part, digest in _SHA256.items():
                path = Path(__file__).parent / "detectors" / ("slimsam_" + part + ".onnx")
                if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                    raise ValueError("分割模型缺失或损坏，请恢复安装包中的模型")
                sessions.append(ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"]))
            _SESSIONS = tuple(sessions)
        return _SESSIONS


def _check_image(image):
    if (not isinstance(image,np.ndarray) or image.dtype != np.uint8 or image.ndim != 3
            or image.shape[2] != 3 or min(image.shape[:2]) < 24 or max(image.shape[:2]) > 8192):
        raise ValueError("主体分割需要 8 位 BGR 画面")


def _point_array(pts):
    if not (isinstance(pts,(tuple,list)) and len(pts) <= 24 and all(
            isinstance(p,(tuple,list)) and len(p)==2 and all(type(v) in (int,float)
            and 0 <= v <= 1 for v in p) for p in pts)):
        raise ValueError("请在画面内设置不超过 24 个采样点")
    return np.asarray(pts,np.float32).reshape(-1,2)


def _validate(image,points,negative,feather):
    _check_image(image)
    if type(feather) not in (int,float) or not 0 <= feather <= 32:
        raise ValueError("主体羽化应为 0 至 32")
    pos = _point_array(points)
    neg = _point_array(negative if negative is not None else [])
    if not len(pos):
        raise ValueError("请点选要保留的主体")
    if len(neg) and np.min(np.linalg.norm(pos[:,None,:]-neg[None,:,:],axis=2)) < .003:
        raise ValueError("同一位置不能同时保留和排除")
    return pos, neg


def _encode(image):
    h,w = image.shape[:2]
    scale = 1024/max(w,h)
    size = (max(1,round(w*scale)), max(1,round(h*scale)))
    x = cv.resize(image,size,interpolation=cv.INTER_LINEAR)
    data = np.zeros((1,3,1024,1024),np.float32)
    x = (x[:,:,::-1].astype(np.float32)/255. - _MEAN)/_STD
    data[0,:,:size[1],:size[0]] = x.transpose(2,0,1)
    encoder,_ = _models()
    with _LOCK:
        return encoder.run(None,{"pixel_values":data}),size


def _decode(embedded,pos,neg,shape):
    (embeddings,position),size = embedded
    _,decoder = _models()
    pts = np.vstack((pos,neg))*np.float32(size)
    labels = np.array([1]*len(pos)+[0]*len(neg),np.int64)
    args = dict(image_embeddings=embeddings, image_positional_embeddings=position,
                input_points=pts[None,None],input_labels=labels[None,None])
    with _LOCK:
        scores,pred = decoder.run(None,args)
    w,h = size
    stack = pred[0,0].transpose(1,2,0)
    logits = cv.resize(stack,(1024,1024),interpolation=cv.INTER_LINEAR)[:h,:w]
    return scores[0,0],cv.resize(logits,(shape[1],shape[0]),interpolation=cv.INTER_LINEAR)


def _clean(binary, included=(), excluded=()):
    """Remove isolated predictions and close pinholes while preserving explicit exclusions."""
    h,w=binary.shape
    mask=binary.astype(np.uint8)
    n,labels,stats,_=cv.connectedComponentsWithStats(mask,8)
    if n>1:
        size=stats[:,cv.CC_STAT_AREA]
        keep=size>max(5.,size[1:].max()*.012)
        for x,y in included:
            keep[labels[min(h-1,int(y*h)),min(w-1,int(x*w))]]=True
        keep[0]=False
        mask=keep[labels].astype(np.uint8)
    n,labels,stats,_=cv.connectedComponentsWithStats(1-mask,8)
    if n>1:
        small=stats[:,cv.CC_STAT_AREA] < max(24.,float(mask.sum())*.015)
        small[0]=False
        small[labels[0,:]]=small[labels[-1,:]]=False
        small[labels[:,0]]=small[labels[:,-1]]=False
        for x,y in excluded:
            small[labels[min(h-1,int(y*h)),min(w-1,int(x*w))]]=False
        mask[small[labels]]=1
    return mask*255


def _select(embedded,pos,neg,shape,hint=None):
    scores,logits=_decode(embedded,pos,neg,shape)
    h,w=shape[:2]
    if not (np.isfinite(logits).all() and np.isfinite(scores).all()):
        raise ValueError("模型未得到有效分割，请重选采样点")
    opts=[]
    for j,raw in enumerate(scores):
        proposal=logits[:,:,j]>0
        area=proposal.mean()
        if area<.00035 or area>.973:continue
        # Multiple positive prompts may legitimately select separate parts of the same object.
        test=lambda pt: proposal[min(h-1,int(pt[1]*h)),min(w-1,int(pt[0]*w))]
        coverage=sum(map(test,pos))/len(pos)
        if coverage<.6:continue
        leakage=sum(map(test,neg))/max(1,len(neg))
        confidence=float(raw)-.58*(1-coverage)-.75*leakage
        alpha=_clean(proposal,pos,neg)
        if hint is not None:
            inter=cv.countNonZero(cv.bitwise_and(alpha,hint))
            union=cv.countNonZero(cv.bitwise_or(alpha,hint))
            confidence=.35*confidence+.65*inter/max(1,union)
        if confidence>.24:
            opts.append((confidence,alpha))
    if not opts:
        raise ValueError("未找到可靠的主体，尝试在主体内多点选几处，或添加背景排除点")
    quality,alpha=max(opts,key=lambda item:item[0])
    return alpha,min(1.,quality)


def _refine(binary,gray,feather):
    # Edge-aware local linear matte. No requirement for OpenCV contrib modules.
    h,w=gray.shape
    radius=max(2,round(h/100))
    box=(radius*2+1,)*2
    blur=lambda x:cv.blur(x,box)
    x=gray.astype(np.float32)/255
    a=binary.astype(np.float32)/255
    mx,ma=blur(x),blur(a)
    slope=(blur(x*a)-mx*ma)/(blur(x*x)-mx*mx+.003)
    matte=(blur(slope)*x+blur(ma-slope*mx))
    matte=np.clip((matte-.19)/.62,0,1)
    if feather:
        d=max(.2,feather*h/1440)
        # A scale-aware Gaussian in display coordinates.
        matte=cv.GaussianBlur(matte,(0,0),d)
    return np.rint(matte*255).astype(np.uint8)


def _working(image):
    h,w=image.shape[:2]
    scale=min(1,1280/max(h,w))
    if scale==1:return image
    return cv.resize(image,(max(8,round(w*scale)),max(8,round(h*scale))),interpolation=cv.INTER_AREA)


def _seed(image,points,negative,guide):
    """Combine a scene prior with an object-centred neural pass.

    When the entire plate exceeds the encoder size, re-run on an ROI of
    native pixels. Reject a crop that changes the object or truncates it.
    Keep the original seed if a second pass cannot identify a whole target.
    """
    try:
        binary,confidence=_select(_encode(image),points,negative,image.shape)
    except ValueError:
        if guide is None or max(guide.shape[:2])<=1280:raise
        binary=None
    if guide is None or max(guide.shape[:2])<=1280:return binary,confidence,False
    h,w=guide.shape[:2]
    hh,ww=image.shape[:2]
    if binary is not None:
        x,y,ex,ey=cv.boundingRect(binary)
        x*=w/ww;y*=h/hh;ex*=w/ww;ey*=h/hh
        if max(ex,ey)>.67*max(h,w):return binary,confidence,False
        center=(x+.5*ex,y+.5*ey)
        side=max(640,min(max(w,h),int(max(ex,ey)*1.44)))
    else:
        lo,hi=points.min(axis=0)*[w,h],points.max(axis=0)*[w,h]
        center=(hi+lo)/2
        side=max(1024,round(np.max(hi-lo)*1.5))
    x0=max(0,min(w-side,round(center[0]-side*.5)))
    y0=max(0,min(h-side,round(center[1]-side*.5)))
    x1,y1=min(w,x0+side),min(h,y0+side)
    def local(selection):
        p=(selection*np.float32([w,h])-np.float32([x0,y0]))/np.float32([x1-x0,y1-y0])
        return p[np.all((p>=0)&(p<1),axis=1)].reshape(-1,2)
    try:
        pos,neg=local(points),local(negative)
        if len(pos)<len(points):raise ValueError('主体点位超出裁切范围')
        roi=guide[y0:y1,x0:x1]
        crop,score=_select(_encode(roi),pos,neg,roi.shape)
        if ((x0 and crop[:,0].any()) or (y0 and crop[0].any()) or
            (x1<w and crop[:,-1].any()) or (y1<h and crop[-1].any())):
            raise ValueError('局部推理未覆盖整个主体')
        result=np.zeros((h,w),np.uint8)
        result[y0:y1,x0:x1]=crop
        mask=cv.threshold(cv.resize(result,(ww,hh),interpolation=cv.INTER_AREA),127,255,cv.THRESH_BINARY)[1]
        if binary is not None:
            iou=cv.countNonZero(cv.bitwise_and(binary,mask))/max(1,cv.countNonZero(cv.bitwise_or(binary,mask)))
            if iou<.82 or score<confidence-.16:raise ValueError('局部结果与原主体不一致')
        return mask,score,True
    except ValueError:
        if binary is None:raise
        return binary,confidence,False


def _apply(binary,gray,image,feather):
    result=_refine(binary,gray,feather)
    if result.shape!=image.shape[:2]:
        from .layer_subject_native import refine
        return refine(image,result,feather)
    return result


def segment(image,points,negative=None,feather=3):
    """Return a native H x W uint8 alpha for clicks in [0,1] plate coordinates."""
    pos,neg=_validate(image,points,negative,feather)
    plate=_working(image)
    binary,_,_=_seed(plate,pos,neg,image)
    return _apply(binary,cv.cvtColor(plate,cv.COLOR_BGR2GRAY),image,feather)



def _motion_input(gray):
    h,w=gray.shape
    scale=min(1,640/max(h,w))
    size=(max(8,round(w*scale)),max(8,round(h*scale)))
    return cv.resize(gray,size,interpolation=cv.INTER_AREA)


def _transfer_points(pts,src,dest,binary,positive):
    if not len(pts):return pts
    h,w=src.shape
    dims=np.float32([w,h])
    srcpts=pts*dims
    moved,ok,err=cv.calcOpticalFlowPyrLK(src,dest,srcpts,None,winSize=(21,21),maxLevel=3)
    points=[]
    for p,a,valid,delta in zip(pts,moved/dims,ok[:,0],err[:,0]):
        if not valid or delta>28 or not (0<=a[0]<1 and 0<=a[1]<1):a=p
        inside=binary[min(h-1,int(a[1]*h)),min(w-1,int(a[0]*w))]!=0
        if bool(inside)==positive:points.append(a)
    return np.float32(points).reshape(-1,2)


def _reproject(prev,curr,flow_engine,binary,grid):
    """Pull the previous matte into the current plate and measure disagreement."""
    size=prev.shape[1],prev.shape[0]
    h,w=binary.shape
    flow=flow_engine.calc(curr,prev,None)
    coords=grid+flow
    warped=cv.remap(prev,coords,None,cv.INTER_LINEAR,borderMode=cv.BORDER_REPLICATE)
    # Sampling a resized coordinate grid can clip the right/bottom borders.
    dx,dy=cv.split(cv.resize(flow,(w,h),interpolation=cv.INTER_LINEAR))
    dx*=w/size[0]
    dy*=h/size[1]
    dx+=np.arange(w,dtype=np.float32)[None,:]
    dy+=np.arange(h,dtype=np.float32)[:,None]
    pred=cv.remap(binary,dx,dy,cv.INTER_LINEAR,borderMode=cv.BORDER_CONSTANT)
    small=cv.resize(pred,size,interpolation=cv.INTER_NEAREST)
    reduced=cv.threshold(small,127,255,cv.THRESH_BINARY)[1]
    residual=cv.absdiff(warped,curr)
    err=cv.mean(residual,mask=reduced)[0]
    err_full=cv.mean(residual)[0]
    return pred,reduced,err,err_full,flow


def _signed(matte):
    """Signed distance in pixels, so discrepant edges can move without double exposure."""
    a=cv.threshold(matte,127,255,cv.THRESH_BINARY)[1]
    return cv.distanceTransform(a,cv.DIST_L2,3)-cv.distanceTransform(255-a,cv.DIST_L2,3)


def interpolate(images,left,right,feather=3):
    """Yield local index, alpha and quality between two corrected keyframes, inclusive.

    The endpoints are user-verified mattes in the input geometry, usually from
    segment(). Keep intervals short. Input may include 2 to 32 sequential frames.
    No additional network inference or access to source files occurs here.
    """
    if not 2<=len(images)<=32:raise ValueError("双向修正每段需 2 至 32 帧")
    if type(feather) not in (int,float) or not 0<=feather<=32:
        raise ValueError("主体羽化应为 0 至 32")
    for image in images:
        _check_image(image)
        if image.shape!=images[0].shape:
            raise ValueError("跟踪画面尺寸发生变化")
    shape=images[0].shape
    for alpha in (left,right):
        if not isinstance(alpha,np.ndarray) or alpha.dtype!=np.uint8 or alpha.shape!=shape[:2]:
            raise ValueError("校正蒙版应为跟画面同尺寸的单通道图")
        if not np.any(alpha>127):
            raise ValueError("校正蒙版为空")
    gray=[cv.cvtColor(_working(x),cv.COLOR_BGR2GRAY) for x in images]
    small=[_motion_input(x) for x in gray]
    h,w=small[0].shape
    grid=np.dstack(np.meshgrid(np.arange(w,dtype=np.float32),np.arange(h,dtype=np.float32)))
    flow=cv.DISOpticalFlow_create(cv.DISOPTICAL_FLOW_PRESET_FAST)
    flow.setFinestScale(1)
    n=len(images)-1

    def project(mask,start,end,direction):
        mask=cv.resize(mask,gray[0].shape[::-1])
        quality=1.
        for i in range(start+direction,end,direction):
            if quality>0:
                mask,_,err,whole,_=_reproject(small[i-direction],small[i],flow,mask,grid)
                quality=min(quality,1.-err/45.) if whole<53 and np.max(mask)>127 else 0.
            yield mask,max(0.,quality)

    backwards=list(project(right,n,0,-1))
    yield 0,left.copy(),1.
    for i,(a,qa) in enumerate(project(left,0,n,1),1):
        b,qb=backwards.pop()
        if max(qa,qb)<=0:
            yield i,np.zeros(shape[:2],np.uint8),0.
            continue
        wa,wb=(n-i)*qa,i*qb
        f=wb/(wa+wb)
        if min(qa,qb)>0:
            blend=cv.addWeighted(_signed(a),1-f,_signed(b),f,0)
            binary=(blend>0).astype(np.uint8)*255
            intersection=np.count_nonzero((a>127)&(b>127))
            union=np.count_nonzero((a>127)|(b>127))
            quality=(qa*(1-f)+qb*f)*intersection/max(1,union)
        else:
            binary=cv.threshold(a if qa else b,127,255,cv.THRESH_BINARY)[1]
            quality=max(qa,qb)*.7
        yield i,_apply(binary,gray[i],images[i],feather),float(quality)
    yield n,right.copy(),1.


class Tracker:
    """One tracker per traversal. Fork at the key frame for the other direction.

    Sparse re-detection uses the warped mask for ranking. Blank or implausible
    frames deliberately stop the track instead of copying a stale mask.
    """
    def __init__(self,first_image,points,negative=None,feather=3,*,guide=None):
        self._pos,self._neg=_validate(first_image,points,negative,feather)
        self._shape=first_image.shape
        self._feather=feather
        image=_working(first_image)
        if guide is not None:_check_image(guide)
        self._binary,self.confidence,self.local_seed=_seed(image,self._pos,self._neg,
                                                        guide if guide is not None else first_image)
        gray=cv.cvtColor(image,cv.COLOR_BGR2GRAY)
        self.alpha=_apply(self._binary,gray,first_image,feather)
        self._prev=_motion_input(gray)
        self._size=(self._prev.shape[1],self._prev.shape[0])
        self._grid=np.dstack(np.meshgrid(np.arange(self._size[0],dtype=np.float32),
                                          np.arange(self._size[1],dtype=np.float32)))
        self._initial=cv.countNonZero(self._binary)
        self._ticks=0
        self._flow=cv.DISOpticalFlow_create(cv.DISOPTICAL_FLOW_PRESET_FAST)
        self._flow.setFinestScale(1)
        self._activity=0.
        self._lost=False

    def fork(self):
        """Start a reverse pass without repeating the neural network encode."""
        import copy
        worker=copy.copy(self)
        worker._flow=cv.DISOpticalFlow_create(cv.DISOPTICAL_FLOW_PRESET_FAST)
        worker._flow.setFinestScale(1)
        return worker

    def _blank(self):
        self._lost=True
        self.confidence=0.
        self.alpha=np.zeros(self._shape[:2],np.uint8)
        return self.alpha

    def step(self,next_image):
        _check_image(next_image)
        if self._shape!=next_image.shape:
            raise ValueError("跟踪画面尺寸发生变化")
        if self._lost:return self._blank()
        plate=_working(next_image)
        gray=cv.cvtColor(plate,cv.COLOR_BGR2GRAY)
        curr=_motion_input(gray)
        h,w=gray.shape
        # Backward motion: look up the previous matte at each current pixel.
        pred,reduced,err,err_full,flow=_reproject(self._prev,curr,self._flow,self._binary,self._grid)
        binary=cv.threshold(pred,127,255,cv.THRESH_BINARY)[1]
        ratio=cv.countNonZero(binary)/max(1,self._initial)
        if err>42 or err_full>58 or not .15<ratio<4.0:return self._blank()
        self._pos=_transfer_points(self._pos,self._prev,curr,reduced,True)
        self._neg=_transfer_points(self._neg,self._prev,curr,reduced,False)
        if not self._pos.size:
            dist=cv.distanceTransform(reduced,cv.DIST_L2,3)
            _,_,_,pt=cv.minMaxLoc(dist)
            self._pos=np.float32([pt])/np.float32([self._size])
        self._ticks+=1
        self._activity+=cv.mean(cv.magnitude(*cv.split(flow)),mask=reduced)[0]
        self.confidence=float(max(0.,1.-err/48.-abs(math.log(ratio))*.14))
        if (self._ticks>=22 and self._activity>18) or (err>18 and self._ticks>=8):
            try:
                corrected,score=_select(_encode(plate),self._pos,self._neg,plate.shape,binary)
                overlap=cv.countNonZero(cv.bitwise_and(corrected,binary))/max(1,cv.countNonZero(cv.bitwise_or(corrected,binary)))
                if overlap>.52:
                    # Prefer new contours, but suppress jitter on straight edges.
                    binary=cv.threshold(cv.addWeighted(corrected,.67,pred,.33,0),127,255,cv.THRESH_BINARY)[1]
                    self.confidence=min(self.confidence,score)
            except ValueError:
                self.confidence*=.8
            self._ticks=0
            self._activity=0.
        self._prev=curr
        self._binary=binary
        self.alpha=_apply(binary,gray,next_image,self._feather)
        return self.alpha
