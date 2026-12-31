from copy import deepcopy

import pytest

from backend.context_link import apply


def case(a=61, b=122, text='示例 · 舔嘴走近'):
    assets = dict(one=dict(roles=['drinking']),
                  two=dict(roles=['contrast', 'portrait'], moments=[[0, .55, '正面舔嘴看镜头']]),
                  three=dict(roles=['contrast', 'idle']))
    cfg = dict(edition=39, fps=30, assets=assets)
    unit = dict(frames=154, cues=[])
    seg = dict(shots=[['one', 0, 60, 1, 'still', 'cut'],
                      ['two', 0, 52, .7, 'still', 'cut'],
                      ['three', 0, 42, 1, 'still', 'cut']],
               labels=[[a, b, 'TL', 'tag', text]], fx=[])
    return cfg, unit, seg


def test_spill_trim_exact_cut_immutable_idempotent():
    cfg, unit, seg = case()
    originals = deepcopy((cfg, unit, seg))
    out, logs = apply(cfg, unit, seg, seg)
    assert (cfg, unit, seg) == originals
    assert out == dict(seg, labels=[[61, 112, 'TL', 'tag', '示例 · 舔嘴走近']])
    assert len(logs) == 1 and logs[0]['action'] == 'move' and logs[0]['frame'] == 112
    assert apply(cfg, unit, seg, out) == (out, [])
    assert apply(dict(cfg, edition=38), unit, seg, seg) == (seg, [])


@pytest.mark.parametrize('a,b,want', [(55, 105, [60, 105]), (61, 122, [61, 112])])
def test_early_or_tail_within_same_class(a, b, want):
    cfg, u, seg = case(a, b, '正在喝水')
    for asset in cfg['assets'].values():
        asset['roles'] = ['drinking']
    out, notes = apply(cfg, u, seg, seg)
    assert out['labels'][0][:2] == want
    assert notes[0]['action'] == 'move'


@pytest.mark.parametrize('mode', ['same', 'no_matching_moment', 'retimed', 'short', 'long_spill','ambiguous'])
def test_conservative(mode):
    cfg, u, seg = case()
    if mode == 'same':
        seg['shots'][2][0] = 'two'
    elif mode == 'no_matching_moment':
        cfg['assets']['two']['moments'] = [[0, .5, '没有舔嘴']]
    elif mode == 'retimed':
        seg['shots'][1][1] = .6
    elif mode == 'short':
        seg['labels'][0][:2] = [78, 122]
    elif mode == 'long_spill':
        seg['labels'][0][:2] = [61, 128]
    elif mode == 'ambiguous':
        seg['labels'][0][:2] = [65, 151]
    out, logs = apply(cfg, u, seg, seg)
    assert out == seg and logs[0]['action'] == 'review'


@pytest.mark.parametrize('mode', ['locked', 'confirmed', 'title', 'note', 'progress'])
def test_preserve_intent(mode):
    cfg, u, seg = case()
    if mode == 'locked':
        u['locked'] = True
    elif mode == 'confirmed':
        u['confirmed_labels'] = deepcopy(seg['labels'])
    elif mode == 'title':
        seg['labels'][0][4] = '连续观察'
    else:
        seg['labels'][0][3] = mode
    assert apply(cfg, u, seg, seg) == (seg, [])


def test_no_camera_inference():
    cfg, u, seg = case(text='同机位样本')
    out, logs = apply(cfg, u, seg, seg)
    assert out == seg and len(logs) == 1 and logs[0]['action'] == 'review'
