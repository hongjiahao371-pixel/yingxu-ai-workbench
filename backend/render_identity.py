"""Visual cache compatibility is narrower than the whole service build.

Changing an agent prompt must not re-run LUTs and stabilization. Rendering code,
shared media helpers, or native image-library changes still invalidate caches.
The full runtime build remains on export receipts for provenance.
"""
import hashlib
from functools import lru_cache
from pathlib import Path


MODULES = (
    'core.py', 'media.py', 'production.py', 'production_build.py',
    'production_render.py', 'production_graphics.py', 'production_privacy.py',
    'label_renderer.py', 'editorial.py', 'caption_layout.py', 'caption_fixed.py', 'cinematic.py',
    'generated_graphics.py', 'graphic_templates.py', 'eq_graphic.py',
    'render_engine.py', 'render_resume.py', 'render_identity.py',
)


def fingerprint(folder, versions):
    h = hashlib.sha256()
    for name in MODULES:
        # Fail closed if a dependency is missing; never reuse an unproven cache.
        h.update(name.encode())
        h.update((Path(folder) / name).read_bytes().replace(b'\r\n', b'\n'))
    for name, version in sorted(versions.items()):
        h.update(f'{name}={version}\n'.encode())
    return h.hexdigest()


@lru_cache(maxsize=1)
def signature():
    import cv2, numpy, scipy, PIL
    return fingerprint(Path(__file__).parent, {
        'opencv': cv2.__version__, 'numpy': numpy.__version__,
        'scipy': scipy.__version__, 'pillow': PIL.__version__,
    })
