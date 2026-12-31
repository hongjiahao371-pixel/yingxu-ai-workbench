"""Native-resolution secondary segmentation using a sparse unknown trimap.

The semantic detector is only a prior. Within the uncertain band, estimate
per-pixel foreground coverage from local foreground/background colour lines
on the *current native plate*. Never use a previous frame's RGB for this.
"""
import cv2 as cv
import numpy as np


def _model(colour, seed, radius):
    # All statistics are accumulated at the input resolution. Seven native
    # pixels spanning a one-pixel wire must not collapse into one proxy bin.
    packed = cv.merge([*cv.split(colour), seed])
    packed = cv.bitwise_and(packed, packed, mask=seed)
    means = cv.boxFilter(packed, cv.CV_32F, (2*radius+1,)*2)
    c1,c2,c3,weight = cv.split(means)
    reciprocal = cv.divide(255., cv.max(weight,.001))
    return tuple(cv.multiply(x,reciprocal) for x in (c1,c2,c3)),weight


def _solve(bgr, prior, peak, radius):
    fg_seed=cv.compare(prior, .90*peak, cv.CMP_GE)
    bg_seed=cv.compare(prior, .10*peak, cv.CMP_LE)
    fg,fw=_model(bgr,fg_seed,radius)
    bg,bw=_model(bgr,bg_seed,radius)
    # Tikhonov prior: if the two neighbourhoods have the same colour,
    # the posterior smoothly reduces to the tracked matte.
    num=den=None
    for x,f,b in zip(cv.split(bgr),fg,bg):
        d=cv.subtract(f,b)
        v=cv.subtract(x,b,dtype=cv.CV_32F)
        a=cv.multiply(v,d)
        n=cv.multiply(d,d)
        if num is None:num,den=a,n
        else:
            cv.add(num,a,num)
            cv.add(den,n,den)
    p=prior.astype(np.float32)*(1./peak)
    reg=3.*19**2
    out=cv.divide(cv.add(num,cv.multiply(p,reg)),cv.add(den,reg))
    cv.min(out,1.,out);cv.max(out,0.,out)
    # Neighbourhoods without both classes cannot legitimately infer an
    # edge. Restrict strong corrections to adequately supported boundaries.
    w=cv.multiply(cv.min(fw,bw),1./42)
    cv.min(w,1.,w)
    w=cv.multiply(w, .93)
    w=cv.multiply(w, cv.min(cv.multiply(cv.min(p,cv.subtract(1.,p)), 5.5),1.))
    return cv.add(p,cv.multiply(cv.subtract(out,p),w))


def refine(image,coarse,feather=3):
    """Refine a motion or model prior into a native uint8 matte.

    Input colour is BGR. Alpha values may intentionally fade to zero on
    entry or occlusion. Never increase the maximum opacity of such a frame.
    """
    if (not isinstance(image,np.ndarray) or image.dtype!=np.uint8 or image.ndim!=3
            or image.shape[2]!=3 or min(image.shape[:2])<8 or max(image.shape[:2])>8192):
        raise ValueError('需要原生尺寸的 BGR 图像')
    if (not isinstance(coarse,np.ndarray) or coarse.dtype!=np.uint8 or coarse.ndim!=2
            or min(coarse.shape)<2 or max(coarse.shape)>8192):
        raise ValueError('主体先验尺寸无效')
    if type(feather) not in (int,float) or not 0<=feather<=32:
        raise ValueError('羽化范围无效')
    h,w=image.shape[:2]
    peak=float(cv.minMaxLoc(coarse)[1])
    if not peak:return np.zeros((h,w),np.uint8)
    prior=cv.resize(coarse,(w,h),interpolation=cv.INTER_LINEAR)
    radius=max(7,min(36,round(max(w,h)*.005)))
    sigma=feather*.38
    # A loose prior (deliberately large feather) should retain the user's
    # softened boundary. No hard re-threshold of the selected subject.
    halo=radius+round(sigma*4)+3
    # Restrict work to tiles that include an uncertain border. All changes
    # have a halo, so the local statistic is continuous across tile seams.
    step=112
    band=cv.inRange(prior,1,peak-1)
    if not cv.countNonZero(band):  # e.g. a binary prior with integral scaling
        k=cv.getStructuringElement(cv.MORPH_ELLIPSE,(7,7))
        band=cv.morphologyEx(prior,cv.MORPH_GRADIENT,k)
        prior=cv.GaussianBlur(prior,(7,7),1.)
    result=prior.copy()
    border=round(4*sigma)+2
    for yi in range(0,h,step):
        active=[]
        for xi in range(0,w,step):
            if cv.countNonZero(band[max(0,yi-border):yi+step+border,max(0,xi-border):xi+step+border]):
                if active and active[-1][1]==xi:active[-1][1]=min(w,xi+step)
                else:active.append([xi,min(w,xi+step)])
        for xi,xj in active:
            yj=min(h,yi+step)
            x0,y0,x1,y1=max(0,xi-halo),max(0,yi-halo),min(w,xj+halo),min(h,yj+halo)
            roi=np.s_[y0:y1,x0:x1]
            posterior=_solve(image[roi],prior[roi],peak,radius)
            if sigma>.05:posterior=cv.GaussianBlur(posterior,(0,0),sigma)
            core=posterior[yi-y0:yj-y0,xi-x0:xj-x0]
            result[yi:yj,xi:xj]=cv.convertScaleAbs(core,alpha=peak)
    return result


def frames(path,start,stop,fps):
    """Decode [start, stop) at native dimensions, checking media time."""
    import av
    if not 0<=start<stop:raise ValueError('请指定有效的原片区间')
    with av.open(str(path))as h:
        stream=h.streams.video[0];stream.thread_count=2
        base=stream.start_time or 0
        if start:
            h.seek(base+int(start/(stream.time_base*fps)),stream=stream,backward=True)
        expect=start
        for pic in h.decode(stream):
            if pic.pts is None:raise ValueError('原片缺少时间戳')
            n=float((pic.pts-base)*stream.time_base)*fps
            if round(n)<expect:continue
            if abs(n-expect)>.38:raise ValueError('主体分割原片帧位不同步')
            yield pic.to_ndarray(format='bgr24',src_colorspace='ITU601' if pic.colorspace in (5,6) else 'ITU709')
            expect+=1
            if expect==stop:return
    raise ValueError('原片缺少主体分割所需帧')
