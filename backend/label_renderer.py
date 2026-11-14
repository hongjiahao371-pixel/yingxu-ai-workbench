"""Fixed-raster bilingual labels. Requires Pillow; creates no network requests."""
from pathlib import Path
import argparse
import json
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = Path(__file__).resolve().parents[1]


def load_style(path=None):
    return json.loads(Path(path or ROOT / 'presets/tech-review/style.json').read_text(encoding='utf-8'))


def face_for(text, style, overrides=None):
    # Never silently substitute an ASCII-only font for Chinese characters.
    cjk = any(ord(c) >= 0x2E80 for c in text)
    key = 'cjk' if cjk else 'latin'
    override = (overrides or {}).get(key)
    candidates = [override] if override else style[key + '_fonts']
    for p in candidates:
        if p and Path(p).is_file():
            return str(p)
    raise FileNotFoundError(f'Missing {key} font. Supply --{key}-font or update style.json.')


def text_asset(text, size, color, style, accent=False, shadow=False, fonts=None):
    scale = style['supersample']
    pad = style['padding'] * scale
    font = ImageFont.truetype(face_for(text, style, fonts), round(size * scale))
    box = font.getbbox(text)
    shape = (box[2] - box[0] + pad * 2, box[3] - box[1] + pad * 2)
    xy = (pad - box[0], pad - box[1])
    image = Image.new('RGBA', shape)
    mask = Image.new('L', shape)
    ImageDraw.Draw(mask).text(xy, text, font=font, fill=255)
    if shadow:
        backing = Image.new('RGBA', shape, (4, 10, 24, 0))
        backing.putalpha(mask.filter(ImageFilter.GaussianBlur(2.2 * scale)).point(lambda a: round(a * .90)))
        image.alpha_composite(backing)
        key = Image.new('RGBA', shape)
        ImageDraw.Draw(key).text(xy, text, font=font, fill=(6, 12, 24, 150),
                                stroke_width=round(.75 * scale), stroke_fill=(6, 12, 24, 150))
        image.alpha_composite(key.filter(ImageFilter.GaussianBlur(.35 * scale)))
    if accent:
        glow = Image.new('RGBA', shape, color)
        glow.putalpha(mask.filter(ImageFilter.GaussianBlur(5 * scale)).point(lambda a: round(a * .65)))
        image.alpha_composite(glow)
    ImageDraw.Draw(image).text(xy, text, font=font, fill=color)
    return image.resize((round(shape[0] / scale), round(shape[1] / scale)), Image.Resampling.LANCZOS)


def make_label(primary, secondary, center_x, top_y, *, style=None, on_light=False,
               emphasis=True, fonts=None, max_width=None):
    """top_y is the visible primary ink top; x is the shared center.

    Returns cached-ready layers with fixed pixel coordinates. Configure positions
    per shot. No footage, fonts, LUTs, or references are copied implicitly.
    """
    style = style or load_style()
    if not primary.strip():
        raise ValueError('Primary label cannot be empty.')
    tone = 'dark' if on_light else 'light'
    rows = [(primary, style['primary_size'], style['colors'][tone + '_primary'], 0, False, 0.)]
    if secondary.strip():
        color = style['colors'][tone + ('_accent' if emphasis else '_secondary')]
        rows.append((secondary, style['secondary_size'], color, style['line_offset'],
                     emphasis, style['secondary_delay_seconds']))
    layers = []
    width, height = style['canvas']
    margin = style['safe_margin']
    for text, size, color, offset, accent, delay in rows:
        im = text_asset(text, size, color, style, accent, not on_light, fonts)
        x, y = round(center_x - im.width / 2), round(top_y + offset - style['padding'])
        bounds = im.getbbox()
        if bounds:
            rect = (x + bounds[0], y + bounds[1], x + bounds[2], y + bounds[3])
            if rect[0] < margin or rect[1] < margin or rect[2] > width - margin or rect[3] > height - margin:
                raise ValueError(f'Label outside safe canvas: {text!r} {rect}')
            if max_width is not None and bounds[2] - bounds[0] > max_width:
                raise ValueError(f'Label too wide; shorten or split the information: {text!r}')
        layers.append({'image': im, 'x': x, 'y': y, 'delay': delay, 'text': text})
    return layers


def smooth(value):
    value = min(1., max(0., value))
    return value * value * (3 - 2 * value)


def composite_at(layers, elapsed, duration, *, background=None, style=None):
    """Fixed glyphs and coordinates; animate opacity or reveal a cropped glyph."""
    style = style or load_style()
    if duration <= 0:
        raise ValueError('Duration must be positive.')
    canvas = tuple(style['canvas'])
    if background is not None and background.size != canvas:
        raise ValueError('Background must already match the final canvas; do not reframe it for labels.')
    out = background.convert('RGBA').copy() if background is not None else Image.new('RGBA', canvas)
    if elapsed < 0 or elapsed >= duration:
        return out
    for q in layers:
        mode = q.get('animation','fade')
        alpha = 1 if mode == 'none' else smooth((elapsed - q['delay']) / style['fade_in_seconds']) * smooth((duration - elapsed) / style['fade_out_seconds'])
        if alpha <= 0:
            continue
        im = q['image']
        if mode == 'reveal':
            # Reveal the frozen glyph from the left; never scale or move its origin.
            width = round(im.width * smooth((elapsed-q['delay'])/.32))
            if width <= 0: continue
            im = im.crop((0,0,width,im.height))
        if alpha < 1:
            im = im.copy()
            im.putalpha(im.getchannel('A').point(lambda a: round(a * alpha)))
        out.alpha_composite(im, (q['x'], q['y']))
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--primary', required=True)
    p.add_argument('--secondary', default='')
    p.add_argument('--x', type=float, default=960, help='Shared horizontal center in final pixels')
    p.add_argument('--y', type=float, default=100, help='Top of primary visible ink')
    p.add_argument('--on-light', action='store_true', help='Dark lettering for a bright background')
    p.add_argument('--neutral', action='store_true', help='Gray secondary line, no blue glow')
    p.add_argument('--background', help='Optional actual frame; must already match output canvas')
    p.add_argument('--style')
    p.add_argument('--latin-font')
    p.add_argument('--cjk-font')
    p.add_argument('--max-width', type=int)
    p.add_argument('--out', required=True, help='PNG output')
    args = p.parse_args()
    style = load_style(args.style)
    layers = make_label(args.primary, args.secondary, args.x, args.y, style=style,
                        on_light=args.on_light, emphasis=not args.neutral,
                        fonts={'latin': args.latin_font, 'cjk': args.cjk_font}, max_width=args.max_width)
    bg = Image.open(args.background) if args.background else None
    result = composite_at(layers, 1., 3., background=bg, style=style)
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    result.save(target, format='PNG')
    print(target.resolve())


if __name__ == '__main__':
    main()
