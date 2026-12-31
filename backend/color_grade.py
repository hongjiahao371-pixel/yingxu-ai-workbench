"""Color science, Log-to-Rec.709 transforms, 3D LUT synthesis, and filmic grading.

All heavy per-pixel grading can be compiled into a single 33x33x33 tetrahedral
`.cube` LUT and executed inside FFmpeg's 16-bit RGB pipeline (`lut3d`) so 10-bit
camera footage (Sony S-Log3, DJI D-Log/D-Log M, Apple Log) is graded with zero
8-bit banding and zero per-frame Python overhead.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np

LOG_PROFILES = ('auto', 'none', 'slog3', 'dlog_m', 'dlog', 'apple_log', 'flat_auto')

COLOR_PRESETS: dict[str, dict[str, float]] = {
    'none': {},
    'neutral_rec709': {
        'sharpen': 0.15,
    },
    'clean_bright': {
        'exposure': 0.07,
        'contrast': 0.12,
        'shadows': 0.11,
        'highlights': 0.03,
        'whites': 0.08,
        'blacks': 0.02,
        'vibrance': 0.08,
        'sharpen': 0.28,
    },
    'studio_punch': {
        'exposure': 0.06,
        'contrast': 0.24,
        'shadows': 0.08,
        'highlights': 0.10,
        'whites': 0.15,
        'blacks': -0.04,
        'vibrance': 0.14,
        'sharpen': 0.35,
    },
    'cinematic_warm': {
        'exposure': 0.0,
        'contrast': 0.22,
        'shadows': -0.04,
        'highlights': -0.08,
        'temp': 0.14,
        'vibrance': 0.08,
        'sharpen': 0.18,
    },
    'filmic_soft': {
        'exposure': 0.06,
        'contrast': 0.10,
        'shadows': 0.18,
        'highlights': -0.14,
        'blacks': 0.08,
        'temp': 0.06,
        'vibrance': -0.04,
        'sharpen': 0.12,
    },
}

NUMERIC_BOUNDS: dict[str, tuple[float, float]] = {
    'exposure': (-2.0, 2.0),
    'contrast': (-1.0, 1.0),
    'highlights': (-1.0, 1.0),
    'shadows': (-1.0, 1.0),
    'whites': (-1.0, 1.0),
    'blacks': (-1.0, 1.0),
    'temp': (-1.0, 1.0),
    'tint': (-1.0, 1.0),
    'vibrance': (-1.0, 1.0),
    'saturation': (-1.0, 1.0),
    'sharpen': (0.0, 1.0),
    'lut_strength': (0.0, 1.0),
}

# Row-normalized gamut matrices so neutral grays (R=G=B) stay strictly neutral.
def _normalize_rows(mat: np.ndarray) -> np.ndarray:
    s = mat.sum(axis=1, keepdims=True)
    return mat / np.where(np.abs(s) < 1e-8, 1.0, s)


_M_SGAMUT3_CINE_TO_709 = _normalize_rows(np.array([
    [1.84677897, -0.52598612, -0.21054521],
    [-0.44415326, 1.25944290, 0.14939997],
    [0.04085542, 0.01564089, 0.86820725],
], dtype=np.float64))

_M_BT2020_TO_709 = _normalize_rows(np.array([
    [1.6604910, -0.5876411, -0.0728499],
    [-0.1245505, 1.1328999, -0.0083494],
    [-0.0181508, -0.1005789, 1.1187297],
], dtype=np.float64))

_LUMA_W = np.array([0.2126, 0.7152, 0.0722], dtype=np.float64)


def validate_color_grade(spec: Any, label: str = '调色配置') -> list[dict[str, str]]:
    """Validate a project-level or scene-level color_grade dictionary."""
    if spec is None:
        return []
    if not isinstance(spec, dict):
        return [{'severity': 'error', 'text': f'{label} color_grade 必须是对象'}]
    issues: list[dict[str, str]] = []
    preset = spec.get('preset', 'none')
    if preset not in COLOR_PRESETS:
        issues.append({'severity': 'error', 'text': f'{label} 预设 preset 无效，支持：{", ".join(COLOR_PRESETS)}'})
    log_p = spec.get('log_profile', 'none')
    if log_p not in LOG_PROFILES:
        issues.append({'severity': 'error', 'text': f'{label} log_profile 无效，支持：{", ".join(LOG_PROFILES)}'})
    if 'lut' in spec and spec['lut']:
        lut_path = Path(str(spec['lut']))
        if not lut_path.is_file() or lut_path.suffix.lower() != '.cube':
            issues.append({'severity': 'error', 'text': f'{label} 指定的 LUT 文件不存在或非 .cube：{spec["lut"]}'})
    for k, (lo, hi) in NUMERIC_BOUNDS.items():
        if k in spec and spec[k] is not None:
            v = spec[k]
            if type(v) not in (int, float) or not math.isfinite(float(v)) or not (lo <= float(v) <= hi):
                issues.append({'severity': 'error', 'text': f'{label} {k} 需在 {lo} 到 {hi} 之间'})
    return issues


def resolve_effective_grade(
    project: dict[str, Any],
    scene: dict[str, Any],
    asset: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Merge project-level preset/grade + scene-level overrides + asset log/LUT."""
    p_grade = project.get('color_grade') if isinstance(project.get('color_grade'), dict) else {}
    s_grade = scene.get('color_grade') if isinstance(scene.get('color_grade'), dict) else {}

    # Preset: scene overrides project if explicitly set and non-'none'
    preset = s_grade.get('preset') if 'preset' in s_grade else p_grade.get('preset', 'none')
    if preset not in COLOR_PRESETS:
        preset = 'none'
    merged: dict[str, Any] = {k: 0.0 for k in NUMERIC_BOUNDS}
    merged['lut_strength'] = 1.0
    for k, v in COLOR_PRESETS[preset].items():
        merged[k] = float(v)

    # Apply project-level explicit offsets (additive on top of preset? Replace if preset came from project)
    for src in (p_grade, s_grade):
        for k in NUMERIC_BOUNDS:
            if k in src and src[k] is not None:
                merged[k] = float(src[k])

    # Determine log_profile (scene > project > auto from asset)
    raw_log = s_grade.get('log_profile') or p_grade.get('log_profile') or 'none'
    if raw_log == 'auto':
        ap = (asset or {}).get('log_profile', 'unknown')
        if ap in ('slog3', 'dlog_m', 'dlog', 'apple_log', 'flat_auto'):
            raw_log = ap
        elif ap == 'dlog2':
            raw_log = 'dlog_m'
        else:
            raw_log = 'none'
    merged['log_profile'] = raw_log if raw_log in LOG_PROFILES and raw_log != 'auto' else 'none'

    # LUT path: scene.color_grade.lut > project.color_grade.lut > asset.lut
    lut_path = ''
    if 'lut' in s_grade:
        lut_path = str(s_grade.get('lut') or '')
    elif 'lut' in p_grade:
        lut_path = str(p_grade.get('lut') or '')
    elif asset and asset.get('lut'):
        lut_path = str(asset['lut'])
    merged['lut'] = lut_path
    merged['preset'] = preset
    return merged


def has_color_transform(grade: dict[str, Any]) -> bool:
    if not grade:
        return False
    if grade.get('log_profile', 'none') not in ('', 'none'):
        return True
    if grade.get('lut'):
        return True
    for k in ('exposure', 'contrast', 'highlights', 'shadows', 'whites', 'blacks', 'temp', 'tint', 'vibrance', 'saturation'):
        if abs(float(grade.get(k, 0.0))) > 1e-4:
            return True
    return False


def _bt709_oetf(lin: np.ndarray) -> np.ndarray:
    lin = np.clip(lin, 0.0, None)
    return np.where(lin < 0.018, 4.5 * lin, 1.099 * np.power(np.maximum(lin, 0.018), 0.45) - 0.099)


def _filmic_shoulder(lin: np.ndarray, exposure_gain: float = 1.0, shoulder: float = 0.22) -> np.ndarray:
    """Gentle filmic highlight roll-off keeping midtones clean and bright."""
    x = np.maximum(0.0, lin * exposure_gain)
    # Soft rational shoulder: near-linear in shadows/mids, smooth roll-off near white
    y = x * (1.0 + shoulder * x) / (1.0 + x * (1.0 + shoulder * 0.45))
    return np.clip(y, 0.0, 1.0)


def _apply_log_to_rec709(rgb: np.ndarray, profile: str) -> np.ndarray:
    """Transform normalized float64 [0,1] Log RGB into clean Rec.709 [0,1]."""
    if profile in ('', 'none'):
        return rgb

    if profile == 'slog3':
        # Sony S-Log3 inverse EOTF (10-bit code value formulation)
        cv10 = rgb * 1023.0
        lin = np.where(
            cv10 >= 171.2102946929,
            np.power(10.0, (cv10 - 420.0) / 261.5) * 0.19 - 0.01,
            (cv10 - 95.0) * 0.01125 / (171.2102946929 - 95.0),
        )
        lin = np.maximum(0.0, lin)
        # S-Gamut3.Cine -> Rec.709 with mild blend (0.72) to keep studio neutrals clean
        lin_709 = lin @ _M_SGAMUT3_CINE_TO_709.T
        lin = np.maximum(0.0, 0.72 * lin_709 + 0.28 * lin)
        # Map 18% middle gray cleanly into bright Rec.709 with gentle highlight rolloff
        mapped = _filmic_shoulder(lin, exposure_gain=1.65, shoulder=0.18)
        out = _bt709_oetf(mapped)
        # Anchor subtle studio toe so blacks feel crisp without crushing
        out = np.clip((out - 0.018) / 0.965, 0.0, 1.0)
        # Gentle natural chroma boost characteristic of S-Log3->709 LC-709A
        luma = (out * _LUMA_W).sum(axis=-1, keepdims=True)
        out = luma + (out - luma) * 1.18
        return np.clip(out, 0.0, 1.0)

    if profile == 'dlog_m':
        # DJI D-Log M (10-bit hybrid log): lift toe, expand mid-highs, restore chroma
        x = np.clip((rgb - 0.055) / 0.875, 0.0, 1.0)
        # Smooth filmic S-curve
        x = x + 0.095 * np.sin(2.0 * math.pi * x) * (-1.0)
        x = np.clip(x, 0.0, 1.0)
        x = np.power(x, 0.94)
        luma = (x * _LUMA_W).sum(axis=-1, keepdims=True)
        x = luma + (x - luma) * 1.32
        return np.clip(x, 0.0, 1.0)

    if profile == 'dlog':
        # Standard DJI D-Log inverse curve
        lin = np.where(
            rgb <= 0.14,
            (rgb - 0.0929) / 6.025,
            (np.power(10.0, 3.89616 * rgb - 2.27752) - 0.0108) / 0.9892,
        )
        lin = np.maximum(0.0, lin)
        mapped = _filmic_shoulder(lin, exposure_gain=1.55, shoulder=0.20)
        out = _bt709_oetf(mapped)
        luma = (out * _LUMA_W).sum(axis=-1, keepdims=True)
        out = luma + (out - luma) * 1.25
        return np.clip(out, 0.0, 1.0)

    if profile == 'apple_log':
        # Apple Log inverse transfer + BT.2020 -> Rec.709
        r_t = 0.05641088
        c = 0.08550479
        b = 0.00937677
        g = 0.69032925
        lin = np.where(
            rgb < r_t,
            np.maximum(0.0, rgb / 8.0),
            np.power(2.0, (rgb - g) / c) - b,
        )
        lin = np.maximum(0.0, lin)
        lin = np.maximum(0.0, lin @ _M_BT2020_TO_709.T)
        mapped = _filmic_shoulder(lin, exposure_gain=1.50, shoulder=0.18)
        out = _bt709_oetf(mapped)
        luma = (out * _LUMA_W).sum(axis=-1, keepdims=True)
        out = luma + (out - luma) * 1.12
        return np.clip(out, 0.0, 1.0)

    if profile == 'flat_auto':
        x = np.clip((rgb - 0.075) / 0.84, 0.0, 1.0)
        x = x - 0.075 * np.sin(2.0 * math.pi * x)
        x = np.clip(x, 0.0, 1.0)
        luma = (x * _LUMA_W).sum(axis=-1, keepdims=True)
        x = luma + (x - luma) * 1.28
        return np.clip(x, 0.0, 1.0)

    return rgb


def _parse_cube_lut(path: str | Path) -> tuple[int, np.ndarray, np.ndarray, np.ndarray]:
    """Load a standard 3D .cube LUT into (size, table[b,g,r,3], domain_min, domain_max)."""
    size = 0
    dmin = np.array([0.0, 0.0, 0.0], dtype=np.float64)
    dmax = np.array([1.0, 1.0, 1.0], dtype=np.float64)
    rows: list[list[float]] = []
    with Path(path).open('r', encoding='utf-8', errors='ignore') as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith('#'):
                continue
            up = line.upper()
            if up.startswith('TITLE'):
                continue
            if up.startswith('LUT_3D_SIZE'):
                size = int(line.split()[1])
                continue
            if up.startswith('DOMAIN_MIN'):
                dmin = np.array([float(x) for x in line.split()[1:4]], dtype=np.float64)
                continue
            if up.startswith('DOMAIN_MAX'):
                dmax = np.array([float(x) for x in line.split()[1:4]], dtype=np.float64)
                continue
            parts = line.split()
            if len(parts) == 3:
                try:
                    rows.append([float(parts[0]), float(parts[1]), float(parts[2])])
                except ValueError:
                    continue
    if size < 2 or len(rows) != size ** 3:
        raise ValueError(f'无法解析 3D LUT 文件：{path}')
    # In .cube format R varies fastest, then G, then B -> shape (B, G, R, 3)
    table = np.asarray(rows, dtype=np.float64).reshape((size, size, size, 3))
    return size, table, dmin, dmax


def _sample_cube_trilinear(rgb: np.ndarray, size: int, table: np.ndarray, dmin: np.ndarray, dmax: np.ndarray) -> np.ndarray:
    span = np.where((dmax - dmin) < 1e-8, 1.0, dmax - dmin)
    norm = np.clip((rgb - dmin) / span, 0.0, 1.0) * (size - 1)
    r = norm[..., 0]
    g = norm[..., 1]
    b = norm[..., 2]
    r0 = np.floor(r).astype(np.int32)
    g0 = np.floor(g).astype(np.int32)
    b0 = np.floor(b).astype(np.int32)
    r1 = np.minimum(r0 + 1, size - 1)
    g1 = np.minimum(g0 + 1, size - 1)
    b1 = np.minimum(b0 + 1, size - 1)
    dr = (r - r0)[..., None]
    dg = (g - g0)[..., None]
    db = (b - b0)[..., None]

    c000 = table[b0, g0, r0]
    c001 = table[b0, g0, r1]
    c010 = table[b0, g1, r0]
    c011 = table[b0, g1, r1]
    c100 = table[b1, g0, r0]
    c101 = table[b1, g0, r1]
    c110 = table[b1, g1, r0]
    c111 = table[b1, g1, r1]

    c00 = c000 * (1.0 - dr) + c001 * dr
    c01 = c010 * (1.0 - dr) + c011 * dr
    c10 = c100 * (1.0 - dr) + c101 * dr
    c11 = c110 * (1.0 - dr) + c111 * dr
    c0 = c00 * (1.0 - dg) + c01 * dg
    c1 = c10 * (1.0 - dg) + c11 * dg
    return np.clip(c0 * (1.0 - db) + c1 * db, 0.0, 1.0)


def apply_grade_float(rgb: np.ndarray, grade: dict[str, Any]) -> np.ndarray:
    """Apply full Log + optional external LUT + filmic secondary grading on float64 [0,1] RGB."""
    x = np.clip(rgb.astype(np.float64, copy=True), 0.0, 1.0)

    # 1. Optional external .cube LUT (with strength blend)
    lut_path = grade.get('lut') or ''
    if lut_path:
        strength = float(grade.get('lut_strength', 1.0))
        if strength > 1e-4:
            size, table, dmin, dmax = _parse_cube_lut(lut_path)
            lut_out = _sample_cube_trilinear(x, size, table, dmin, dmax)
            x = x * (1.0 - strength) + lut_out * strength

    # 2. Built-in mathematical Log-to-Rec.709 transform
    log_p = grade.get('log_profile', 'none')
    if log_p not in ('', 'none'):
        x = _apply_log_to_rec709(x, log_p)

    # 3. Exposure (photographic EV-like curve in gamma-approximated space with highlight safety)
    exposure = float(grade.get('exposure', 0.0))
    if abs(exposure) > 1e-4:
        gain = 2.0 ** (exposure * 0.55)
        # Apply in approximate linear domain so highlights stay smooth
        lin = np.power(np.clip(x, 0.0, 1.0), 2.2) * gain
        # Soft clip only above 0.92
        lin = np.where(lin > 0.92, 0.92 + 0.08 * np.tanh((lin - 0.92) / 0.25), lin)
        x = np.power(np.clip(lin, 0.0, 1.0), 1.0 / 2.2)

    # 4. Blacks & Whites endpoints (gentle toe & ceiling anchor)
    blacks = float(grade.get('blacks', 0.0))
    whites = float(grade.get('whites', 0.0))
    if abs(blacks) > 1e-4 or abs(whites) > 1e-4:
        luma = (x * _LUMA_W).sum(axis=-1, keepdims=True)
        if abs(blacks) > 1e-4:
            # Lift or deepen deepest shadows cleanly
            w_blk = np.power(np.clip(1.0 - luma / 0.35, 0.0, 1.0), 2.0)
            x = x + blacks * 0.085 * w_blk
        if abs(whites) > 1e-4:
            w_wht = np.power(np.clip((luma - 0.62) / 0.38, 0.0, 1.0), 1.6)
            x = x + whites * 0.11 * w_wht
        x = np.clip(x, 0.0, 1.0)

    # 5. Shadows & Highlights (smooth luma-weighted mid-low / mid-high shaping)
    shadows = float(grade.get('shadows', 0.0))
    highlights = float(grade.get('highlights', 0.0))
    if abs(shadows) > 1e-4 or abs(highlights) > 1e-4:
        luma = (x * _LUMA_W).sum(axis=-1, keepdims=True)
        delta = np.zeros_like(luma)
        if abs(shadows) > 1e-4:
            # Peak around luma ~ 0.18, zero at pure black & highlights
            w_sh = np.clip(luma / 0.06, 0.0, 1.0) * np.power(np.clip(1.0 - luma, 0.0, 1.0), 2.2)
            delta = delta + shadows * 0.24 * w_sh
        if abs(highlights) > 1e-4:
            # Peak around luma ~ 0.78, tapers softly toward 1.0 to avoid clipping
            w_hi = np.power(np.clip(luma, 0.0, 1.0), 2.0) * np.clip((1.0 - luma) / 0.12 + 0.15, 0.0, 1.0)
            delta = delta + highlights * 0.20 * w_hi
        # Scale RGB proportionally to preserve hue/saturation ratios
        ratio = np.clip(luma + delta, 0.0, 1.0) / np.maximum(luma, 1e-4)
        # Blend ratio with additive near pure black
        x = np.where(luma > 0.02, x * ratio, x + delta)
        x = np.clip(x, 0.0, 1.0)

    # 6. Filmic S-Curve Contrast (preserves 0 and 1 endpoints, never crushes shadows)
    contrast = float(grade.get('contrast', 0.0))
    if abs(contrast) > 1e-4:
        # Smooth sine-based S-curve around 0.5 with zero derivative clip at ends
        x = x - (contrast * 0.095) * np.sin(2.0 * math.pi * x)
        x = np.clip(x, 0.0, 1.0)

    # 7. Luma-preserving White Balance (Temperature & Tint)
    temp = float(grade.get('temp', 0.0))
    tint = float(grade.get('tint', 0.0))
    if abs(temp) > 1e-4 or abs(tint) > 1e-4:
        luma_before = (x * _LUMA_W).sum(axis=-1, keepdims=True)
        r_g = 1.0 + temp * 0.14 + tint * 0.06
        g_g = 1.0 - tint * 0.10
        b_g = 1.0 - temp * 0.14 + tint * 0.06
        gains = np.array([r_g, g_g, b_g], dtype=np.float64)
        x_wb = x * gains
        luma_after = (x_wb * _LUMA_W).sum(axis=-1, keepdims=True)
        x = np.clip(x_wb * (luma_before / np.maximum(luma_after, 1e-5)), 0.0, 1.0)

    # 8. Vibrance (smart saturation: boosts muted colors more, protects skin & already vivid tones)
    vibrance = float(grade.get('vibrance', 0.0))
    saturation = float(grade.get('saturation', 0.0))
    if abs(vibrance) > 1e-4 or abs(saturation) > 1e-4:
        luma = (x * _LUMA_W).sum(axis=-1, keepdims=True)
        cmax = x.max(axis=-1, keepdims=True)
        cmin = x.min(axis=-1, keepdims=True)
        sat_est = (cmax - cmin) / np.maximum(cmax, 1e-4)
        # Skin/warm-orange protection factor for vibrance
        warm_mask = np.clip((x[..., 0:1] - x[..., 2:3]) * 1.5, 0.0, 1.0) * np.clip((x[..., 0:1] - x[..., 1:2]) * 2.0, 0.0, 1.0)
        vib_weight = (1.0 - sat_est) * (1.0 - 0.35 * warm_mask)
        sat_mult = 1.0 + saturation * 0.65 + vibrance * 0.55 * vib_weight
        x = luma + (x - luma) * np.clip(sat_mult, 0.0, 2.2)
        x = np.clip(x, 0.0, 1.0)

    return np.clip(x, 0.0, 1.0)


def apply_grade_rgb(rgb: np.ndarray, grade: dict[str, Any]) -> np.ndarray:
    """Apply color_grade directly to an uint8 HxWx3 RGB frame."""
    if not has_color_transform(grade):
        out = rgb
    else:
        arr = apply_grade_float(rgb.astype(np.float64) / 255.0, grade)
        out = np.clip(np.round(arr * 255.0), 0, 255).astype(np.uint8)
    sharpen = float(grade.get('sharpen', 0.0))
    if sharpen > 1e-3:
        # Subtle luma-only unsharp mask (avoids chroma ringing)
        ycrcb = cv2.cvtColor(out, cv2.COLOR_RGB2YCrCb)
        y = ycrcb[:, :, 0].astype(np.float32)
        blur = cv2.GaussianBlur(y, (0, 0), sigmaX=1.0)
        y_sharp = np.clip(y + (y - blur) * (sharpen * 0.85), 0, 255).astype(np.uint8)
        ycrcb[:, :, 0] = y_sharp
        out = cv2.cvtColor(ycrcb, cv2.COLOR_YCrCb2RGB)
    return out


def build_cube_lut(grade: dict[str, Any], dest: Path, size: int = 33) -> Path:
    """Synthesize a 33x33x33 tetrahedral .cube LUT representing the full grade."""
    grid = np.linspace(0.0, 1.0, size, dtype=np.float64)
    # .cube order: R varies fastest, then G, then B
    b_idx, g_idx, r_idx = np.meshgrid(grid, grid, grid, indexing='ij')
    pts = np.stack([r_idx, g_idx, b_idx], axis=-1).reshape(-1, 3)
    graded = apply_grade_float(pts, grade)

    dest.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        'TITLE "Yingxu Color Science LUT"',
        f'LUT_3D_SIZE {size}',
        'DOMAIN_MIN 0.0 0.0 0.0',
        'DOMAIN_MAX 1.0 1.0 1.0',
    ]
    lines.extend(f'{r:.6f} {g:.6f} {b:.6f}' for r, g, b in graded)
    dest.write_text('\n'.join(lines) + '\n', encoding='ascii')
    return dest


def grade_fingerprint(grade: dict[str, Any]) -> str:
    payload: dict[str, Any] = {
        'v': 1,
        'log_profile': grade.get('log_profile', 'none'),
        'preset': grade.get('preset', 'none'),
        'lut': grade.get('lut', ''),
    }
    if grade.get('lut') and Path(grade['lut']).is_file():
        st = Path(grade['lut']).stat()
        payload['lut_sig'] = f'{st.st_size}|{st.st_mtime_ns}'
    for k in NUMERIC_BOUNDS:
        payload[k] = round(float(grade.get(k, 0.0)), 4)
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:20]


def analyze_frame_color(rgb: np.ndarray, asset_meta: dict[str, Any] | None = None) -> dict[str, Any]:
    """Compute quantitative luma/saturation diagnostics and detect flat/Log footage."""
    meta = asset_meta or {}
    arr = rgb.astype(np.float32)
    luma = 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]
    p5, p50, p95 = [round(float(v), 1) for v in np.percentile(luma, [5, 50, 95])]
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    sat_mean = round(float(hsv[:, :, 1].mean()), 1)
    dynamic_span = round(p95 - p5, 1)

    pix_fmt = str(meta.get('pix_fmt') or '').lower()
    is_10bit = '10' in pix_fmt or '12' in pix_fmt
    is_422 = '422' in pix_fmt
    crange = str(meta.get('color_range') or '').lower()
    ctrc = str(meta.get('color_transfer') or '').lower()
    declared = str(meta.get('log_profile') or 'unknown').lower()

    likely_log = False
    suggested = 'none'
    reason = ''

    if declared in ('slog3', 'dlog_m', 'dlog', 'dlog2', 'apple_log'):
        likely_log = True
        suggested = 'dlog_m' if declared == 'dlog2' else declared
        reason = f'元数据标记为 {declared}'
    elif is_10bit and p5 >= 22.0 and p95 <= 170.0 and sat_mean <= 36.0 and dynamic_span <= 135.0:
        likely_log = True
        if is_422:
            suggested = 'slog3'
            reason = f'10-bit 4:2:2 低反差灰片（黑位 {p5} / 高光 {p95} / 饱和度 {sat_mean}），典型索尼 S-Log3'
        else:
            suggested = 'dlog_m'
            reason = f'10-bit 低反差灰片（黑位 {p5} / 高光 {p95} / 饱和度 {sat_mean}），疑似 D-Log M / Log'
    elif p5 >= 28.0 and p95 <= 155.0 and sat_mean <= 22.0 and dynamic_span <= 115.0:
        likely_log = True
        suggested = 'flat_auto'
        reason = f'画面极度平淡灰闷（黑位 {p5} / 高光 {p95} / 饱和度 {sat_mean}），建议做灰片还原'
    elif ctrc in ('arib-std-b67', 'smpte2084'):
        reason = f'HDR 传递曲线（{ctrc}）'

    return {
        'luma_p5': p5,
        'luma_p50': p50,
        'luma_p95': p95,
        'dynamic_span': dynamic_span,
        'mean_saturation': sat_mean,
        'pix_fmt': pix_fmt or 'unknown',
        'color_range': crange or 'unknown',
        'likely_log': likely_log,
        'suggested_log_profile': suggested,
        'note': reason or '标准 Rec.709 影调正常',
    }
