"""Single-shot tracking in source pixels. No network or pre-trained weights.

Each result is [cx, cy, diameter_x, diameter_y, clockwise_degrees, confidence].
The confidence is a support heuristic, not a probability.  A score of zero
holds the last safe geometry and requires review.  After a cut we only resume
at a user anchor. Frame indices in anchors are local to the requested range.
"""
from __future__ import annotations

from pathlib import Path
from numbers import Real
import math

import cv2 as cv
import numpy as np
from .layer_occlusion import RimVisibility, TextureMemory, stabilize


def _seed(raw, width, height):
    if (not isinstance(raw, (list, tuple, np.ndarray)) or np.ndim(raw) != 1
            or len(raw) != 5 or any(
            isinstance(n, bool) or not isinstance(n, Real) or not abs(n) <= 1e9 for n in raw)):
        raise ValueError('跟踪框需要中心点、完整宽高和角度')
    x, y, w, h, angle = raw
    if not (0 <= x < width and 0 <= y < height and
            4 <= w <= 2 * width and 4 <= h <= 2 * height and abs(angle) <= 360):
        raise ValueError('跟踪框超出素材范围或尺寸太小')
    return np.array(raw, dtype=np.float64)


# Parameter is the ellipse's eccentric anomaly, so every angle maps directly
# to a Canvas ellipse / SVG point. Coordinates are positive downwards.
def perimeter(box, n=240):
    cx, cy, w, h, angle = box[:5]
    radians = math.radians(angle)
    ca, sa = math.cos(radians), math.sin(radians)
    t = np.arange(n, dtype=np.float32) * (2 * np.pi / n)
    a, b = np.cos(t) * (w * .5), np.sin(t) * (h * .5)
    return (np.asarray(cx + ca*a - sa*b, np.float32),
            np.asarray(cy + sa*a + ca*b, np.float32))


def _edges(gray, box, radius, polarity):
    x, y = perimeter(box)
    dx = x - np.float32(box[0])
    dy = y - np.float32(box[1])
    norm = np.maximum(np.hypot(dx, dy), .1)
    dx /= norm
    dy /= norm
    blur = max(1, min(4, int(min(box[2:4]) / 225)))
    dist = np.arange(-radius-blur, radius+blur+1, dtype=np.float32)[:, None]
    z = cv.remap(gray, x[None, :] + dist * dx, y[None, :] + dist * dy,
                 cv.INTER_LINEAR, borderMode=cv.BORDER_REPLICATE)
    z = cv.GaussianBlur(z.astype(np.float32), (1, 3), 0)
    grad = z[:-2*blur] - z[2*blur:]
    disp = dist[blur:-blur]
    penalty = np.abs(disp) * (28 / max(radius, 1))
    cols = np.arange(len(x))
    if not polarity:
        strong = grad[(np.abs(grad)-penalty).argmax(axis=0), cols]
        polarity = 1 if np.median(strong) >= 0 else -1
    best = (polarity*grad-penalty).argmax(axis=0)
    step = disp[best, 0]
    xx, yy = x+dx*step, y+dy*step
    valid = ((polarity*grad[best, cols] > 15) & (np.abs(step) < radius)
             & (xx >= 1) & (xx < gray.shape[1]-1) & (yy >= 1) & (yy < gray.shape[0]-1))
    return xx, yy, step, valid, polarity


def _nearby(cur, prev, limit):
    dist = np.linalg.norm(cur[:2]-prev[:2])
    return (np.isfinite(cur).all() and dist <= limit and
            (np.abs(cur[2:4]/prev[2:4]-1) < .16).all() and abs(cur[4]-prev[4]) < 26)


def _fit(gray, predicted, polarity):
    box = predicted.copy()
    side = min(box[2:4])
    wide = max(5, min(56, round(.15 * side)))
    for radius in (wide, max(4, min(12, wide//2))):
        x, y, d, valid, polarity = _edges(gray, box, radius, polarity)
        if valid.mean() < .27:
            return predicted, 0., polarity
        # Remove distractors (e.g. the metal outer rim). Flow usually predicts
        # translation, leaving a small signed residual at the intended edge.
        good = d[valid]
        med = np.median(good)
        spread = np.median(np.abs(good-med))
        valid &= np.abs(d-med) <= max(4., spread*4.5)
        coverage = float(valid.mean())
        if coverage < .27:
            return predicted, 0., polarity
        if coverage < .75 or min(np.mean(z) for z in np.split(valid, 4)) < .42:
            # Not enough of the rim is visible to infer a scale or rotation.
            # Keep flow's scale and estimate only a bounded XY correction.
            xx, yy = perimeter(box)
            vec = np.column_stack((xx[valid]-box[0], yy[valid]-box[1]))
            vec /= np.maximum(np.linalg.norm(vec, axis=1, keepdims=True), .01)
            offset = np.linalg.lstsq(vec, d[valid], rcond=None)[0]
            if np.linalg.norm(offset) < min(radius*.7, max(4, side*.025)):
                box[:2] += offset
            continue
        fit = cv.fitEllipse(np.column_stack((x[valid], y[valid])).astype(np.float32))
        candidates = []
        for swap in (False, True):
            dims = fit[1][::-1] if swap else fit[1]
            angle = fit[2] - (90 if swap else 0)
            angle = box[4]+((angle-box[4]+90) % 180)-90
            candidates.append(np.array([*fit[0], *dims, angle]))
        fit = min(candidates, key=lambda c: abs(c[4]-box[4]))
        if abs(fit[2]-fit[3]) < side*.065:
            fit[4] = box[4]
        if not _nearby(fit, predicted, wide*1.5):
            return predicted, 0., polarity
        box = fit
    err = float(np.median(np.abs(d[valid])))
    return box, coverage*max(.3, 1-err/(radius*1.8)), polarity


def _occluded(gray, fixed, polarity):
    # Anchor partial arcs to the last strong fit. Head motion in front of the
    # rim must not accumulate as translation or zoom of the water surface.
    radius=max(5,min(16,round(min(fixed[2:4])*.027)))
    x,y,d,valid,_=_edges(gray,fixed,radius,polarity)
    x,y=perimeter(fixed)
    vec=np.column_stack((x-fixed[0],y-fixed[1]))
    vec/=np.maximum(np.linalg.norm(vec,axis=1,keepdims=True),.1)
    keep=valid.copy()
    for _ in range(3):
        if keep.mean()<.23:
            return fixed,0.
        delta=np.linalg.lstsq(vec[keep],d[keep],rcond=None)[0]
        keep=valid & (np.abs(vec@delta-d) <= max(2.5,radius*.32))
    if keep.mean()<.23 or np.linalg.norm(delta)>radius*.7:
        return fixed,0.
    ret=fixed.copy()
    ret[:2]+=delta
    return ret,min(.54,float(keep.mean()))

def _motion(prev, gray, box, ellipse):
    """Forward/backward LK checks followed by an inlier similarity fit."""
    x, y, w, h, angle = box
    factor = 1.24 if ellipse else .98
    margin = max(12, int(min(w,h)*.2))
    l = max(0, int(x-factor*w*.5)-margin)
    r = min(gray.shape[1], int(x+factor*w*.5)+margin)
    t = max(0, int(y-factor*h*.5)-margin)
    b = min(gray.shape[0], int(y+factor*h*.5)+margin)
    if min(r-l, b-t) < 8:
        return box.copy(), 0.
    scale = min(1., 680/max(r-l,b-t))
    def patch(image):
        roi = image[t:b,l:r]
        return cv.resize(roi, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA) if scale<1 else roi
    first, second = patch(prev), patch(gray)
    center = np.array([x-l,y-t])*scale
    mask = np.zeros_like(first)
    if ellipse:
        for size, fill in ((factor, 255), (.76, 0)):
            cv.ellipse(mask, tuple(np.rint(center).astype(int)),
                       tuple(np.rint(box[2:4]*scale*size*.5).astype(int)), angle, 0, 360, fill, -1)
    else:
        d = box[2:4]*scale*.49
        cv.rectangle(mask, tuple((center-d).astype(int)), tuple((center+d).astype(int)), 255, -1)
    p = cv.goodFeaturesToTrack(first, 110, .004, max(3., min(w,h)*scale*.02), mask=mask)
    if p is None or len(p)<3:
        return box.copy(), 0.
    opt = dict(winSize=(21,21), maxLevel=3)
    q, ok, err = cv.calcOpticalFlowPyrLK(first,second,p,None,**opt)
    back, good, _ = cv.calcOpticalFlowPyrLK(second,first,q,None,**opt)
    use = ((ok>0) & (good>0) & (err<22)).ravel() & (np.linalg.norm((back-p).reshape(-1,2),axis=1)<1.4)
    if use.sum()<3:
        return box.copy(), 0.
    M, inliers = cv.estimateAffinePartial2D(p[use], q[use], ransacReprojThreshold=1.9)
    if M is None or inliers.sum()<3:
        return box.copy(),0.
    moved = box.copy()
    moved[:2] += (M[:,:2] @ center + M[:,2] - center) / scale
    moved[2:4] *= math.hypot(M[0,0],M[1,0])
    moved[4] += math.degrees(math.atan2(M[1,0],M[0,0]))
    if not _nearby(moved, box, max(9, min(w,h)*.35)):
        return box.copy(), 0.
    return moved, float(inliers.sum()/max(6,len(p)))

def _frames(cap, offset, count, reverse):
    # Decode in forward batches when walking backwards. Bound memory at ~96 MiB,
    # including on long 4K clips. Never seek once per frame.
    def decode(index):
        ok,im=cap.read()
        if not ok:
            raise ValueError(f'跟踪素材在源帧 {index} 中断')
        h,w=im.shape[:2]
        gray=cv.cvtColor(im,cv.COLOR_BGR2GRAY)
        small=cv.resize(im[::max(1,h//192),::max(1,w//288)],(72,48),interpolation=cv.INTER_AREA)
        return gray,small

    if not reverse:
        if offset and not cap.set(cv.CAP_PROP_POS_FRAMES,offset):
            raise ValueError('无法定位跟踪素材入点')
        for i in range(offset,offset+count):
            yield decode(i)
        return
    pixels=max(1,cap.get(cv.CAP_PROP_FRAME_WIDTH)*cap.get(cv.CAP_PROP_FRAME_HEIGHT))
    batch=max(1,min(96,int((96*1024**2)/pixels)))
    right=offset+count
    while right>offset:
        left=max(offset,right-batch)
        if not cap.set(cv.CAP_PROP_POS_FRAMES,left):
            raise ValueError('无法定位逆向跟踪素材入点')
        samples=[decode(i) for i in range(left,right)]
        while samples:
            yield samples.pop()
        right=left


def track(path, offset, count, seed, *, mode='ellipse', anchors=None, reverse=False, preserve_margin=False,
          visible_arcs=None):
    """Read exactly count decoded frames. A correction at local frame n is exact.

    reverse starts at offset+count-1 and emits samples in descending order.
    preserve_margin retains any small inset of the graphic inside the target.
    ellipse follows the selected rim, flow follows texture inside a box.
    Ellipse fits use source-pixel gradients even when previewing at proxy scale.
    Confidence below .55 warrants inspection; zero indicates a held geometry.
    When requested, visible_arcs receives one [begin, end] pair per ellipse.
    """
    if visible_arcs is not None and (mode != 'ellipse' or type(visible_arcs) is not list):
        raise ValueError('可见弧线需要椭圆轨迹和列表输出')
    if mode not in ('ellipse','flow','box','object'):
        raise ValueError('跟踪模式应为 ellipse 或 flow')
    if type(offset) is not int or type(count) is not int or offset<0 or not 1<=count<=36000:
        raise ValueError('跟踪帧范围无效')
    if anchors is not None and not isinstance(anchors,dict):
        raise ValueError('手工校准点应按片段内帧号提交')
    points={0:seed}
    for n,xy in (anchors or {}).items():
        if isinstance(n,str) and n.isascii() and n.isdigit():
            n=int(n)
        if type(n) is not int or not 0<=n<count:
            raise ValueError('手工校准帧超出片段')
        points[n]=xy
    src=Path(path)
    if not src.is_file():
        raise ValueError('找不到本机跟踪源')
    cap=cv.VideoCapture(str(src))
    try:
        if not cap.isOpened():
            raise ValueError('无法读取跟踪素材')
        ellipse = mode=='ellipse'
        output=[]
        box=None
        margin=None
        polarity=0
        hold=False
        prev=tiny=None
        arcs=[]
        visible=True
        for n,(gray,small) in enumerate(_frames(cap,offset,count,reverse)):
            h,w=gray.shape
            arc=[0,0]
            if n in points:
                box=_seed(points[n],w,h)
                margin=None
                confidence=1.
                polarity=0
                hold=False
                if ellipse:
                    *_, polarity=_edges(gray,box,max(4,min(24,round(.065*min(box[2:4])))),0)
                    if preserve_margin:
                        fitted, support, polarity=_fit(gray,box,polarity)
                        delta=box[2:4]-fitted[2:4]
                        # Follow the physical boundary but keep the visual stroke
                        # at its original inset. Avoid a one-frame size pop.
                        if support>=.7 and np.max(np.abs(delta))<min(box[2:4])*.075:
                            margin=delta
                            box=fitted
                    gate=RimVisibility(gray,box,perimeter,polarity)
                    arc=gate.measure(gray,box)
                    visible=arc[1]-arc[0]>=315
                else:
                    texture=TextureMemory(gray,box)
                trusted=box.copy()
            else:
                cut = gray.shape != prev.shape or cv.absdiff(small,tiny).mean()>45.
                hold = hold or cut
                confidence=0.
                if not hold:
                    # When foreground dominates, its motion is not a reliable
                    # estimate of the object. Pull the fit from the last rim.
                    if ellipse and not visible:
                        predicted,flow=box.copy(),0.
                    else:
                        predicted, flow=_motion(prev,gray,box,ellipse)
                    if ellipse:
                        current, rim, polarity=_fit(gray,predicted,polarity)
                        confidence = min(1., .84*rim+.16*flow) if rim else 0.
                        if confidence<.69:
                            recovered,score=_occluded(gray,trusted,polarity)
                            if score or confidence<.50:
                                current,confidence = recovered,score
                        arc=gate.measure(gray,current)
                        visible=arc[1]-arc[0]>=315
                        if not visible:
                            # Reject a fit riding on a passing object. Restrict
                            # scale/rotation to the last high-support frame.
                            if confidence>.54:
                                current,confidence=_occluded(gray,trusted,polarity)
                                arc=gate.measure(gray,current)
                            confidence=min(confidence,.54)
                            if arc[1]-arc[0]<42:
                                confidence=0.
                    else:
                        current,confidence=texture.verify(gray,box,predicted,flow)
                    valid=(confidence>=.19 and np.isfinite(current).all() and
                           0<=current[0]<w and 0<=current[1]<h and
                           4<=current[2]<=2*w and 4<=current[3]<=2*h)
                    if valid:
                        current[4]=(current[4]+180)%360-180
                        # Reserve exact 1.0 for user-specified positions.
                        confidence=min(.9999,confidence)
                        box=current
                        if confidence>=.69:
                            trusted=box.copy()
                    else:
                        confidence=0.
                        if ellipse:
                            arc=gate.measure(gray,box)
                            if arc[1]-arc[0]<42:
                                arc=[0,0]
            if visible_arcs is not None:
                arcs.append(arc)
            display=box.copy()
            if margin is not None:
                display[2:4]=np.maximum(2.,display[2:4]+margin)
            if n in points:
                display=points[n]
            output.append([round(float(v),4) for v in (*display, confidence)])
            prev,tiny=gray,small
        if visible_arcs is not None:
            visible_arcs.extend(stabilize(arcs))
        return output
    finally:
        cap.release()
