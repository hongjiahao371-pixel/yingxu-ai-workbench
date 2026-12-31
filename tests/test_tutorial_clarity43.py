from copy import deepcopy

import pytest

from backend.tutorial_clarity import improve, utility


def hint(a, b, role, text, priority=1):
    return dict(start=a, end=b, roles=[role], text=text, position='TL', priority=priority)


def shot(key, n, start=0., speed=1.):
    return [key, start, n, speed, 'still', 'cut']


def example():
    u = dict(id=7, frames=210, cues=[[0, 110, '结合连续画面判断'], [110, 210, '这个角度']],
             tutorial_hints=[hint(0, 105, 'drinking', '正例 · 持续低头', 4),
                             hint(90, 155, 'contrast', '反例 · 未持续饮水', 4),
                             hint(155, 210, 'camera', '拍摄机位', 2)])
    cfg = dict(fps=30, units=[u], assets=dict(
        lead=dict(roles=['pet', 'drinking'], role_bounds={'drinking': [1.2, 2.6]},
                  subject_range=[1., 2.2]),
        other=dict(roles=['pet', 'contrast']),
        angle=dict(roles=['camera', 'equipment'])))
    s = dict(id=7, shots=[shot('lead', 105, .8, .5), shot('other', 50), shot('angle', 55)],
             labels=[], music=[1, 2, -18], fx=[[32, 'water']], focus=['动作'])
    return cfg, dict(segments=[s])


def test_coverage_order_density_and_source_bounds():
    cfg, p = example()
    before = deepcopy((cfg, p))
    q, notes = improve(cfg, p)
    u, seg = cfg['units'][0], q['segments'][0]
    tags = seg['labels']
    assert (cfg, p) == before and seg == dict(p['segments'][0], labels=tags)
    assert len(tags) == len(notes[0]) == 3
    assert 24 <= tags[0][0] < tags[0][1] <= 84
    assert 105 <= tags[1][0] < tags[1][1] <= 155 <= tags[2][0] < tags[2][1] <= 210
    assert all(x[1] < y[0] for x, y in zip(tags, tags[1:]))
    assert all(b-a >= 31 for a, b, *_ in tags)
    assert sum(b-a for a, b, *_ in tags) <= 210*.68
    assert all(e['action'] == 'apply' and e['kind'] == '教程表达' for e in notes[0])
    assert utility(cfg, u, p['segments'][0]) == 0 and utility(cfg, u, seg) == 10
    assert improve(cfg, q) == (q, [[]])
    seg['shots'][0][0] = 'other'
    assert utility(cfg, u, seg) == 6
    assert (cfg, p) == before


@pytest.mark.parametrize('flag', ['locked', 'confirmed_labels'])
def test_preserve_locks_and_unmarked_sections(flag):
    cfg, p = example()
    cfg['units'][0][flag] = True
    cfg['units'] += [dict(cfg['units'][0], id=8, **{flag: False}), dict(id=9, frames=210)]
    p['segments'] += [dict(p['segments'][0], id=8, **{flag: True}), dict(p['segments'][0], id=9)]
    assert improve(cfg, p) == (p, [[], [], []])


@pytest.mark.parametrize('text', ['后台校准完成', '猫咪发呆', '仅仅路过', '反例 · 坐着', '正在饮水',
                                  '我是完全放不下的一段非常长的示意文字'])
def test_no_inference_from_broad_role(text):
    cfg, p = example()
    cfg['units'][0]['tutorial_hints'] = [hint(100, 160, 'contrast', text)]
    q, logs = improve(cfg, p)
    assert q == p and logs[0][0]['action'] == 'review'


def test_no_frankenstein_interval_or_caption_repeat():
    cfg, p = example()
    p['segments'][0]['shots'] = [shot('lead', 105), shot('other', 25), shot('other', 25),
                                 shot('angle', 55)]
    cfg['units'][0]['cues'] = [[155, 187, '拍摄'], [187, 210, '机位']]
    cfg['assets']['lead']['reading'] = True
    q, logs = improve(cfg, p)
    assert q == p and all(e['action'] == 'review' for e in logs[0])


def test_avoid_all_existing_positions_and_respect_priority():
    cfg, p = example()
    s, u = p['segments'][0], cfg['units'][0]
    s['labels'] = [[0, 15, 'TL', 'number', '第一步'], [103, 140, 'TR', 'tag', '保留']]
    u['tutorial_hints'].reverse()
    q, _ = improve(cfg, p)
    t = q['segments'][0]['labels']
    assert len(t) == 3 and [t[0], t[2]] == s['labels']
    assert t[1][4] == '正例 · 持续低头'


def test_sample_and_camera_need_usable_retained_footage():
    cfg, p = example()
    u = cfg['units'][0]
    u['tutorial_hints'] = [hint(0, 105, 'drinking', '校准样本示意'),
                           hint(155, 210, 'camera', '拍摄机位'),
                           hint(-1, 160, 'contrast', '非法锚点'), {},
                           dict(start=0, end=160, roles=[], text='无用途')]
    cfg['assets']['angle']['still'] = True
    q, logs = improve(cfg, p)
    assert [t[4] for t in q['segments'][0]['labels']] == ['校准样本示意']
    assert [e['action'] for e in logs[0]] == ['apply', 'review']


def test_overlapping_anchors_keep_opposite_examples_distinct_after_recheck():
    from backend.context_link import apply
    from backend.semantic_recheck import refine

    cfg, p = example()
    cfg['edition'] = 43
    cfg['assets']['other'].update(roles=['contrast', 'idle', 'leaving'],
                                  role_bounds={'idle': [0, .5], 'leaving': [.5, 2]})
    u = cfg['units'][0]
    u['tutorial_hints'] = [hint(0, 155, 'drinking', '持续饮水'),
                           hint(0, 155, 'contrast', '对照 · 未持续饮水')]
    q, _ = improve(cfg, p)
    s = q['segments'][0]
    assert len(s['labels']) == 2 and utility(cfg, u, s) == 10
    linked, _ = apply(cfg, u, p['segments'][0], s)
    checked, _ = refine(cfg, u, p['segments'][0], linked)
    assert checked['labels'] == s['labels']
