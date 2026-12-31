"""Cinematic compositing engine: hero titles, text-behind-subject masking,
keyframed lighting/spotlights, and refined subtitle typography.
"""
from __future__ import annotations

import hashlib
import math
import os
import re
import threading
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import core

_REMBG_LOCK = threading.Lock()
_REMBG_SESSION = None
_REMBG_MODEL = 'u2netp'  # Lightweight 4.7MB model, crisp product & subject edges

_FONT_MAP = {
    'bold': (
        'C:/Windows/Fonts/HarmonyOS_Sans_SC_Bold.ttf',
        'C:/Windows/Fonts/msyhbd.ttc',
        'C:/Windows/Fonts/NotoSansSC-VF.ttf',
    ),
    'regular': (
        'C:/Windows/Fonts/HarmonyOS_Sans_SC_Regular.ttf',
        'C:/Windows/Fonts/msyh.ttc',
        'C:/Windows/Fonts/NotoSansSC-VF.ttf',
    ),
    'serif': (
        'C:/Windows/Fonts/NotoSerifSC-VF.ttf',
        'C:/Windows/Fonts/HarmonyOS_Sans_SC_Bold.ttf',
        'C:/Windows/Fonts/msyhbd.ttc',
    ),
}


def load_font(style: str = 'bold', size: int = 48):
    size = max(14, int(round(size)))
    for candidate in _FONT_MAP.get(style, _FONT_MAP['bold']):
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size)
            except OSError:
                continue
    return ImageFont.load_default()


def hex_rgb(code: str | None, default: tuple[int, int, int] = (255, 255, 255)) -> tuple[int, int, int]:
    if not isinstance(code, str) or len(code) != 7 or not code.startswith('#'):
        return default
    try:
        return (int(code[1:3], 16), int(code[3:5], 16), int(code[5:7], 16))
    except ValueError:
        return default


def _ease_out_cubic(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return 1.0 - (1.0 - x) ** 3


def _interp_keyframes(kfs: list[dict], t: float, default: float = 1.0) -> float:
    if not kfs:
        return default
    pts = sorted(kfs, key=lambda item: float(item['t']))
    if t <= float(pts[0]['t']):
        return float(pts[0]['value'])
    if t >= float(pts[-1]['t']):
        return float(pts[-1]['value'])
    for i in range(len(pts) - 1):
        t0, v0 = float(pts[i]['t']), float(pts[i]['value'])
        t1, v1 = float(pts[i + 1]['t']), float(pts[i + 1]['value'])
        if t0 <= t <= t1:
            if t1 <= t0:
                return v1
            u = (t - t0) / (t1 - t0)
            ease = 0.5 - 0.5 * math.cos(math.pi * u)
            return v0 + (v1 - v0) * ease
    return default


def apply_lighting(rgb: np.ndarray, lighting: dict | None, local_t: float) -> np.ndarray:
    """Apply keyframed brightness, directional spotlight dimming, vignette, contrast, and warmth."""
    if not lighting:
        return rgb
    arr = rgb.astype(np.float32)
    h, w = arr.shape[:2]

    # 1. Contrast (gentle S-curve preserving black/white endpoints) & warmth
    contrast = float(lighting.get('contrast', 1.0))
    if abs(contrast - 1.0) > 1e-3:
        nrm = np.clip(arr / 255.0, 0.0, 1.0)
        strength = max(-0.5, min(0.5, (contrast - 1.0) * 0.45))
        nrm = np.clip(nrm - strength * np.sin(2.0 * math.pi * nrm) * 0.22, 0.0, 1.0)
        arr = nrm * 255.0

    warmth = float(lighting.get('warmth', 0.0))
    if abs(warmth) > 1e-3:
        arr[:, :, 0] *= (1.0 + warmth * 0.25)
        arr[:, :, 2] *= (1.0 - warmth * 0.25)

    # 2. Keyframed global brightness (e.g. dark silhouette -> reveal)
    bkf = lighting.get('brightness_keyframes')
    if bkf:
        mul = _interp_keyframes(bkf, local_t, 1.0)
        arr *= max(0.0, min(2.5, mul))

    # 3. Directional spotlight (dim left or right side softly to emphasize one product)
    spot = lighting.get('spotlight')
    if isinstance(spot, dict) and spot.get('side', 'none') != 'none':
        s_start = float(spot.get('start', 0.0))
        s_end = float(spot.get('end', 9999.0))
        fade = max(0.05, float(spot.get('fade', 0.35)))
        if s_start <= local_t <= s_end:
            env = min(1.0, (local_t - s_start) / fade, (s_end - local_t) / fade)
            dim = float(spot.get('dim_other', 0.38))
            side = spot['side']
            xs = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
            if side == 'left':
                # Bright on left (0..0.48), smoothly dim right (0.52..1.0)
                t_mask = np.clip((xs - 0.44) / 0.14, 0.0, 1.0)
                gain = 1.0 - env * (1.0 - dim) * t_mask
            elif side == 'right':
                t_mask = np.clip((0.56 - xs) / 0.14, 0.0, 1.0)
                gain = 1.0 - env * (1.0 - dim) * t_mask
            elif side == 'center':
                dist = np.abs(xs - 0.5) * 2.0
                t_mask = np.clip((dist - 0.35) / 0.45, 0.0, 1.0)
                gain = 1.0 - env * (1.0 - dim) * t_mask
            else:
                gain = np.ones((1, w), dtype=np.float32)
            arr *= gain[:, :, None]

    # 4. Cinematic radial vignette
    vig = float(lighting.get('vignette', 0.0))
    if vig > 1e-3:
        yy, xx = np.ogrid[:h, :w]
        nx = (xx - w * 0.5) / (w * 0.5)
        ny = (yy - h * 0.5) / (h * 0.5)
        r2 = np.clip(nx * nx + ny * ny, 0.0, 2.0)
        v_mask = np.clip(1.0 - vig * 0.45 * np.maximum(0.0, r2 - 0.35), 0.15, 1.0).astype(np.float32)
        arr *= v_mask[:, :, None]

    return np.clip(np.round(arr), 0, 255).astype(np.uint8)


def _fallback_subject_mask(rgb: np.ndarray) -> np.ndarray:
    """Offline GrabCut fallback when rembg weights are unavailable."""
    h, w = rgb.shape[:2]
    scale = min(1.0, 320.0 / max(w, h))
    sw, sh = max(32, int(round(w * scale))), max(32, int(round(h * scale)))
    small = cv2.resize(rgb, (sw, sh), interpolation=cv2.INTER_AREA)
    mask = np.zeros((sh, sw), np.uint8)
    rect = (int(sw * 0.12), int(sh * 0.10), int(sw * 0.76), int(sh * 0.85))
    bgd = np.zeros((1, 65), np.float64)
    fgd = np.zeros((1, 65), np.float64)
    try:
        cv2.grabCut(small, mask, rect, bgd, fgd, 3, cv2.GC_INIT_WITH_RECT)
        fg = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
    except Exception:
        fg = np.zeros((sh, sw), np.uint8)
    fg = cv2.GaussianBlur(fg, (5, 5), 0)
    return cv2.resize(fg, (w, h), interpolation=cv2.INTER_LINEAR)


def subject_alpha_mask(rgb: np.ndarray, cache_dir: Path | None = None, cache_key: str | None = None) -> np.ndarray:
    """Compute a soft 0..255 foreground subject alpha mask for Text-Behind-Subject."""
    if cache_dir is not None and cache_key:
        cache_dir.mkdir(parents=True, exist_ok=True)
        cached = cache_dir / f'{cache_key}.png'
        if cached.is_file():
            m = cv2.imread(str(cached), cv2.IMREAD_GRAYSCALE)
            if m is not None and m.shape[:2] == rgb.shape[:2]:
                return m

    h, w = rgb.shape[:2]
    # Run segmentation on a clean ~640px proxy for fast + smooth edges
    scale = min(1.0, 640.0 / max(w, h))
    sw, sh = max(64, int(round(w * scale))), max(64, int(round(h * scale)))
    small = cv2.resize(rgb, (sw, sh), interpolation=cv2.INTER_AREA)

    alpha: np.ndarray | None = None
    try:
        global _REMBG_SESSION
        with _REMBG_LOCK:
            # The Python installation can be read-only. Give Numba a writable
            # cache before importing rembg/pymatting. Respect a configured path.
            if not os.environ.get('NUMBA_CACHE_DIR'):
                folder=core.DATA/'cache'/'numba'
                folder.mkdir(parents=True,exist_ok=True)
                os.environ['NUMBA_CACHE_DIR']=str(folder)
            import rembg
            if _REMBG_SESSION is None:
                _REMBG_SESSION = rembg.new_session(_REMBG_MODEL)
            out = rembg.remove(Image.fromarray(small), session=_REMBG_SESSION, only_mask=True)
            alpha = np.asarray(out, dtype=np.uint8)
            if alpha.ndim == 3:
                alpha = alpha[:, :, 0]
    except Exception:
        alpha = None

    if alpha is None or alpha.size == 0:
        alpha_full = _fallback_subject_mask(rgb)
    else:
        # Gently feather 1px to avoid jagged cutout halos
        alpha = cv2.GaussianBlur(alpha, (3, 3), 0)
        alpha_full = cv2.resize(alpha, (w, h), interpolation=cv2.INTER_LINEAR)

    if cache_dir is not None and cache_key:
        try:
            cv2.imwrite(str(cache_dir / f'{cache_key}.png'), alpha_full)
        except OSError:
            pass
    return alpha_full


def _draw_spaced_text(draw: ImageDraw.ImageDraw, text: str, cx: float, cy: float, font, fill, letter_spacing: float = 0.0):
    if letter_spacing <= 0.1 or len(text) <= 1:
        draw.text((cx, cy), text, font=font, fill=fill, anchor='mm')
        return
    widths = [draw.textlength(ch, font=font) for ch in text]
    total_w = sum(widths) + letter_spacing * (len(text) - 1)
    x = cx - total_w / 2.0
    for ch, cw in zip(text, widths):
        draw.text((x + cw / 2.0, cy), ch, font=font, fill=fill, anchor='mm')
        x += cw + letter_spacing


def paint_hero_titles(
    im: Image.Image,
    titles: list[dict],
    local_t: float,
    scene_dur: float,
    scale_ref: float,
    *,
    mask_cache_dir: Path | None = None,
    scene_id: str = '',
    frame_index: int = 0,
    mask_stride: int = 6,
    mask_memo: dict | None = None,
) -> Image.Image:
    """Render cinematic large titles, optionally tucked behind the foreground subject."""
    if not titles:
        return im
    w, h = im.size
    active = []
    for item in titles:
        t0 = float(item.get('start', 0.0))
        t1 = float(item.get('end', scene_dur))
        if t0 <= local_t < t1:
            active.append((item, t0, t1))
    if not active:
        return im

    behind_items = [(it, t0, t1) for (it, t0, t1) in active if it.get('behind_subject')]
    front_items = [(it, t0, t1) for (it, t0, t1) in active if not it.get('behind_subject')]

    def render_layer(items) -> Image.Image:
        layer = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        for item, t0, t1 in items:
            dur = max(0.05, t1 - t0)
            el = local_t - t0
            rem = t1 - local_t
            fade_in = min(1.0, el / 0.28)
            fade_out = min(1.0, rem / 0.22)
            base_op = float(item.get('opacity', 0.92)) * min(fade_in, fade_out)
            if base_op <= 0.01:
                continue

            anim = item.get('animation', 'slide_up')
            ease = _ease_out_cubic(el / 0.36)
            size_mul = float(item.get('size', 2.2))
            if anim == 'scale_in':
                size_mul *= (0.90 + 0.10 * ease)

            px_size = max(24, int(round(68 * size_mul * scale_ref)))
            font = load_font(item.get('font', 'bold'), px_size)
            cx = float(item.get('x', 0.5)) * w
            cy = float(item.get('y', 0.22)) * h
            if anim == 'slide_up':
                cy += (1.0 - ease) * 32.0 * scale_ref

            rgb = hex_rgb(item.get('color'), (255, 255, 255))
            spacing = float(item.get('letter_spacing', 0.0)) * scale_ref
            text = str(item['text'])

            # Optional soft drop shadow
            shadow = float(item.get('shadow', 0.35))
            if shadow > 0.01:
                sh_layer = Image.new('RGBA', (w, h), (0, 0, 0, 0))
                sd = ImageDraw.Draw(sh_layer)
                sa = int(round(200 * shadow * base_op))
                _draw_spaced_text(sd, text, cx, cy + 6 * scale_ref, font, (0, 0, 0, sa), spacing)
                sh_layer = sh_layer.filter(ImageFilter.GaussianBlur(radius=max(2, int(round(10 * scale_ref)))))
                layer = Image.alpha_composite(layer, sh_layer)

            # Optional soft glow (matches bright luminous hero titles)
            glow = float(item.get('glow', 0.25))
            if glow > 0.01:
                gl_layer = Image.new('RGBA', (w, h), (0, 0, 0, 0))
                gd = ImageDraw.Draw(gl_layer)
                ga = int(round(190 * glow * base_op))
                _draw_spaced_text(gd, text, cx, cy, font, (*rgb, ga), spacing)
                gl_layer = gl_layer.filter(ImageFilter.GaussianBlur(radius=max(3, int(round(14 * scale_ref)))))
                layer = Image.alpha_composite(layer, gl_layer)

            # Crisp main glyph
            fg_layer = Image.new('RGBA', (w, h), (0, 0, 0, 0))
            fd = ImageDraw.Draw(fg_layer)
            fa = int(round(255 * base_op))
            _draw_spaced_text(fd, text, cx, cy, font, (*rgb, fa), spacing)

            # Optional subtitle beneath hero title
            sub = str(item.get('subtitle', '')).strip()
            if sub:
                sub_font = load_font('regular', max(18, int(round(px_size * 0.32))))
                sub_y = cy + px_size * 0.68
                _draw_spaced_text(fd, sub, cx, sub_y, sub_font, (*rgb, int(round(220 * base_op))), spacing * 0.4)

            if anim == 'blur_in' and ease < 0.99:
                rad = max(0.5, (1.0 - ease) * 12.0 * scale_ref)
                fg_layer = fg_layer.filter(ImageFilter.GaussianBlur(radius=rad))

            layer = Image.alpha_composite(layer, fg_layer)
        return layer

    orig_rgb = np.asarray(im, dtype=np.uint8)
    result = im.convert('RGBA')

    if behind_items:
        behind_layer = render_layer(behind_items)
        # Bucket mask every `mask_stride` frames to keep 4K/1080p renders fast on smooth pans
        bucket = (frame_index // max(1, mask_stride)) * max(1, mask_stride)
        memo_key = (scene_id, bucket)
        alpha_mask = None
        if mask_memo is not None and memo_key in mask_memo:
            alpha_mask = mask_memo[memo_key]
        else:
            fp = hashlib.sha256(f'{scene_id}|{bucket}|{w}x{h}'.encode()).hexdigest()[:16] if scene_id else None
            alpha_mask = subject_alpha_mask(orig_rgb, cache_dir=mask_cache_dir, cache_key=fp)
            if mask_memo is not None:
                mask_memo[memo_key] = alpha_mask

        # Composite: original background -> hero title -> original foreground subject via alpha mask
        with_title = Image.alpha_composite(result, behind_layer)
        fg_rgba = Image.fromarray(orig_rgb).convert('RGBA')
        fg_rgba.putalpha(Image.fromarray(alpha_mask))
        result = Image.alpha_composite(with_title, fg_rgba)

    if front_items:
        front_layer = render_layer(front_items)
        result = Image.alpha_composite(result, front_layer)

    return result.convert('RGB')


def format_caption_text(text: str, strip_punctuation: bool = False) -> str:
    if not strip_punctuation:
        return text
    cleaned = re.sub(r'[，。、！？；：,.!?;:]+', ' ', text)
    return re.sub(r'\s{2,}', ' ', cleaned).strip()


def draw_clean_caption(im: Image.Image, text: str, w: int, h: int, scale_ref: float, cstyle: dict | None) -> Image.Image:
    """Clean, restrained commercial subtitle style (no heavy box, crisp shadow, optional punctuation stripping)."""
    cstyle = cstyle or {}
    strip_punc = bool(cstyle.get('strip_punctuation', True))
    text = format_caption_text(text, strip_punc)
    if not text:
        return im

    pos_map = {'bottom': 0.928, 'lower_third': 0.80, 'center': 0.50, 'top': 0.14}
    y_ratio = float(cstyle['y']) if 'y' in cstyle else pos_map.get(cstyle.get('position', 'bottom'), 0.928)
    font_size = max(18, int(round(float(cstyle.get('font_size', 40)) * scale_ref)))
    font = load_font(cstyle.get('font', 'bold'), font_size)

    draw = ImageDraw.Draw(im)
    lines: list[str] = []
    line = ''
    for ch in text:
        if ch == '\n' or draw.textlength(line + ch, font=font) > w * 0.84:
            lines.append(line)
            line = '' if ch == '\n' else ch
        else:
            line += ch
    if line:
        lines.append(line)
    wrapped = '\n'.join(lines)

    cx, cy = w / 2.0, h * y_ratio
    rgb = hex_rgb(cstyle.get('color'), (252, 252, 253))

    # Subtle soft drop-shadow behind clean white text for readability on bright & dark scenes
    sh = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    sd.multiline_text((cx, cy + round(2 * scale_ref)), wrapped, font=font, fill=(0, 0, 0, 195), anchor='ms', align='center', spacing=6, stroke_width=max(1, round(1.5 * scale_ref)), stroke_fill=(0, 0, 0, 170))
    sh = sh.filter(ImageFilter.GaussianBlur(radius=max(1.5, 3.0 * scale_ref)))

    out = Image.alpha_composite(im.convert('RGBA'), sh)
    od = ImageDraw.Draw(out)
    od.multiline_text((cx, cy), wrapped, font=font, fill=(*rgb, 255), anchor='ms', align='center', spacing=6, stroke_width=max(1, round(1.2 * scale_ref)), stroke_fill=(12, 14, 18, 210))
    return out.convert('RGB')
