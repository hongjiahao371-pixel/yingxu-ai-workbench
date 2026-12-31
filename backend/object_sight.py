"""Local, reference-conditioned object localization. No source metadata is used.

Coarse correlation proposes locations at several scales. Sparse Lucas-Kanade
tracks inside each proposed patch yield a similarity transform via RANSAC.
Intensity and directional edge agreement recheck the aligned object. The
reported match strength is a heuristic, not a calibrated probability.
"""
import base64
from functools import lru_cache

import cv2
import numpy as np


def _edges(gray):
    smooth = cv2.GaussianBlur(gray, (5, 5), 1.1)
    return np.stack([cv2.Sobel(smooth, cv2.CV_32F, i, 1-i) for i in (0, 1)], axis=-1)


@lru_cache(maxsize=96)
def _prepare(encoded, width, height):
    if not encoded or len(encoded) > 131072:
        return None
    ref = cv2.imdecode(np.frombuffer(base64.b64decode(encoded, validate=True), np.uint8),
                       cv2.IMREAD_GRAYSCALE)
    if ref is None or min(ref.shape) < 12 or max(ref.shape) > 512:
        return None
    pts = cv2.goodFeaturesToTrack(ref, 60, .003, 4, blockSize=5)
    if pts is None or len(pts) < 5:
        return None
    scales = []
    for scale in (1, 1.13, 1.28, 1.45, 1.65, .88, .76):
        w, h = round(width*scale/5), round(height*scale/5)
        if 7 <= w <= 140 and 7 <= h <= 84:
            scales.append(cv2.resize(ref, (w, h), interpolation=cv2.INTER_AREA))
    return ref, pts, _edges(ref), scales


def _propose(small, scales):
    best = (0., None)
    for template in scales:
        result = cv2.matchTemplate(small, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(result)
        if score > best[0]:
            h, w = template.shape
            best = score, ((x-6)*5, (y-6)*5, w*5, h*5)
    return best


def _verify(gray, rect, ref, points, edges, ratios):
    x, y, w, h = rect
    rh, rw = ref.shape
    initial = np.float32([[w/rw, 0, x], [0, h/rh, y]])
    flags = cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR
    trial = cv2.warpAffine(gray, initial, (rw, rh), flags=flags, borderMode=cv2.BORDER_REPLICATE)
    tracked, ok, err = cv2.calcOpticalFlowPyrLK(
        ref, trial, points, None, winSize=(15, 15), maxLevel=2,
        criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 15, .03))
    keep = ((ok > 0) & (err < 34)).ravel()
    if keep.sum() < 5:
        return None
    src = points[keep]
    transform, mask = cv2.estimateAffinePartial2D(
        src, tracked[keep], method=cv2.RANSAC, ransacReprojThreshold=2.5, maxIters=100)
    if transform is None or mask.sum() < max(5, len(points)*.25):
        return None
    anchors = src[mask.ravel() > 0].reshape(-1, 2)
    if np.ptp(anchors[:, 0]) < .2*rw or np.ptp(anchors[:, 1]) < .12*rh:
        return None
    if not .83 <= transform[0, 0] <= 1.18 or abs(transform[1, 0]) > .16:
        return None
    matrix = initial[:, :2] @ transform
    matrix[:, 2] += initial[:, 2]
    aligned = cv2.warpAffine(gray, matrix, (rw, rh), flags=flags, borderMode=cv2.BORDER_REPLICATE)
    corr = float(cv2.matchTemplate(aligned, ref, cv2.TM_CCOEFF_NORMED)[0, 0])
    if corr < .69:
        return None
    detail = float(cv2.matchTemplate(_edges(aligned), edges, cv2.TM_CCORR_NORMED)[0, 0])
    if detail < .32:
        return None
    score = .58*corr + .30*detail + .12*len(anchors)/len(points)
    if score < .65:
        return None
    l, t, r, b = ratios
    corners = np.array([[l, t], [r, t], [r, b], [l, b]]) * [rw, rh]
    mapped = (corners @ matrix[:, :2].T + matrix[:, 2]) / [640, 360]
    box = np.clip([*mapped.min(axis=0), *mapped.max(axis=0)], 0, 1)
    if box[2] - box[0] < .04 or box[3] - box[1] < .07:
        return None
    return round(min(1., score), 4), box.round(5).tolist()


def locate(images, library):
    """Return one strongest normalized XYXY detection per supported kind, or []."""
    groups = {}
    for row in (library or {}).get('references', []):
        try:
            kind = row['kind']
            x, y, r, b = row['region']
            w, h = r-x, b-y
            if not isinstance(kind, str) or not kind or not (0 < w <= 640 and 0 < h <= 360):
                continue
            prepared = _prepare(row['gray'], w, h)
            ratios = (np.asarray(row['box'], dtype=float) - [x, y, x, y]) / [w, h, w, h]
            if prepared and ratios.shape == (4,) and np.isfinite(ratios).all():
                groups.setdefault(kind, []).append((*prepared, ratios))
        except (KeyError, TypeError, ValueError, cv2.error):
            continue
    result = []
    for image in images:
        detections = []
        result.append(detections)
        if image is None or not groups:
            continue
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        if gray.shape != (360, 640):
            gray = cv2.resize(gray, (640, 360), interpolation=cv2.INTER_AREA)
        small = cv2.resize(gray, (128, 72), interpolation=cv2.INTER_AREA)
        small = cv2.copyMakeBorder(small, 6, 6, 6, 6, cv2.BORDER_REPLICATE)
        for kind, refs in groups.items():
            proposals = [(*_propose(small, item[3]), item) for item in refs]
            best = None
            for ncc, rect, (ref, pts, edges, _, ratios) in sorted(
                    proposals, key=lambda p: p[0], reverse=True)[:4]:
                if ncc < .58:
                    break
                candidate = _verify(gray, rect, ref, pts, edges, ratios)
                if candidate and (not best or candidate[0] > best[0]):
                    best = candidate
                    if best[0] >= .91:
                        break
            if best:
                detections.append(dict(kind=kind, box=best[1], score=best[0]))
    return result
