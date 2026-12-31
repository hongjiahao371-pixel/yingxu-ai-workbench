from copy import deepcopy

import cv2
import numpy as np

from backend import visual_novelty as vn


def scene(shift=0):
    img = np.full((180, 320, 3), 80, np.uint8)
    cv2.line(img, (0, 150), (320, 150), (240, 240, 240), 11)
    cv2.circle(img, (160 + shift, 90), 45, (0, 190, 100), -1)
    cv2.rectangle(img, (28, 15), (75, 38), (132, 140, 200), -1)
    return img


def track(*images):
    return dict(start=0, step=.2, end=len(images) / 5,
                samples=[[i / 5, vn.signature(img)] for i, img in enumerate(images)])


def shot(key, t=0, n=30, rate=1.):
    return [key, t, n, rate, 'still', 'cut']


def setup_case(*sections):
    tracks = {k: track(*([scene(x)] * 20)) for k, x in [('a', 0), ('b', 5), ('c', 100)]}
    cfg = dict(fps=30, units=[dict(frames=sum(x[2] for x in s)) for s in sections],
               assets={k: {} for k in tracks}, novelty=tracks)
    return cfg, [dict(shots=list(s)) for s in sections]


def test_closest_cross_asset_prefix_and_unique_later_frames():
    cfg, segs = setup_case([shot('a'), shot('c')], [shot('b')], [shot('b')])
    saved = deepcopy((cfg, segs))
    rows = vn.measure(cfg, segs)
    assert [r['frames'] for r in rows] == [0, 30, 30]
    assert 0 < rows[1]['penalty'] < rows[2]['penalty'] == 12
    assert 0 < rows[1]['pairs'][0]['similarity'] < 1
    assert rows[2]['pairs'] == [dict(shot=0, prior_section=1, prior_shot=0, frames=30, similarity=1.)]
    assert rows[:2] == vn.measure(cfg, segs[:2])
    assert (cfg, segs) == saved


def test_retimed_partial_recurrence_and_updated_index():
    cfg, segs = setup_case([shot('a')], [shot('b', 1, 60, .5)])
    cfg['novelty']['b'] = track(*([scene(100)] * 5 + [scene()] * 2 + [scene(100)] * 3))
    result = vn.measure(cfg, segs)[1]
    assert result['frames'] == 24
    cfg['novelty']['b'] = cfg['novelty']['c']
    assert not vn.measure(cfg, segs)[1]['frames']


def test_continuous_source_and_separate_events_with_same_setup():
    cfg, segs = setup_case([shot('a'), shot('a', 1)])
    assert vn.measure(cfg, segs)[0]['frames'] == 0
    segs[0]['shots'][1][1] = 2
    assert vn.measure(cfg, segs)[0]['frames'] == 30
    cfg['units'][0]['events'] = [['a', .5, 15, '甲'], ['a', 2.5, 45, '乙']]
    assert not vn.measure(cfg, segs)[0]['penalty']


def test_explicit_reprise_and_required_evidence():
    cfg, segs = setup_case([shot('a')], [shot('a')])
    base = vn.measure(cfg, segs)[1]
    cfg['units'][1]['needs'] = [dict(assets=['a'], range=[0, 30], min=20)]
    reduced = vn.measure(cfg, segs)[1]
    assert 0 < reduced['penalty'] < base['penalty'] and reduced['frames'] == 30
    cfg['units'][1]['reuse_ok'] = ['a']
    assert not vn.measure(cfg, segs)[1]['frames']
    cfg['units'][1]['reuse_ok'] = []
    cfg['assets']['a']['repeatable'] = True
    assert not vn.measure(cfg, segs)[1]['frames']


def test_no_pixels_no_recurrence():
    cfg, segs = setup_case([shot('a'), shot('a')])
    cfg['novelty']['a'] = track(*([np.zeros_like(scene())] * 10))
    assert vn.measure(cfg, segs) == [dict(frames=0, penalty=0., pairs=[])]
    del cfg['novelty']
    assert not vn.measure(cfg, segs)[0]['frames']


def test_local_sources_still_and_pts_range(tmp_path):
    still = tmp_path / 'still.png'
    still.write_bytes(cv2.imencode('.png', scene())[1].tobytes())
    photo = vn.index_file(still, still=True)
    assert photo == dict(still=True, samples=[[0., vn.signature(scene())]])
    video = tmp_path / 'motion.avi'
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*'MJPG'), 10., (320, 180))
    assert writer.isOpened()
    try:
        for i in range(20):
            writer.write(scene(100 if i < 10 else 0))
    finally:
        writer.release()
    footage = vn.index_file(video, 1., 2.)
    assert [t for t, _ in footage['samples']] == [1., 1.2, 1.4, 1.6, 1.8]
    assert str(tmp_path) not in str(footage)
    cfg, segs = setup_case([shot('a')], [shot('b', 1)])
    cfg['assets']['a']['still'] = True
    cfg['novelty'].update(a=photo, b=footage)
    assert vn.measure(cfg, segs)[1]['frames'] == 30
