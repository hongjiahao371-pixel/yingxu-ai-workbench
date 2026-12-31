"""Shot matching on display-referred BGR frames. All detectors run locally.

The face detector locates a region, without identifying people. Matching uses
fixed sample pixels, so a correction cannot improve its score by pushing a
difficult color outside a hue key. Measurements are median per-shot statistics.
"""
from __future__ import annotations

from pathlib import Path
import hashlib
import threading

import cv2
import numpy as np


_LOCAL = threading.local()
_MODEL = Path(__file__).parent / "detectors" / "face_detection_yunet_2023mar.onnx"
_MODEL_SHA = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"


def _detector():
    # OpenCV networks are mutable (input shape and buffers). Avoid sharing one
    # between the HTTP worker threads. An unavailable model means no face claim.
    if not hasattr(_LOCAL, "net"):
        _LOCAL.net = None
        try:
            raw = _MODEL.read_bytes()
            if hashlib.sha256(raw).hexdigest() == _MODEL_SHA:
                try:
                    _LOCAL.net = cv2.FaceDetectorYN.create(
                        "onnx", list(raw), [], (480, 270), .81, .3, 80)
                except (TypeError, cv2.error):
                    _LOCAL.net = cv2.FaceDetectorYN.create(
                        str(_MODEL), "", (480, 270), .81, .3, 80)
        except (OSError, AttributeError, TypeError, cv2.error):
            pass
        if _LOCAL.net is None:
            path = Path(getattr(getattr(cv2, "data", None), "haarcascades", "")) / "haarcascade_frontalface_default.xml"
            if path.is_absolute() and path.is_file():
                try:
                    cascade = cv2.CascadeClassifier(str(path))
                    if not cascade.empty():
                        _LOCAL.net = cascade
                except (cv2.error, AttributeError):
                    pass
    return _LOCAL.net


def _reduce(img):
    if (not isinstance(img, np.ndarray) or img.dtype != np.uint8 or
            img.ndim != 3 or img.shape[2] != 3 or min(img.shape[:2]) < 8):
        raise ValueError("匹配需要有效的 8 位 BGR 画面")
    h, w = img.shape[:2]
    if max(h, w) > 480:
        scale = 480 / max(h, w)
        img = cv2.resize(img, (max(8, round(w * scale)), max(8, round(h * scale))),
                         interpolation=cv2.INTER_AREA)
    return np.ascontiguousarray(img)


def find_face(bgr):
    """Return normalized ellipse geometry for the main face, or None."""
    img = _reduce(bgr)
    h, w = img.shape[:2]
    net = _detector()
    if net is None or min(w, h) < 32:
        return None
    try:
        if hasattr(net, "setInputSize"):
            net.setInputSize((w, h))
            det = net.detect(img)[1]
            if det is None:
                return None
            boxes = det[:, :4]
        else:
            boxes = net.detectMultiScale(
                cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), 1.1, 6, minSize=(30, 30))
    except cv2.error:
        return None
    valid = [(float(x), float(y), float(a), float(b)) for x, y, a, b in boxes
             if a >= .05*w and b >= .08*h and a*b >= 325 and .42 < a/b < 1.4
             and 0 < x + a/2 < w and 0 < y + b/2 < h]
    if not valid:
        return None
    x, y, a, b = max(valid, key=lambda q: q[2]*q[3])
    return dict(cx=round((x+a/2)/w, 6), cy=round((y+b/2)/h, 6),
                rx=round(.54*a/w, 6), ry=round(.55*b/h, 6))


def _group(inp):
    if isinstance(inp, np.ndarray) and inp.ndim == 3:
        inp = [inp]
    if (not isinstance(inp, (tuple, list, np.ndarray))
            or (isinstance(inp, np.ndarray) and inp.ndim != 4)
            or not 1 <= len(inp) <= 12):
        raise ValueError("每个镜头需提供 1 到 12 帧采样")
    result = []
    for frame in inp:
        bgr = _reduce(frame)
        h, w = bgr.shape[:2]
        y, cr, cb = cv2.split(cv2.cvtColor(bgr, cv2.COLOR_BGR2YCrCb))
        face = find_face(bgr)
        skin = np.zeros_like(y, dtype=bool)
        if face:
            yy, xx = np.ogrid[:h, :w]
            dist = (((xx / w - face["cx"]) / face["rx"])**2
                    + ((yy / h - face["cy"]) / face["ry"])**2)
            skin = ((dist < .71) & (cr > 130) & (cr < 187) & (cb >= 78)
                    & (cb < 133) & (y >= 42) & (y < 240))
        chroma = (cr.astype(np.float32)-128)**2 + (cb.astype(np.float32)-128)**2
        neutral = ((y >= 125) & (y < 244) & (chroma < 18**2)
                   & (np.max(bgr, axis=2) < 253))
        # Prefer flat white/gray areas to highly textured reflective edges.
        smooth = cv2.erode(neutral.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
        if smooth.mean() > .012:
            neutral = smooth
        q = np.percentile(y, [3, 25, 50, 75, 97])
        tone = cv2.resize(y, (8, 6), interpolation=cv2.INTER_AREA).astype(float)
        tone -= tone.mean()
        color = cv2.resize(cv2.merge([cr, cb]), (4, 3), interpolation=cv2.INTER_AREA).astype(float)
        result.append(dict(bgr=bgr, skin=skin, neutral=neutral, face=face,
                           q=q, tone=tone, color=color))
    return result


def _measure(shot, mode, cfg=None):
    from .layer_color import Processor
    grade = Processor(cfg) if cfg else None
    rows = []
    for item in shot:
        raw = item["bgr"]
        pic = grade(raw) if grade else raw
        ycc = cv2.cvtColor(pic, cv2.COLOR_BGR2YCrCb)
        y = ycc[:, :, 0]
        mask = item[mode]
        if not np.any(mask):
            continue
        mid = np.percentile(ycc[mask], [28, 50, 72], axis=0).mean(axis=0)
        black, white = np.percentile(y, [3, 97])
        # Track white and black clipping separately; one can't cancel the other.
        clip = np.mean(y >= 251)
        crush = np.mean(y <= 2)
        rows.append([mid[0], mid[1]-128, mid[2]-128, black, white, clip, crush])
    if not rows:
        return {}, []
    values = np.median(rows, axis=0)
    summary = {key: round(float(value), 5) for key, value in zip(
        ("y", "cr", "cb", "black", "white", "clip", "crush"), values)}
    return summary, np.array(rows)


def _gap(a, b):
    # Weighted display-referred channel distance, not a CIE Delta E metric.
    return round(float(np.linalg.norm([
        (a[k]-b[k])*w for k, w in zip(
            ("y", "cr", "cb", "black", "white"), (1., 2., 2., .15, .20))])), 3)


def _possible(rows, key):
    minimum = .0085 if key == "skin" else .016
    return [x for x in rows if x[key].mean() >= minimum]


def _similarity(ref, target):
    def gap(k):
        a = np.median([f[k] for f in ref], axis=0)
        b = np.median([f[k] for f in target], axis=0)
        return float(np.mean(np.abs(a-b)))
    q, tone, chroma = (gap(k) for k in ("q", "tone", "color"))
    penalty = q/155 + tone/145 + chroma/58
    score = round(max(0, 1-penalty), 3)
    return score, q < 36 and tone < 45 and chroma < 15 and score >= .51


def _trial_params(ref, src, mode):
    # Restrained correction in output space. Test several mixes of exposure and
    # zone controls, then remeasure the actual renderer on the same pixels.
    dy = ref["y"] - src["y"]
    dr = ref["cr"] - src["cr"]
    db = ref["cb"] - src["cb"]
    face = mode == "skin"
    opts = {}
    if face:
        opts["skin"] = 65
    limit = 13 if face else 22
    temp = (dr - db)*2.8
    tint = (dr + db)*2.4
    if face and abs(temp)+abs(tint) > 2:
        temp *= 1.35
        tint *= 1.35
    ev = dy / max(28, .32 * src["y"])
    def clamp(x, n):
        return round(float(np.clip(x, -n, n)), 3)
    for strength, mix in ((.85, 1.), (.6, 1.), (1., .45), (.8, .15), (.35, .5)):
        cfg = dict(opts)
        cfg["temp"] = clamp(temp*strength, limit)
        cfg["tint"] = clamp(tint*strength, limit)
        cfg["exposure"] = clamp(ev*mix*strength, .30)
        # Use local tonal zones when an EV-only adjustment affects the extremes.
        zone = "shadows" if src["y"] < 116 else "highlights"
        cfg[zone] = clamp(dy*(1-mix)*strength*2.65, 25)
        if face and src["white"] > 220 and dy > 0:
            cfg["highlights"] = clamp(-cfg["exposure"]*38, 14)
        yield {k: v for k,v in cfg.items() if v != 0}


def match(reference, target, mode="auto"):
    """Suggest a bounded absolute look. Unaccepted suggestions never carry a look.

    Each argument is one BGR frame or 1–12 samples in timeline order. 'score'
    estimates scene similarity, not correctness or a probability. 'clip' and
    'crush' are fractions. 'delta' measures remaining distance to the reference.
    """
    if not isinstance(mode, str) or mode not in ("auto", "skin", "neutral"):
        raise ValueError("模式应为 auto、skin 或 neutral")
    ref, src = _group(reference), _group(target)
    score, similar = _similarity(ref, src)
    out = dict(cfg={}, mode=mode, score=score, accepted=False, reference={},
               before={}, after={})
    def reject(reason):
        return dict(out, reason=reason)
    face_ref, face_src = (_possible(g, "skin") for g in (ref, src))
    if mode == "auto":
        mode = "skin" if face_ref or face_src else "neutral"
        out["mode"] = mode
    a, b = ((face_ref, face_src) if mode == "skin" else
            (_possible(ref, "neutral"), _possible(src, "neutral")))
    if len(a)*2 <= len(ref) or len(b)*2 <= len(src):
        return reject("两镜缺少稳定的人脸肤色区域" if mode == "skin"
                      else "可用中性亮部太少，建议选择同一产品的其他角度")
    dst, r0 = _measure(a, mode)
    before, t0 = _measure(b, mode)
    before["delta"] = _gap(before, dst)
    out.update(reference=dst, before=before, after=before.copy())
    if not similar:
        return reject("场景明暗或色彩布局差异过大，保留原画")
    if min(dst["white"]-dst["black"], before["white"]-before["black"]) < 25:
        return reject("有效影调范围不足，无法可靠匹配")
    if abs(dst["y"] - before["y"]) > 49 or before["delta"] > 56:
        return reject("所需校正量过大，请先手动调整曝光与白平衡")
    for rows in (r0, t0):
        if np.median(np.abs(rows[:, 0]-np.median(rows[:, 0]))) > 16:
            return reject("镜头内亮度不稳定，请分切或改用其他参考")
    if mode == "skin":
        # Talking-head luma is noisy as a face turns or speaks. Disregard
        # brightness shifts smaller than the overlap of the central 80% of
        # each shot's observations. One frame alone gives weaker evidence.
        a0, a1 = np.percentile(r0[:, 0], [10, 90])
        b0, b1 = np.percentile(t0[:, 0], [10, 90])
        separation = max(a0 - b1, b0 - a1)
        floor = 4. if min(len(t0), len(r0)) == 1 else 1.5
        chroma_diff = np.hypot(dst["cr"]-before["cr"], dst["cb"]-before["cb"])
        if separation < floor and chroma_diff < 1.8:
            return reject("肤色接近，亮度差未超出人物动作波动，保留原画")
    if before["delta"] <= 1.0:
        return reject("两镜已经接近，保留原画")
    extra_frames = [x["bgr"] for x in src if not any(x is observed for observed in b)]
    best = before["delta"]
    for cfg in _trial_params(dst, before, mode):
        after, t1 = _measure(b, mode, cfg)
        # Guard each sampled frame, including outliers not used in the median.
        if np.any(t1[:, 5]-t0[:, 5] > .0035) or np.any(t1[:, 6]-t0[:, 6] > .008):
            continue
        if np.any(np.abs(t1[:, 0]-t0[:, 0]) > 22):
            continue
        if mode == "skin" and np.any(np.abs(t1[:, 1:3]-t0[:, 1:3]) > 4.2):
            continue
        if extra_frames:
            # A frame without a reliable subject is still part of the shot.
            from .layer_color import Processor
            processor = Processor(cfg)
            safe = True
            for raw in extra_frames:
                y0 = cv2.cvtColor(raw, cv2.COLOR_BGR2GRAY)
                y1 = cv2.cvtColor(processor(raw), cv2.COLOR_BGR2GRAY)
                if (np.mean(y1 >= 251)-np.mean(y0 >= 251) > .0035 or
                        np.mean(y1 <= 2)-np.mean(y0 <= 2) > .008):
                    safe = False
                    break
            if not safe:
                continue
        after["delta"] = _gap(after, dst)
        if after["delta"] < best:
            best = after["delta"]
            out.update(cfg=cfg, after=after)
    if best > before["delta"]*.95 or best > before["delta"]-.45:
        out.update(cfg={}, after=before.copy())
        return reject("安全范围内改善有限，保留原画")
    label = "人脸肤色" if mode == "skin" else "中性亮部"
    out.update(accepted=True, reason=f"{label}匹配，采样偏差 {before['delta']:.1f} → {best:.1f}")
    return out
