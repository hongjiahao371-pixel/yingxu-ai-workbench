"""Protect every boundary frame against uint8 fade overflow/solarization."""
import numpy as np
from backend import production_graphics as graphics


class StaticCapture:
    def __init__(self, rgb):
        self.bgr = rgb[:, :, ::-1].copy()

    def read(self):
        return True, self.bgr.copy()


def ramp():
    # All 256 code values in each channel, with different channel orderings.
    # Overflow was invisible in middle-frame checks and dark-only fixtures.
    values = np.arange(256, dtype=np.uint8)
    return np.stack([values, values[::-1], np.roll(values, 67)], axis=-1)[None, :, :]


def rendered(rgb, scene_index, frame_index, length=60, scene_count=3):
    scene = dict(index=scene_index, kind='narration', start_frame=0, end_frame=length)
    return graphics.frame(scene, ([], [], [], None), StaticCapture(rgb), frame_index, scene_count)


def test_opening_fade_preserves_all_channels_and_brightens_monotonically():
    source = ramp()
    frames = [rendered(source, 0, i) for i in range(7)]
    assert all(f.dtype == np.uint8 for f in frames)
    for i, frame in enumerate(frames[:6]):
        expected = source.astype(np.float64) * ((i + 1) / 6)
        assert np.max(np.abs(frame.astype(float) - expected)) < 1.01
    assert all(np.all(b >= a) for a, b in zip(frames, frames[1:]))
    assert np.array_equal(frames[-1], source)


def test_closing_fade_preserves_all_channels_and_darkens_monotonically():
    source = ramp()
    frames = [rendered(source, 2, i) for i in range(44, 60)]
    assert np.array_equal(frames[0], source)
    for i, frame in enumerate(frames):
        expected = source.astype(np.float64) * ((16 - i) / 16)
        assert np.max(np.abs(frame.astype(float) - expected)) < 1.01
    assert all(np.all(b <= a) for a, b in zip(frames, frames[1:]))


def test_non_boundary_scenes_and_middle_frames_remain_exact():
    source = ramp()
    for scene_index, frame_index in [(0, 30), (1, 0), (1, 59), (2, 30)]:
        assert np.array_equal(rendered(source, scene_index, frame_index), source)
