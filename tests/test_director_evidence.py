import base64
from io import BytesIO
import json
import shutil
import subprocess

import numpy as np
from PIL import Image
import pytest

from backend import director_evidence as evidence


def _video(tmp_path, *, vfr=False):
    if not shutil.which("ffmpeg"):
        pytest.skip("Requires local FFmpeg")
    path = tmp_path / "镜头 甲.mkv"
    frames = np.zeros((50, 72, 128), np.uint8)
    frames[14] = 255   # 40 ms event, between evenly spaced poster frames
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray",
           "-s", "128x72", "-framerate", "25", "-i", "pipe:0"]
    if vfr:
        cmd += ["-vf", r"select=lt(n\,4)+eq(n\,14)+gte(n\,30)"]
    subprocess.run([*cmd, "-fps_mode", "passthrough", "-c:v", "ffv1", str(path)],
                   check=True, input=frames.tobytes(), timeout=15)
    return path


def _check(report):
    assert len(json.dumps(report, allow_nan=False)) < 2_000_000
    assert 1 <= len(report["times"]) <= 15
    assert report["times"] == sorted(set(report["times"]))
    with Image.open(BytesIO(base64.b64decode(report["sheet"], validate=True))) as sheet:
        assert sheet.format == "JPEG"
        assert sheet.width <= 3*388
        sheet.verify()


def test_export_follows_real_seek_and_retains_one_frame_change(tmp_path):
    report = evidence.inspect(_video(tmp_path), .155, 1.25)
    _check(report)
    metrics = report["metrics"]
    assert report["mode"] == "export"
    assert not report["warnings"]
    assert report["times"][0] == .16 and report["times"][-1] == 1.24
    assert .56 in report["times"]
    assert report["source_times"] == report["times"]
    assert metrics["sampled_frames"] == 28 and metrics["compared_pairs"] == 27
    assert metrics["peak_at"] == .56 and metrics["peak_change"] > 240
    assert metrics["mean_change"] > 0 and metrics["still_ratio"] > .9
    assert metrics["longest_still_seconds"] == .64
    assert metrics["dark_ratio"] > .95 and metrics["brightness"] < 10
    assert metrics["sharpness"] == 0 and "不能单独判定" in metrics["explanation"]


def test_vfr_does_not_invent_intermediate_timestamps(tmp_path):
    report = evidence.inspect(_video(tmp_path, vfr=True), .1, 1.26)
    _check(report)
    assert report["times"] == [.12, .56, 1.2, 1.24]
    assert report["metrics"]["sampled_frames"] == 4
    assert report["metrics"]["compared_pairs"] == 1


def test_excerpt_maps_ui_timestamps_and_peak_to_timeline(tmp_path):
    path = _video(tmp_path)
    report = evidence.inspect(path, .155, 1.25, offset=60.5)
    assert report["metrics"]["peak_at"] == 61.06
    assert report["times"] == pytest.approx([60.5+t for t in report["source_times"]])
    report = evidence.inspect(path, 0, 1, offset=1/3)
    assert report["times"][0] == 1/3 and report["source_times"][0] == 0


def test_timeline_source_speed_image_missing_and_protected_shots(tmp_path):
    image = tmp_path / "相片.png"
    Image.new("RGB", (180, 300), "white").save(image)
    project = {
        "fps": 25, "assets": [
            {"id": "v", "path": str(_video(tmp_path)), "kind": "video"},
            {"id": "i", "path": str(image), "kind": "image"}],
        "scenes": [
            {"asset_id": "v", "frames": 20, "source_in": .2, "speed": 2},
            {"asset_id": "i", "frames": 25},
            {"asset_id": "missing", "frames": 5},
            {"asset_id": "v", "frames": 5, "mosaic": {"rect": [0, 0, 1, 1]}},
            {"asset_id": "v", "frames": 25, "source_in": .4, "speed": .5}]}
    before = json.dumps(project)
    report = evidence.inspect_timeline(project, .15, 3.15)
    _check(report)
    assert report["mode"] == "source_preview"
    assert report["times"][0] == .16
    for t, pts in zip(report["times"], report["source_times"]):
        if t < .8:
            assert pts == pytest.approx(.2+2*t)
        elif t == .8:
            assert pts is None
        else:
            assert 2.2 <= t < 3.15
            assert pts == pytest.approx(.4+(t-2.2)*.5)
    assert .8 in report["times"]
    warnings = "".join(report["warnings"])
    assert "原片预览" in warnings and "镜头 3" in warnings and "遮挡" in warnings
    assert "相片" not in json.dumps(report, ensure_ascii=False)
    assert json.dumps(project) == before


def test_still_image_is_not_a_fabricated_freeze(tmp_path):
    path = tmp_path / "图片.jpg"
    Image.new("RGB", (500, 200), "white").save(path)
    project = {"fps": 25, "assets": [{"id": "i", "path": path, "kind": "image"}],
               "scenes": [{"asset_id": "i", "frames": 100}]}
    report = evidence.inspect_timeline(project, .3, 4)
    _check(report)
    assert report["times"] == [.3] and report["source_times"] == [None]
    assert report["metrics"]["still_ratio"] is None
    assert report["metrics"]["peak_at"] is None
    assert report["metrics"]["mean_change"] is None


@pytest.mark.parametrize("start,end", [(0, 16), (-1, 2), (3, 3), (float("nan"), 1), (2, float("inf"))])
def test_invalid_interval_is_rejected_before_io(start, end):
    with pytest.raises(ValueError, match="区间|起点"):
        evidence.inspect(None, start, end)


@pytest.mark.parametrize("path", ["https://example.invalid/movie.mp4", r"\\remote\store\movie.mp4",
                                  "file://remote/movie.mp4", "concat:a.mp4|b.mp4"])
def test_local_only(path, monkeypatch):
    monkeypatch.setattr(evidence.subprocess, "Popen", lambda *a, **kw: pytest.fail("decoder started"))
    with pytest.raises(ValueError, match="本地"):
        evidence.inspect(path, 0, 1)


def test_partial_and_empty_intervals(tmp_path):
    path = _video(tmp_path)
    report = evidence.inspect(path, 1.7, 3.2)
    assert report["warnings"] and report["times"][-1] == 1.96
    with pytest.raises(ValueError):
        evidence.inspect(path, 2.1, 3.2)


def test_protected_sources_are_never_opened(monkeypatch):
    monkeypatch.setattr(evidence, "_local", lambda _: pytest.fail("opened protected file"))
    project = {"fps": 25, "assets": [{"id": "v", "kind": "video", "path": "hidden.mp4"}],
               "visual_protection": {"s1": {}},
               "scenes": [{"id": "s1", "frames": 25, "asset_id": "v"},
                          {"id": "s2", "frames": 25, "asset_id": "v", "redactions": [{}]}]}
    with pytest.raises(ValueError, match="遮挡"):
        evidence.inspect_timeline(project, 0, 2)


@pytest.mark.skipif(evidence.os.name != "nt", reason="Windows hardware decoding")
def test_4k_falls_back_to_software_when_device_is_unavailable(tmp_path, monkeypatch):
    path = _video(tmp_path)
    calls = []
    decoder = evidence._video

    def attempt(path, lo, hi, speed, deadline, hw_format=None):
        calls.append(hw_format)
        if hw_format:
            raise ValueError("No device")
        yield from decoder(path, lo, hi, speed, deadline)

    monkeypatch.setattr(evidence, "_video", attempt)
    project = {"fps": 25, "assets": [{"id": "v", "kind": "video", "path": path,
                                     "width": 3840, "height": 2160, "pix_fmt": "yuv420p10le"}],
               "scenes": [{"id": "s1", "frames": 25, "asset_id": "v"}]}
    report = evidence.inspect_timeline(project, 0, 1)
    assert calls == ["p010le", None]
    assert .56 in report["times"]
