"""Frame-addressed, pre-grade vector art for native camera playback.

Only allow operations independent of the underlying image. In particular,
sample and continuous zoom the plate and read additional camera frames.
They must never be stripped off and replayed as flat alpha graphics.
"""
from contextlib import closing
import re

import cv2 as cv
import numpy as np

from . import core, layer_camera, layer_compound, layer_diagram, layer_print, layer_rebuild, layer_store


_EMPTY = (0, 0, 0, 0, b'')
_TITLES = ('detect', 'wait', 'reticle')


def split(spec, r):
    """Return a one-layer recipe and public descriptor, or fail closed."""
    try:
        if (spec['mode'] != 'recipe' or not spec.get('rebuilt') or spec.get('protected')
                or spec.get('extra') or r['version'] != 2
                or set(r) - {'version', 'frames', 'width', 'height', 'layers', 'fps', 'grade'}
                or (r['width'], r['height']) != (3840, 2160)
                or any(p.get('protected') for p in spec.get('parts', {}).get('layers', []))):
            return None
        base, art = r['layers']
        n = layer_compound.validate([None], r)
        if (base.get('src') != 0 or base.get('start', 0) != 0 or base.get('end', n) != n
                or set(base) - {'src', 'start', 'end', 'ids', 'matrices', 'curves', 'color_matrix'}
                or len(base['ids']) != n or ('color_matrix' in base and 'grade' in r)):
            return None
        if set(art) <= {'diagram', 'start', 'end'}:
            d = art['diagram']
            kind = d['type']
            if (kind not in _TITLES or set(d) - {'type', 'title', 'samples', 'src'}
                    or d.get('src', 0) != 0 or not isinstance(d['title'], str) or len(d['title']) > 64):
                return None
        elif set(art) <= {'decorate', 'start', 'end'}:
            kind = 'decorate'
            if len(art[kind]) != art.get('end', n) - art.get('start', 0):
                return None
            for frame in art[kind]:
                if set(frame) != {'items'} or len(frame['items']) > 64:
                    return None
                for item in frame['items']:
                    if item['kind'] not in ('line', 'corners', 'text'):
                        return None
                    if item['kind'] == 'text' and (not 0 < item['size'] <= 512
                            or not 0 <= item.get('scale', 1) <= 4 or len(item['text']) > 64
                            or not 0 <= item.get('opacity', 1) <= 1):
                        return None
        else:
            return None
        return dict(r, layers=[base]), {'kind': kind}
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        return None


def _recipe(pid, key, version):
    if not (isinstance(pid, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,64}', pid)
            and isinstance(key, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', key)
            and type(version) is int):
        raise ValueError('图示请求无效')
    with closing(core.connect()) as db:
        db.execute('BEGIN')
        row = layer_store._read(db, pid)
        if (not row or row['doc']['version'] != version
                or row['base'] != layer_store._revision(db, pid)):
            raise ValueError('工程已变更，请刷新图示')
    # Check the very same snapshot used for this layer. A protected sibling
    # that references the same source disqualifies this entire camera file.
    if not any(k == key and part == 0 for entry in layer_camera._catalog(pid, row).values()
               for k, part, *_ in entry['entries']):
        raise ValueError('图示来源不可用')
    spec = row['origins'][key]
    r = layer_rebuild.unpack(spec.get('recipe'))
    media = row['doc']['media'][key]
    if (not split(spec, r) or media['kind'] != 'video'
            or any(media[k] != r[k] for k in ('width', 'height', 'frames'))):
        raise ValueError('图示需要合成缓存')
    return r


def _pack(black, white, scratch):
    # A graphic over a black plate yields premultiplied RGB. Over white
    # it adds (1 - alpha). Take max coverage to retain subpixel edges
    # even where channel rounding differs by one level.
    cv.subtract(white, black, dst=white)
    b, g, r = cv.split(white, scratch)
    cv.min(b, g, dst=b)
    cv.min(b, r, dst=b)
    alpha = cv.bitwise_not(b, dst=b)
    x, y, w, h = cv.boundingRect(alpha)
    if not w or not h:
        return _EMPTY
    box = np.s_[y:y+h, x:x+w]
    rgba = cv.cvtColor(black[box], cv.COLOR_BGR2RGBA)
    cv.insertChannel(alpha[box], rgba, 3)
    return x, y, w, h, rgba.tobytes()


def _state(art, j):
    """Coalesce only holds in layer_diagram.draw, never skip output frames.

    The dedicated tests compare every coalesced pair of drawing commands,
    so a change in animation timing must also update these intervals.
    """
    if 'decorate' in art:
        return art['decorate'][j]
    mode = art['diagram']['type']
    if mode == 'reticle':
        if 12 <= j < 37:
            return 12
        if j >= 48:
            return ('lights', min(7, (j - 39) // 11))
    elif mode == 'detect':
        if j <= 6:
            return 0
        if 18 <= j <= 25:
            return 18
        return min(j, 79)
    elif mode == 'wait':
        if 10 <= j <= 34:
            return 10
        if 42 <= j <= 58:
            return 42
        return min(j, 68)
    return j


def frames(pid, key, version, begin, end):
    """Yield (local frame, x, y, w, h, premultiplied RGBA) for [begin, end)."""
    r = _recipe(pid, key, version)
    if type(begin) is not int or type(end) is not int or not 0 <= begin < end <= r['frames']:
        raise ValueError('图示区间越界')
    art = r['layers'][1]
    start, stop = art.get('start', 0), art.get('end', r['frames'])
    black = white = scratch = last = None
    plane = _EMPTY
    for n in range(begin, end):
        if not start <= n < stop:
            yield n, *_EMPTY
            continue
        j = n - start
        params = _state(art, j)
        if params != last:
            if black is None:
                black = np.empty((r['height'], r['width'], 3), np.uint8)
                white = np.empty_like(black)
                scratch = [np.empty(black.shape[:2], np.uint8) for _ in range(3)]
            black.fill(0)
            white.fill(255)
            for image in (black, white):
                if 'decorate' in art:
                    layer_print.decorate(image, params)
                else:
                    # Approved title modes cannot access any camera pixels.
                    layer_diagram.draw(image, art['diagram'], j, {}, (), None)
            plane = _pack(black, white, scratch)
            last = params
        yield n, *plane
