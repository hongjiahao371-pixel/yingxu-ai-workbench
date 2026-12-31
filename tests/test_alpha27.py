"""Real video round trips for the ordinary timeline compositor."""
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from PIL import Image
import pytest

from backend import concat_bridge, core, editor_interchange, media, production_build, render
from backend.intelligence import make_scene
from backend.overlay_video import OverlayVideo


RATE = Fraction(30000, 1001)
BG = (20, 80, 170)
FULL = dict(asset_id='video', x=0, y=0, w=1, h=1)


def _video(path, *, times=range(60), rate=RATE, codec='qtrle'):
    """Three bands, with deliberately bright RGB hidden under zero alpha."""
    with av.open(str(path), 'w') as output:
        stream = output.add_stream(codec, rate=rate)
        stream.width, stream.height = 96, 54
        stream.pix_fmt = 'argb' if codec == 'qtrle' else 'yuv420p'
        rgba = np.zeros((54, 96, 4), np.uint8)
        rgba[:, :32] = (0, 255, 0, 0)
        rgba[:, 32:64, 3] = 128
        rgba[:, 64:, 3] = 255
        for i in times:
            rgba[:, 32:, :3] = (240, 40, 10 + i * 3)
            frame = av.VideoFrame.from_ndarray(rgba, format='rgba')
            frame.pts, frame.time_base = i, 1 / Fraction(rate)
            output.mux(stream.encode(frame))
        output.mux(stream.encode())
    return dict(id='video', kind='video', name=path.name, path=str(path),
                tags=[], **media.probe(path))


@pytest.fixture
def clip(tmp_path):
    return _video(tmp_path / '透明测试.mov')


def _open(assets, overlays, size=(96, 54)):
    return render._open_overlays({'fps': 30, 'assets': assets},
                                 {'frames': 60, 'overlays': overlays}, *size)


def _over(bg, fg, alpha):
    return tuple((a * (255 - alpha) + b * alpha + 127) // 255 for a, b in zip(bg, fg))


def test_mov_alpha_opacity_time_seek_and_reopen(clip):
    assert clip['pix_fmt'] == 'argb'
    bg = Image.new('RGB', (96, 54), BG)
    overlay = dict(FULL, opacity=.5, source_in=float(7 / RATE), start=.2, end=1.8)
    for _ in range(2):
        items = _open([clip], [overlay])
        try:
            assert render._paint_overlays(bg, items, .199) is bg
            assert render._paint_overlays(bg, items, 1.8) is bg
            for offset in (0, 1, 2, 43, 8, 8, 0):
                image = render._paint_overlays(bg, items, .2 + float(offset / RATE))
                fg = (240, 40, 10 + (offset + 7) * 3)
                assert image.getpixel((16, 27)) == BG
                assert image.getpixel((48, 27)) == _over(BG, fg, 64)
                assert image.getpixel((80, 27)) == _over(BG, fg, 128)
                assert bg.getpixel((80, 27)) == BG
        finally:
            render._close_overlays(items)
        assert items[0]['reader'].container is None


def test_variable_intervals_and_nonzero_start(tmp_path):
    reader = OverlayVideo(_video(tmp_path / '变帧率.mov', rate=30, times=[45, 46, 49, 52, 55]))
    try:
        for t, expected in [(3, 46), (4, 49), (10, 55), (0, 45), (2, 46)]:
            assert reader.read_at(t / 30).getpixel((80, 27)) == (240, 40, 10 + 3 * expected, 255)
        with pytest.raises(ValueError, match='超出'):
            reader.read_at(1)
        assert reader.container is None
    finally:
        reader.close()


def test_premultiplied_resize_clip_at_canvas_order_and_border(clip, tmp_path):
    path = tmp_path / '贴图.png'
    Image.new('RGBA', (4, 4), (0, 0, 250, 128)).save(path)
    assets = [clip, dict(id='image', kind='image', path=str(path))]
    bg = Image.new('RGB', (192, 108), BG)
    overlays = [dict(FULL, x=.125, y=.25, border_width=2, border_color='#ff00ee'),
                dict(asset_id='image', x=.5, y=.5, w=.125, h=.25)]
    items = _open(assets, overlays, bg.size)
    try:
        image = render._paint_overlays(bg, items, 0)
        assert image.getpixel((20, 60)) == BG
        assert image.getpixel((24, 60)) == (255, 0, 238)
        assert image.getpixel((50, 60)) == BG
        assert image.getpixel((191, 107)) == (240, 40, 10)
        midpoint = _over(BG, (240, 40, 10), 128)
        np.testing.assert_allclose(image.getpixel((114, 60)), _over(midpoint, (0, 0, 250), 128), atol=1)
        # A green halo would reveal straight-channel interpolation at the edge.
        assert np.asarray(image)[60, 82:94, 1].max() <= BG[1]
    finally:
        render._close_overlays(items)


def test_regular_video_opaque_and_declared_alpha_cannot_silently_disappear(tmp_path):
    clip = _video(tmp_path / '普通.mp4', codec='mpeg4', times=range(10), rate=30)
    bg = Image.new('RGB', (96, 54), BG)
    items = _open([clip], [FULL])
    try:
        image = render._paint_overlays(bg, items, 0)
        np.testing.assert_allclose(image.getpixel((16, 27)), (0, 255, 0), atol=5)
        np.testing.assert_allclose(image.getpixel((48, 27)), (240, 40, 10), atol=5)
    finally:
        render._close_overlays(items)
    reader = OverlayVideo(dict(clip, pix_fmt='yuva444p10le'))
    with pytest.raises(ValueError, match='未保留透明通道'):
        reader.read_at(0)
    assert reader.container is None


class _Task:
    process = None

    def update(self, *args):
        pass

    def check(self):
        pass


def test_saved_project_preview_matches_full_export(clip, tmp_path, monkeypatch):
    core.init()
    monkeypatch.setattr(render, 'ENCODERS', 'libx264')
    path = tmp_path / '背景.png'
    Image.new('RGB', (320, 180), BG).save(path)
    project = core.create_project('透明叠轨', width=320, height=180, voice_duration=1)
    project['assets'] = [dict(id='base', kind='image', path=str(path),
                              name=path.name, duration=0, tags=[]), clip]
    layers = [dict(FULL, start=.2, end=.8, source_in=float(5 / RATE))]
    project['scenes'] = [make_scene(dict(frames=30, text=''), 'base', overlays=layers)]
    pid = core.save_project(project)['id']
    assert core.get_project(pid)['scenes'][0]['overlays'] == layers
    assert any('透明叠层' in issue['text'] for issue in production_build.preflight(project)['issues'])
    with pytest.raises(ValueError, match='透明叠层'):
        concat_bridge.make_project(pid, _Task())

    def pixels(**kwargs):
        entry = render.render_project(pid, _Task(), **kwargs)
        with av.open(entry['path']) as src:
            return [f.to_ndarray(format='rgb24')[90, [40, 160, 280]].astype(int)
                    for f in src.decode(video=0)]

    preview = pixels(start=.5, seconds=.3)
    full = pixels()
    assert len(preview) == 9 and len(full) == 30
    np.testing.assert_allclose(preview, full[15:24], atol=6)
    np.testing.assert_allclose(full[5], [BG] * 3, atol=10)
    np.testing.assert_allclose(full[24], [BG] * 3, atol=10)
    # At 30 fps the ninth output step is still inside source frame 5 + 8.
    for i, frame_number in [(6, 5), (15, 13), (23, 21)]:
        fg = (240, 40, 10 + frame_number * 3)
        np.testing.assert_allclose(full[i], [BG, _over(BG, fg, 128), fg], atol=10)
    assert len(core.get_project(pid)['exports']) == 2
    source = editor_interchange.export_project(pid, _Task(), project['revision'], mode='source')
    assert any('未转换 1 项画中画或透明叠层' in s for s in source['warnings'])
    assert '未转换 1 项画中画或透明叠层' in (Path(source['folder']) / '说明.txt').read_text('utf8')
    finished = editor_interchange.export_project(pid, _Task(), project['revision'], mode='finished')
    assert any('叠层已合成' in s for s in finished['warnings'])
    assert not any('未转换' in s for s in finished['warnings'])
