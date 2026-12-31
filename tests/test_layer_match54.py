"""Local, deterministic shot-matching tests with no customer media."""
import hashlib
import json

import numpy as np
import pytest

from backend import layer_color, layer_match as m


def product(dy=0,c=0):
    img = np.full((120,200,3), 40, np.uint8)
    img[:, :40] = 80
    img[18:104, 60:155] = (200 + dy + c, 200 + dy, 200 + dy - c)
    img[20:97:10, 60:155] = 120
    return img
def speaker(dy=0):
    img = product()
    img[18:104, 60:155] = (103 + dy, 126 + dy, 163 + dy)
    return img


def test_neutral_match_improves_rendered_measurement_without_mutation():
    ref, src = product(), product(-10, 5)
    before = src.copy()
    result = m.match(ref, src)
    assert np.array_equal(src, before)
    assert result["accepted"] and result["mode"] == "neutral"
    assert result["cfg"]["temp"] > 0
    assert result["after"]["delta"] < result["before"]["delta"]
    assert result["after"]["clip"] <= result["before"]["clip"]+.0035
    assert result["after"]["crush"] <= result["before"]["crush"]+.008
    # Independently re-render with the returned config, using the same ROI.
    graded = layer_color.process(src, result["cfg"])
    assert abs(int(graded[23, 67, 1])-200) < 6
    assert 0 <= result["score"] <= 1
    json.dumps(result, allow_nan=False)


def test_median_and_shape():
    src = np.stack([product(-7), product(-7), product(15)])
    out = m.match([product()]*3, src, "neutral")
    assert out["accepted"] and out["before"]["y"] == 193
    assert out["after"]["y"] > out["before"]["y"]
    assert out["cfg"] == m.match(product(), product(-7), "neutral")["cfg"]


def test_skin_mode_needs_faces_and_limits_chroma(monkeypatch):
    monkeypatch.setattr(m, "find_face", lambda _: None)
    assert not m.match(speaker(), speaker(-11), "skin")["accepted"]
    monkeypatch.setattr(m, "find_face", lambda _: dict(cx=.5, cy=.5, rx=.125, ry=.22))
    result = m.match(speaker(), speaker(-11))
    assert result["accepted"] and result["mode"] == "skin"
    assert result["cfg"]["skin"] >= 50
    for key in ("cr", "cb"):
        assert abs(result["after"][key]-result["before"][key]) <= 4.2
    assert not m.match(speaker(), product())["accepted"]


def test_skip_low_confidence_and_unchanged():
    src = product()
    for other in (src.copy(), np.zeros_like(src), np.full_like(src, 190),
                  np.roll(src, 100, 1), [product(-35), product(-2), product(20)]):
        result = m.match(src, other)
        assert not result["accepted"]
        assert result["cfg"] == {} and result["after"] == result["before"]
        json.dumps(result, allow_nan=False)


def test_detector_asset_and_side_effect_free_fallback(monkeypatch):
    assert m._MODEL.is_file()
    assert hashlib.sha256(m._MODEL.read_bytes()).hexdigest() == m._MODEL_SHA
    assert "MIT License" in m._MODEL.with_name("license.txt").read_text("utf8")
    monkeypatch.setattr(m, "_detector", lambda: None)
    assert m.find_face(product()) is None
    assert not m.match(product(), product(-11), "skin")["accepted"]
    assert m.match(product(), product(-11), "neutral")["accepted"]


def test_inputs():
    for bad in (None, [], [product()]*13, np.zeros((2, 2), np.uint8),
                product().astype(float), np.zeros((3, 4, 3), np.uint8)):
        with pytest.raises(ValueError):
            m.match(bad, product())
    with pytest.raises(ValueError):
        m.match(product(), product(), "force")


def test_natural_expression_is_not_a_color_cast(monkeypatch):
    monkeypatch.setattr(m, "find_face", lambda _: dict(cx=.5, cy=.5, rx=.125, ry=.22))
    ref = [speaker(x) for x in (0, 1, 6)]
    target = [speaker(x) for x in (12, 8, -3)]
    out = m.match(ref, target, "skin")
    assert not out["accepted"] and out["cfg"] == {}
    assert "动作" in out["reason"]
    # Consistent exposure error still warrants a proposal.
    low = [speaker(x) for x in (-18, -15, -14)]
    out = m.match(ref, low, "skin")
    assert out["accepted"] and out["after"]["delta"] < out["before"]["delta"]