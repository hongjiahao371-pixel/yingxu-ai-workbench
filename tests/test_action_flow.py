from copy import deepcopy

import pytest

from backend import action_flow as flow
from backend import revision_review


def fixture():
    cfg = dict(fps=25, min_frames=15, max_shots=5,
               assets={'foo': dict(start=.5, end=12), 'idle': dict(start=0, end=15)})
    u = dict(id=9, frames=90, cues=[[0, 52, '甲'], [52, 90, '乙']],
             events=[['foo', 3, 25, '甲'], ['foo', 8, 52, '乙']],
             action_windows=[dict(asset='foo', enter=2.4, at=3, clear=3.7),
                             dict(asset='foo', enter=7.52, at=8, clear=8.5)],
             recorded_events=True)
    seg = dict(id=9, shots=[['foo', 2, 33, 1, 'still', 'cut'],
                             ['foo', 7.24, 57, 1, 'still', 'cut']],
               fx=[[1, 'water']], music=[1], dips=[[8, 43, -6]], labels=[])
    return cfg, u, seg


def test_observed_windows_at_fractional_fps():
    # Measurements in a 60000/1001 fps single take, not an exported edit.
    fps = 30000/1001
    cfg = dict(fps=fps, assets={'raw': dict(start=0, end=17)}, min_frames=15)
    events = [['raw', 3.54, 55, 'A'], ['raw', 8.56, 92, 'B'], ['raw', 12.62, 137, 'C']]
    frames = [(182, 271), (454, 540), (703, 787)]
    marks = [dict(asset=k, at=s, enter=round(first/(2*fps), 6), clear=round(last/(2*fps), 6))
             for (k, s, _, _), (first, last) in zip(events, frames)]
    u = dict(id=11, frames=192, events=events, action_windows=marks, recorded_events=True,
             cues=[[0, 55, '开始'], [55, 92, 'A'], [92, 137, 'B'], [137, 192, 'C']])
    seg = dict(id=11, shots=[[k, round(s-(t-a)/fps, 6), b-a, 1, 'still', 'cut']
               for (k, s, t, _), a, b in zip(events, [0, 73, 115], [73, 115, 192])])
    assert not flow.inspect(cfg, u, seg)['events'][0]['cleared']
    out, report = flow.refine(cfg, u, seg)
    assert report == flow.inspect(cfg, u, out) and not report['flags']
    assert sum(x[2] for x in out['shots']) == 192
    assert all(15 <= x[2] and .6 <= x[3] <= 1.65 for x in out['shots'])
    assert all(e['complete'] and e['delta'] == 0 for e in report['events'])
    for e in report['events']:
        assert e['source_in'] <= e['enter'] < e['at'] < e['clear'] <= e['last_source']
        assert e['start_frame'] <= e['enter_frame'] < e['target'] < e['clear_frame'] < e['end_frame']
        # The source sound uses the same in-point and speed as the picture.
        assert abs(e['start_frame']+(e['at']-e['source_in'])*fps/e['speed']-e['target']) < .0001
    assert flow.refine(cfg, u, out) == (out, report)


def test_joint_timing_preserves_surrounding_material_and_audio():
    cfg, u, seg = fixture()
    seg['shots'].append(['idle', 4.5, 25, 1, 'in', 'fade'])
    u['frames'] += 25
    u['action_windows'].reverse()
    original = deepcopy((cfg, u, seg))
    out, report = flow.refine(cfg, u, seg)
    assert original == (cfg, u, seg)
    assert not report['flags'] and out['shots'][0][2] > 33
    assert out['shots'][-1] == seg['shots'][-1]
    assert dict(out, shots=[]) == dict(seg, shots=[])
    assert all(e['delta'] == 0 for e in revision_review.inspect_unit(u, out, cfg['assets'], 25)['events'])
    assert flow.refine(cfg, u, seg) == (out, report)


def test_last_visible_frame_needed():
    cfg, u, seg = fixture()
    u['action_windows'][0]['clear'] = 2+33/25
    report = flow.inspect(cfg, u, seg)
    assert not report['events'][0]['cleared']
    assert report['flags'][0]['frame'] == 32


@pytest.mark.parametrize('block', ['unit', 'asset', 'segment', 'forbid', 'minimum', 'evidence'])
def test_preserve_protections(block):
    cfg, u, seg = fixture()
    if block == 'unit':
        u['locked'] = True
    if block == 'asset':
        cfg['assets']['foo']['locked'] = True
    if block == 'segment':
        seg['locked'] = True
    if block == 'forbid':
        u['forbid'] = ['foo']
    if block == 'minimum':
        cfg['min_frames'] = 50
    if block == 'evidence':
        u['needs'] = [dict(text='保留乙镜头开头', range=[33, 36], min=2,
                           assets=['foo'], source=[7.2, 7.5])]
    out, report = flow.refine(cfg, u, seg)
    assert out == seg and out is not seg and report['flags']
    assert report == flow.inspect(cfg, u, seg)


def test_no_annotation_is_noop():
    cfg, u, seg = fixture()
    del u['action_windows']
    out, report = flow.refine(cfg, u, seg)
    assert out == seg and not report['events'] and not report['flags']


def test_infeasible_windows_keep_exact_contact_and_report_loss():
    cfg, u, seg = fixture()
    u['action_windows'][0]['clear'] = 5.2
    out, report = flow.refine(cfg, u, seg)
    assert report['flags'] and not report['events'][0]['cleared']
    assert all(e['delta'] == 0 for e in report['events'])
    assert all(x[3] <= 1.65 and x[2] >= 15 for x in out['shots'])
    assert all(x[1] >= .5 and x[1]+x[2]*x[3]/25 <= 12 for x in out['shots'])
    assert sum(x[2] for x in out['shots']) == u['frames']


def test_no_duplicate_mark_and_no_bad_times():
    cfg, u, seg = fixture()
    u['action_windows'].append(u['action_windows'][0])
    with pytest.raises(ValueError):
        flow.inspect(cfg, u, seg)
    u['action_windows'].pop()
    u['action_windows'][0]['clear'] = float('nan')
    with pytest.raises(ValueError):
        flow.refine(cfg, u, seg)
