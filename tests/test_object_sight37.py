"""Regression tests for pixel-only object localization, without private footage."""
import base64

import cv2
import numpy as np

from backend.object_sight import locate


def _sample():
    image = np.full((360, 640, 3), 68, np.uint8)
    cv2.rectangle(image, (62, 72), (154, 178), (215, 215, 215), -1)
    cv2.circle(image, (110, 114), 28, (12, 12, 12), -1)
    cv2.circle(image, (101, 104), 6, (225, 225, 225), -1)
    cv2.putText(image, 'A7', (80, 169), 0, .6, (22, 22, 22), 2)
    cv2.ellipse(image, (416, 182), (83, 55), 0, 0, 360, (240, 240, 240), -1)
    cv2.ellipse(image, (416, 182), (68, 44), 0, 0, 360, (56, 56, 56), 7)
    cv2.putText(image, 'B', (401, 202), 0, 1.5, (20, 20, 20), 3)
    refs = []
    for kind, box in [('camera', [58, 68, 160, 184]), ('bowl', [330, 124, 502, 240])]:
        x, y, r, b = box
        patch = image[y:b, x:r, 0]
        data = cv2.imencode('.png', patch)[1]
        refs.append(dict(kind=kind, region=box, box=box, source='identical',
                         gray=base64.b64encode(data).decode('ascii')))
    return image, {'references': refs}


def test_pixel_evidence_and_wrong_shot():
    image, bank = _sample()
    wrong = image.copy()
    wrong[68:184, 58:160] = 68
    blank = np.full_like(image, 68)
    out = locate([image, wrong, blank, None], bank)
    assert [{row['kind'] for row in frame} for frame in out] == [
        {'camera', 'bowl'}, {'bowl'}, set(), set()]
    assert locate([image], {}) == [[]]
    assert locate([], bank) == []


def test_box_follows_shift_zoom_and_caption():
    image, bank = _sample()
    m = np.float32([[1.23, 0, 11], [0, 1.23, 35]])
    moved = cv2.warpAffine(image, m, (640, 360))
    cv2.putText(moved, 'Subtitle', (205, 316), 0, 1.3, (255, 255, 255), 3)
    detections = {o['kind']: o for o in locate([moved], bank)[0]}
    for row in bank['references']:
        obj = detections[row['kind']]
        box = np.array(obj['box'])
        assert 0 < obj['score'] <= 1 and np.all((0 <= box) & (box <= 1))
        expected = 1.23*np.array(row['box']) + [11, 35, 11, 35]
        np.testing.assert_allclose(box * [640, 360, 640, 360], expected, atol=6)


def test_reusable_kind_and_damaged_exemplar():
    image, bank = _sample()
    bank['references'][0]['kind'] = 'marker'
    bank['references'][1]['gray'] = '%%%invalid%%%'
    assert [o['kind'] for o in locate([image], bank)[0]] == ['marker']
