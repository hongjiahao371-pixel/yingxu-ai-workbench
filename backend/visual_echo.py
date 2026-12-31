"""Local two-frame visual correspondence. No inferred product identity or clip edits."""
from __future__ import annotations

import math
import cv2
import numpy as np

from . import core, media, picture_check

_FIELDS = {'source', 'id', 'at', 'reference'}
_LIMIT = 960


def _frame(path, seconds, fps):
    # Seek a little before the estimated start of the displayed frame. Decode
    # upright pixels and constrain both dimensions for portrait and 4K footage.
    start = max(0., (math.floor(seconds*fps + .00001)-.15)/fps)
    raw = media.run(['ffmpeg','-nostdin','-v','error','-threads','3','-ss',f'{start:.7f}',
        '-i',path,'-map','0:v:0','-frames:v','1','-an','-sn','-vf',
        f'scale={_LIMIT}:{_LIMIT}:force_original_aspect_ratio=decrease:flags=area,format=bgr24',
        '-c:v','bmp','-f','image2pipe','-'],timeout=12)
    if not raw:
        raise ValueError('视频在此处没有可读画面')
    img = cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError('画面解码失败')
    return cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)


def _features(img):
    # Ignore the usual lower caption band and top chrome. Local contrast
    # normalization helps when the two edits have different exposure.
    h,w = img.shape
    g = cv2.createCLAHE(2.,(10,10)).apply(img[:int(.8*h)])
    keys, desc = cv2.SIFT_create(nfeatures=3400, nOctaveLayers=4,
        contrastThreshold=.008, edgeThreshold=14).detectAndCompute(g,None)
    if desc is None or len(keys)<14:
        return None
    pts = np.array([p.pt for p in keys])
    keep = (pts[:,1]>.10*h) & (pts[:,0]>.015*w) & (pts[:,0]<.985*w)
    if keep.sum()<14:
        return None
    desc = desc[keep]
    return pts[keep],np.sqrt(desc/(desc.sum(axis=1,keepdims=True)+1e-8))


def _spread(pts, width, height):
    span = np.ptp(pts,axis=0)
    if span[0]<.10*width or span[1]<.15*height:
        return False
    if cv2.contourArea(cv2.convexHull(pts.astype(np.float32))) < .019*width*height:
        return False
    pos = (pts-pts.min(axis=0))/span
    quadrants = (pos[:,0]>.5).astype(int)+2*(pos[:,1]>.5).astype(int)
    return np.count_nonzero(np.bincount(quadrants)>=2)>=3


def _correlation(x,y):
    a,b = x.astype('f').ravel(),y.astype('f').ravel()
    a -= a.mean()
    b -= b.mean()
    return np.dot(a,b)/max(.001,np.linalg.norm(a)*np.linalg.norm(b))


def _edges(gray):
    blurred = cv2.GaussianBlur(gray,(0,0),4.)
    return np.stack([cv2.Sobel(blurred,cv2.CV_32F,1,0),cv2.Sobel(blurred,cv2.CV_32F,0,1)])


def _box(pts, width, height):
    # Mark the actual support of the matches, not an object silhouette.
    lo = np.maximum(0,pts.min(axis=0)-16).astype(int)
    hi = np.minimum([width,int(height*.8)],pts.max(axis=0)+16).astype(int)
    x,y = lo
    r,b = hi
    region = [round(float(v),6) for v in (x/width,y/height,(r-x)/width,(b-y)/height)]
    return (slice(y,b),slice(x,r)),region


def _match(image, reference):
    """Require consistent geometry, broad support and similar underlying pixels."""
    if image.shape!=reference.shape or min(image.shape)<100:
        return None
    h,w = image.shape
    a,b = _features(image),_features(reference)
    if a is None or b is None:
        return None
    (x,dx),(y,dy) = a,b
    matcher = cv2.BFMatcher()
    pairs = matcher.knnMatch(dx,dy,k=2)
    reverse = matcher.match(dy,dx)
    choices = [(m.queryIdx,m.trainIdx) for m,n in pairs
               if m.distance<.86*n.distance and reverse[m.trainIdx].trainIdx==m.queryIdx]
    if len(choices)<14:
        return None
    i,j = np.asarray(choices).T
    src,dst = x[i],y[j]
    # A single high-contrast corner can produce many differently oriented
    # descriptors. Count it just once prior to fitting the transformation.
    _,unique = np.unique(np.round(src/7),axis=0,return_index=True)
    src,dst = src[unique],dst[unique]
    if len(src)<14:
        return None
    affine,mask = cv2.estimateAffine2D(src,dst,method=cv2.RANSAC,
        ransacReprojThreshold=6.,maxIters=7500)
    if affine is None or mask.sum()<14 or not np.isfinite(affine).all():
        return None
    linear = affine[:,:2]
    large,small = np.linalg.svd(linear,compute_uv=False)
    if (np.linalg.det(linear)<=0 or small<.38 or large>2.65 or large>1.42*small
            or abs(math.atan2(linear[1,0],linear[0,0]))>.47):
        return None
    src,dst = src[mask.ravel()!=0],dst[mask.ravel()!=0]
    if not _spread(src,w,h) or not _spread(dst,w,h):
        return None
    roi,box = _box(src,w,h)
    roi_b,box_b = _box(dst,w,h)
    # Repeated slide titles, white cards and flat background templates can
    # have many identical keypoints. Reject predominantly flat matches.
    for patch in (image[roi],reference[roi_b]):
        hist = np.bincount(patch.ravel()//8,minlength=32)
        if hist.max()>.62*patch.size or patch.std()<13:
            return None
    warped = cv2.warpAffine(reference,affine,(w,h),
        flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP,borderMode=cv2.BORDER_REPLICATE)
    a,b = image[roi],warped[roi]
    if _correlation(a,b)<.64 or _correlation(_edges(a),_edges(b))<.25:
        return None
    return dict(region=box,reference_region=box_b,points=len(src))


def check(pid, body):
    """Compare two file-local times in one registered video, on demand only."""
    if not isinstance(body,dict) or set(body)!=_FIELDS:
        raise ValueError('请选择工程视频和两个画面时间')
    at,ref = body['at'],body['reference']
    if any(type(v) not in (float,int) or not 0<=v<=1e8 for v in (at,ref)):
        raise ValueError('画面时间应为有效的非负秒数')
    item = picture_check.target(core.get_project(pid),body['source'],body['id'])
    path = item['path']
    result = dict(at=at,reference=ref,matched=False,region=None,reference_region=None,points=0)
    try:
        stamp = core.fingerprint(path)
        meta = media.probe(path)
    except (ValueError,OSError):
        return dict(result,reason='无法读取该视频，请核对素材。')
    fps,duration = meta['fps'],meta['duration']
    if not (1<=fps<=240 and math.isfinite(duration) and duration>0):
        return dict(result,reason='缺少可用的帧率或时长，请换用预览片。')
    if max(at,ref)>=duration:
        raise ValueError('画面时间超出这份视频的时长')
    if abs(at-ref)<1/fps:
        return dict(result,reason='两个位置相距不到一帧，请换一处参考画面。')
    try:
        frames = [_frame(path,t,fps) for t in (at,ref)]
        hit = _match(*frames)
    except (cv2.error,OSError,ValueError,np.linalg.LinAlgError):
        return dict(result,reason='未能完成抽帧比对，请在播放器中手动核对。')
    current = picture_check.target(core.get_project(pid),body['source'],body['id'])
    if core.fingerprint(current['path'])!=stamp:
        raise ValueError('比对期间视频已变化，请刷新后重试')
    if not hit:
        return dict(result,reason='两帧缺少可靠的共同纹理。裁切、换角度或遮挡也会影响匹配，请看原画面确认。')
    result.update(hit)
    return dict(result,matched=True,reason=f'两个框内有 {hit["points"]} 处特征位置对应。也可能来自相同背景，请目视核对主体。')
