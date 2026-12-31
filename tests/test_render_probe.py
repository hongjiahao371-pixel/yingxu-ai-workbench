import json

import cv2
import numpy as np

from backend.render_probe import inspect_render


def _video(tmp_path, frames):
    path = tmp_path / '本地测试.avi'
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*'MJPG'), 20., (224, 126))
    assert writer.isOpened()
    try:
        for f in frames:
            writer.write(f)
    finally:
        writer.release()
    return path


def _solid(level):
    return np.full((126, 224, 3), level, np.uint8)


def test_dense_checks_actual_frames_with_planned_cut(tmp_path):
    frames = [_solid(60)] * 20 + [_solid(190)] * 20
    frames[8] = _solid(240)
    frames[29] = _solid(0)
    p = _video(tmp_path, frames)
    report = inspect_render(p, [1], dense=True)
    json.dumps(report, allow_nan=False)
    assert report['ok'] and report['complete']
    assert report['samples'] == report['decoded_frames'] == report['expected_frames'] == 40
    assert [(r['kind'], r['at']) for r in report['flags']] == [
        ('单帧闪变', .4), ('近黑画面', 1.45)]
    assert ('画面突变', 20) in {(r['kind'], r['frame']) for r in inspect_render(p, [])['flags']}


def test_freeze_between_motion_but_not_still_card(tmp_path):
    frames = [_solid(55 + i*4) for i in range(12)]
    frames.extend([frames[-1]] * 12)
    frames.extend(_solid(105 + i*4) for i in range(10))
    frames.extend([_solid(80)] * 45)
    p = _video(tmp_path, frames)
    flag, = inspect_render(p, [34/20])['flags']
    assert flag['kind'] == '疑似卡帧' and flag['frame'] == 11 and flag['frames'] == 13


def test_blur_loss_vs_neighbours(tmp_path):
    base = _solid(45)
    base[:, 112:] = 155
    base[:, ::4] += 58
    blurred = cv2.GaussianBlur(base, (15, 15), 4)
    p = _video(tmp_path, [base]*10 + [blurred]*6 + [base]*10)
    flag, = inspect_render(p, [])['flags']
    assert flag['kind'] == '细节骤降' and flag['frame'] == 10


def test_sampling_bound_and_bad_media(tmp_path):
    p = _video(tmp_path, (_solid(80) for _ in range(510)))
    r = inspect_render(p, [2, 9, 17])
    assert r['ok'] and not r['complete'] and not r['flags'] and r['samples'] <= 420
    r = inspect_render(tmp_path / 'missing.mp4', [])
    assert not r['ok'] and not r['complete'] and not r['samples'] and r['notes']
