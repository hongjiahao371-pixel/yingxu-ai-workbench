"""Regression tests for frame-accurate portable reconstruction recipes."""
from fractions import Fraction

import av
import numpy as np
import pytest

from backend import layer_origin


def recipe():
    return dict(version=1, width=128, height=80, fps=[30, 1], source_fps=60.0,
                ids=[2, 4, 4, 5], matrices=[[1, 0, 0, 0, 1, 0]]*4,
                curves=[list(range(256)) for _ in range(3)])


@pytest.mark.parametrize('override', [
    {'ids': [2, 4, 3, 5]}, {'ids': [2, 3, 4]}, {'ids': [2, 3, 4, True]},
    {'fps': [0, 1]}, {'source_fps': float('nan')}, {'curves': [[0]*256]*2},
    {'matrices': [[1, 0, float('inf'), 0, 1, 0]]*4},
    {'matrices': [[0, 0, 0, 0, 1, 0]]*4},
    {'blend': [[1, 9, 1.5]]}, {'blend': [[0, 4, .5], [0, 5, .5]]},
    {'filter': ''}, {'source': 'unregistered.mov'}, {'width': 4097},
])
def test_reject_invalid_recipes(override):
    with pytest.raises(ValueError):
        layer_origin.validate(recipe() | override)


def test_origin_cfr_and_blend(tmp_path):
    original = tmp_path/'source.mp4'
    with av.open(str(original), 'w') as mux:
        stream = mux.add_stream('libx264', rate=60)
        stream.width, stream.height = 128, 80
        stream.pix_fmt = 'yuv420p'
        for index in range(9):
            pix = np.full((80, 128, 3), 24*index, dtype=np.uint8)
            frame = av.VideoFrame.from_ndarray(pix, format='bgr24')
            frame.pts, frame.time_base = index, Fraction(1, 60)
            for packet in stream.encode(frame):
                mux.mux(packet)
        for packet in stream.encode(None):
            mux.mux(packet)
    events = []
    cfg = recipe() | {'blend': [[3, 7, .5]]}
    dst = tmp_path/'rebuild.mp4'
    layer_origin.rebuild(original, cfg, dst, lambda n, t: events.append((n, t)))
    assert events[-1] == (4, 4)
    with av.open(str(dst)) as result:
        s = result.streams.video[0]
        assert (s.average_rate, s.frames) == (30, 4)
        assert not result.streams.audio
        means = [frame.to_ndarray(format='bgr24').mean() for frame in result.decode(s)]
        assert np.allclose(means, [48, 96, 96, 144], atol=9)
    with pytest.raises(ValueError, match='新路径'):
        layer_origin.rebuild(original, cfg, dst)
    with pytest.raises(ValueError, match='帧率'):
        layer_origin.rebuild(original, cfg | {'source_fps': 30}, tmp_path/'wrong.mp4')
    assert not (tmp_path/'wrong.mp4').exists()
    with pytest.raises(ValueError, match='长度不足'):
        layer_origin.rebuild(original, recipe() | {'ids': [2, 4, 5, 10]}, tmp_path/'short.mp4')
    assert not (tmp_path/'short.mp4').exists()
