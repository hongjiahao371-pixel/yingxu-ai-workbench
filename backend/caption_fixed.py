"""Fixed last-line baselines for both the timeline and finishing compositor.

Coordinates are measured at twice output resolution. All lines in one project
share a font size and leading, regardless of text, emphasis or preview range.
"""
from dataclasses import dataclass
from functools import lru_cache
import re

from PIL import Image, ImageDraw, ImageFilter

from . import caption_layout, cinematic


@lru_cache(24)
def _face(name, size):
    face = cinematic.load_font(name, size)
    return face if size >= 14 else face.font_variant(size=size)


@dataclass(frozen=True)
class Settings:
    width: int
    height: int
    size: int
    baseline: int
    font: str
    preset: str
    strip: bool
    color: tuple
    opacity: int
    keywords: tuple

    @classmethod
    def from_project(cls, p):
        style = p['caption_style']
        errors = caption_layout.style_issues(style)
        if errors:
            raise ValueError(errors[0]['text'])
        w, h = p.get('width', 1920), p.get('height', 1080)
        size = style.get('font_size', p.get('caption_size', 48))
        if type(size) not in (int, float) or not 18 <= size <= 120:
            raise ValueError('字幕字号需在 18 到 120 之间')
        anchors = {'bottom': 0.887, 'lower_third': 0.80, 'center': 0.50, 'top': 0.15}
        y = style.get('y', anchors[style.get('position', 'bottom')])
        preset = style.get('preset', 'classic')
        words = tuple(sorted(set(w.strip() for w in style.get('highlight_words', [])),
                             key=lambda w: (-len(w), w)))
        default = (255, 228, 94) if preset == 'highlight' and not words else (252, 252, 253)
        return cls(w, h, round(size * 2 * min(w, h) / 1080), round(y * h),
                   style.get('font', 'bold'), preset,
                   style.get('strip_punctuation', preset == 'clean'),
                   cinematic.hex_rgb(style.get('color'), default),
                   round(255 * style.get('bg_opacity', 0.72)), words)

    @property
    def face(self):
        return _face(self.font, self.size)

    @property
    def scale(self):
        return min(self.width, self.height) * 2 / 1080

    @property
    def leading(self):
        return 2 * round(self.size * .65)

    @property
    def stroke(self):
        if self.preset == 'card':
            return 0
        return max(1, round(self.scale * {'clean': 1.5, 'classic': 2, 'highlight': 4}[self.preset]))


@lru_cache(32)
def _matcher(keywords):
    return re.compile('|'.join(map(re.escape, keywords)), re.IGNORECASE)


def _wrap(text, cfg):
    """Keep Latin model names together; allow oversized tokens to wrap."""
    limit = cfg.width * 2 * .84
    length = cfg.face.getlength
    for original in text.splitlines():
        line = original.strip()
        if cfg.strip:
            # Preserve decimal points, versions, timecodes and model numbers.
            line = re.sub(r'[，。、！？；：!?;]+|(?<![A-Za-z0-9])[.,:]|[.,:](?![A-Za-z0-9])', ' ', line)
            line = ' '.join(line.split())
        hits = [m.span() for m in _matcher(cfg.keywords).finditer(line)] if cfg.keywords else []
        start = 0
        for token in re.finditer(r'[a-zA-Z0-9]+(?:[._+-][a-zA-Z0-9]+)*|.', line):
            a, b = token.span()
            if start < a and length(line[start:b]) > limit:
                yield line[start:a].rstrip(), start, hits
                start = b if token.group().isspace() else a
            while start < b and length(line[start:b]) > limit:
                # Binary search for the last character that fits.
                low, high = start + 1, b
                while high - low > 1:
                    mid = (low + high) // 2
                    if length(line[start:mid]) <= limit:
                        low = mid
                    else:
                        high = mid
                yield line[start:low], start, hits
                start = low
        if start < len(line):
            yield line[start:], start, hits


@lru_cache(1024)
def measure(text, cfg):
    """Line coordinates relative to the last baseline, with real glyph extents."""
    rows = []
    for row in _wrap(text, cfg):
        if row[0]:
            rows.append(row)
        if len(rows) > 2:
            raise ValueError('固定字号下超过两行，请按字音拆分或统一调小字号')
    if not rows:
        return (), (0, 0, 0, 0)
    parts = []
    for i, (line, start, hits) in enumerate(rows):
        y = (i + 1 - len(rows)) * cfg.leading
        a, b, c, d = cfg.face.getbbox(line, anchor='ms', stroke_width=cfg.stroke)
        parts.append((line, start, hits, y, (a, b + y, c, d + y)))
    a, b, c, d = zip(*(row[-1] for row in parts))
    px, py = (round(22 * cfg.scale), round(12 * cfg.scale)) if cfg.preset == 'card' else (0, 0)
    bounds = (min(a) - px, min(b) - py, max(c) + px, max(d) + py)
    left, top, right, bottom = bounds
    if max(-left, right) > cfg.width or top < -2 * cfg.baseline or bottom > 2 * (cfg.height - cfg.baseline):
        raise ValueError('固定基线会使字幕越出画面，请调整基线高度、字号或分句')
    return parts, bounds


def check(project, captions):
    try:
        cfg = Settings.from_project(project)
    except ValueError as exc:
        return [{'severity': 'error', 'code': 'caption_style', 'text': str(exc)}]
    issues = []
    for i, cue in enumerate(captions):
        try:
            measure(cue['text'], cfg)
        except ValueError as exc:
            issues.append({'severity': 'error', 'code': 'caption_overflow', 'index': i,
                           'text': f'字幕 {i + 1}（{cue.get("start", 0)} 秒）{exc}'})
    return issues


@lru_cache(6)
def layer(text, cfg):
    """A compact, cached RGBA strip plus its top coordinate in the video."""
    parts, (left, top, right, bottom) = measure(text, cfg)
    if not parts:
        return None
    # Even offsets prevent subpixel shifts as text height and width change.
    pad = max(4, round(cfg.scale * 10))
    cx = (max(-left, right) + pad + 1) // 2 * 2
    cy = (-top + pad + 1) // 2 * 2
    size = (2 * cx, (cy + bottom + pad + 1) // 2 * 2)
    ink = Image.new('L', size)
    draw = ImageDraw.Draw(ink)
    color = Image.new('RGB', size, cfg.color)
    plate = Image.new('RGBA', size)
    base = ImageDraw.Draw(plate)
    if cfg.preset == 'card':
        base.rounded_rectangle((cx + left, cy + top, cx + right, cy + bottom),
                               radius=round(14 * cfg.scale), fill=(12, 15, 20, cfg.opacity))
    for line, start, hits, y, box in parts:
        xy = cx, cy + y
        draw.text(xy, line, anchor='ms', font=cfg.face, fill=255)
        if cfg.stroke:
            base.text(xy, line, anchor='ms', font=cfg.face, fill=(10, 14, 18, 245),
                      stroke_width=cfg.stroke)
        # Recolor the fill mask instead of redrawing runs with different kerning.
        for a, b in hits:
            lo, hi = max(0, a - start), min(len(line), b - start)
            if lo >= hi:
                continue
            x = cx - cfg.face.getlength(line) / 2
            x0, x1 = (round(x + cfg.face.getlength(line[:i])) for i in (lo, hi))
            color.paste((255, 228, 82), (x0, cy + box[1], x1, cy + box[3]))
    if cfg.preset == 'clean':
        shadow = Image.new('RGBA', size, (0, 0, 0, 0))
        shadow.putalpha(ink.filter(ImageFilter.GaussianBlur(2.5 * cfg.scale)))
        plate = Image.alpha_composite(shadow, plate)
    color.putalpha(ink)
    plate.alpha_composite(color)
    return (plate.resize((size[0] // 2, size[1] // 2), Image.Resampling.LANCZOS),
            cfg.baseline - cy // 2)
