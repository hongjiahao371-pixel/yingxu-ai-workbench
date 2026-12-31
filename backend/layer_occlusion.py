"""Occlusion evidence measured at the tracked boundary, without a fixed palette."""
from __future__ import annotations
import cv2 as cv
import numpy as np
import math


def _clean(mask, op, size):
    n = len(mask)
    # Circular padding keeps the decision continuous at the 0/360 seam.
    padded = np.tile(mask.astype(np.uint8), 3)[:, None]
    return cv.morphologyEx(padded, op, np.ones((size, 1), np.uint8))[n:2*n, 0].astype(bool)


def _arc(visible):
    """Longest contiguous stroke, leaving clearance for the round cap."""
    n = len(visible)
    if visible.all():
        return [0, 360]
    ribbon = np.r_[0, visible, visible, 0].astype(np.int8)
    starts, ends = [np.flatnonzero(np.diff(ribbon) == k) for k in (1, -1)]
    if len(starts) == 0:
        return [0, 0]
    lengths = ends - starts
    j = int(lengths.argmax())
    if lengths[j] < 10:
        return [0, 0]
    a = int((starts[j] + 2) % n)
    return [a, a + int(lengths[j]) - 4]


def _read(gray, box, points, polarity):
    # Sample both sides of the rim in its own moving coordinate system.
    x, y = points(box, 360)
    ux, uy = x - np.float32(box[0]), y - np.float32(box[1])
    dist = np.maximum(.1, np.hypot(ux, uy))
    step = np.float32(max(1., min(6., .005 * min(box[2:4]))))
    radial = np.arange(-9, 9, dtype=np.float32)[:, None] * step
    band = cv.remap(gray, x + radial * (ux / dist), y + radial * (uy / dist),
                    cv.INTER_LINEAR, borderMode=cv.BORDER_REPLICATE).astype(np.float32)
    inside = np.median(band[:6], axis=0)
    contrast = (polarity * (band[3:13] - band[7:17])).max(axis=0)
    good = (x >= 0) & (y >= 0) & (x < gray.shape[1]) & (y < gray.shape[0])
    return inside, contrast, good


class RimVisibility:
    """An anchor-relative radial profile. Never learn the occluder as target."""

    def __init__(self, gray, box, points, polarity):
        self.points, self.polarity = points, polarity
        self.reference, self.edge, _ = _read(gray, box, points, polarity)
        self.strong = np.mean(self.edge > 15) > .23
        self.intensity = np.percentile(self.reference * polarity, 75)
        self.guide = max(12., float(np.percentile(self.edge, 75)))

    def measure(self, gray, box):
        value, edge, on_screen = _read(gray, box, self.points, self.polarity)
        if not self.strong:
            # A blank/flat seed has no defensible perimeter.
            return [0, 0]
        # Require edge loss as well as appearance change. A cast shadow lowers
        # luma while preserving the rim, unlike a passing foreground object.
        # Use the polarity of the chosen boundary, including dark interiors.
        delta = np.abs(value - self.reference)
        absent = (edge < np.maximum(10., .18 * self.edge)) & (delta > 24)
        collapsed = (edge < 7) & (self.edge > 20)
        # Texture on the occluder can itself have strong edges. Use relative
        # intensity, never a fixed white/dark subject threshold. A seed inside
        # a partial occlusion also gets a global contrast fallback.
        far = self.intensity - value * self.polarity
        foreign = (far > max(58., min(126., 1.2 * self.guide))) & (edge < .65 * self.guide)
        blocked = absent | collapsed | foreign | ~on_screen
        blocked = _clean(blocked, cv.MORPH_CLOSE, 7)
        blocked = _clean(blocked, cv.MORPH_OPEN, 7)
        return _arc(~blocked)


def stabilize(arcs):
    """Remove isolated angular jumps, without averaging across cut/clear frames."""
    result = list(arcs)
    for i, (a, b) in enumerate(arcs):
        if not 0 < b-a < 360:
            continue
        local = [(a, b)]
        for d in (-1, 1):
            for step in (1, 2):
                j = i + step*d
                if not 0 <= j < len(arcs):
                    break
                left, right = arcs[j]
                # Unwrap when a moving foreground crosses zero degrees.
                turn = round((a-left)/360)*360
                left, right = left+turn, right+turn
                if not 0 < right-left < 360 or max(abs(left-a), abs(right-b)) > 42:
                    break
                local.append((left, right))
        if len(local) < 3:
            continue
        l, r = np.median(local, axis=0)
        # Inset the endpoints a little to avoid glints on the foreground.
        l = round(float(l))+2
        r = round(float(r))-2
        result[i] = [l % 360, l % 360 + max(0, r-l)]
    return result


def keep_reveal(authored, measured):
    """Preserve a legacy draw-on intro. Regenerate subsequent visibility."""
    if not authored or len(authored) != len(measured) or authored[0][1]-authored[0][0] > .01:
        return measured
    i, last = 0, 0.
    for start, end in authored:
        span = end - start
        if span >= 359.99:
            break
        if start != authored[0][0] or span < last:
            return measured
        i += 1
        last = span
    if i == len(authored):
        return measured
    result = [list(a) for a in measured]
    for j in range(i):
        left, right = authored[j]
        a, b = measured[j]
        if b-a >= 359.99:
            result[j] = [left, right]
            continue
        # Only one contiguous arc per frame is available in the layer format.
        candidates = [(max(left,a+d), min(right,b+d)) for d in (-1080,-720,-360,0,360,720,1080)]
        p, q = max(candidates, key=lambda r:r[1]-r[0])
        result[j] = [p % 360, p % 360 + max(0, q-p)]
    return result


class TextureMemory:
    """Local template recovery when an overlay's tracked object passes behind another.

    Search only close to the last verified box. A peak with a similarly good
    alternative is unsafe; a new scene is handled by the caller's cut guard.
    """
    def __init__(self, gray, box):
        self.width, self.height = [max(8, min(96, int(v*.82))) for v in box[2:4]]
        self.key = self._sample(gray, box)
        self.current = self.key
        self.enabled = self.key.std() > 8 and min(box[2:4]) >= 12

    def _sample(self, gray, box, border=0):
        w,h = self.width,self.height
        u = (np.arange(w+2*border, dtype=np.float32)-(w+2*border-1)/2)*float(box[2]*.82/w)
        v = (np.arange(h+2*border, dtype=np.float32)-(h+2*border-1)/2)*float(box[3]*.82/h)
        a = math.radians(box[4])
        c,s = math.cos(a),math.sin(a)
        x = float(box[0])+c*u[None,:]-s*v[:,None]
        y = float(box[1])+s*u[None,:]+c*v[:,None]
        return cv.remap(gray,x,y,cv.INTER_LINEAR,borderMode=cv.BORDER_REPLICATE)

    def verify(self, gray, old, candidate, confidence):
        if not self.enabled:
            return candidate,confidence
        now = self._sample(gray,candidate)
        score = float(cv.matchTemplate(now,self.current,cv.TM_CCOEFF_NORMED)[0,0])
        if confidence >= .19 and score > .27:
            if score > .78 and confidence > .67 and now.std() > 8:
                self.current=now
            return candidate,min(confidence,.54) if score < .56 else confidence
        # Lost objects and impostors must not acquire new appearance templates.
        pad = round(.82*min(self.width,self.height))
        search = self._sample(gray,old,pad)
        similarity = cv.matchTemplate(search,self.current,cv.TM_CCOEFF_NORMED)
        if self.current is not self.key:
            similarity = np.maximum(similarity,cv.matchTemplate(search,self.key,cv.TM_CCOEFF_NORMED))
        _,peak,_,(x,y) = cv.minMaxLoc(similarity)
        if peak < .68:
            return old.copy(),0.
        radius = max(2,round(pad*.2))
        similarity[max(0,y-radius):y+radius+1,max(0,x-radius):x+radius+1] = -1
        if peak < float(similarity.max()) + .08:
            return old.copy(),0.
        du = (x-pad)*.82*old[2]/self.width
        dv = (y-pad)*.82*old[3]/self.height
        a = math.radians(old[4])
        result = old.copy()
        result[:2] += (du*math.cos(a)-dv*math.sin(a),du*math.sin(a)+dv*math.cos(a))
        return result,min(.85,peak*.86)
