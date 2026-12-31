from copy import deepcopy

import pytest

from backend import editorial_balance, source_reuse, source_schedule


def fixture(*starts):
    asset = dict(roles=['pour'], start=0, end=8, role_bounds={'pour': [1, 7]})
    cfg = dict(edition=43, fps=30, assets={'take': asset}, units=[])
    plan = dict(segments=[])
    for i, start in enumerate(starts):
        cfg['units'].append(dict(id=i, frames=60, cues=[[0, 60, '倒水']],
            sight=[dict(range=[0, 60], roles=['pour'], sequence=True)],
            intent=[dict(cue=0, direct=['pour'])], recall=True))
        plan['segments'].append(dict(id=i, shots=[['take', start, 60, 1, 'in', 'cut']],
                                     fx=[], labels=[], music=[1, 0, -21]))
    return cfg, plan


def overlaps(cfg, plan):
    return sum(x['overlap_frames'] for x in source_reuse.measure(cfg, plan['segments']))


def test_preserve_authored_edits_and_place_multiple_owners():
    cfg, plan = fixture(1, 1, 1)
    original = deepcopy((cfg, plan))
    out, notes = source_schedule.schedule(cfg, plan)
    assert (cfg, plan) == original and out is not plan
    assert overlaps(cfg, plan) == 120 and overlaps(cfg, out) == 0
    assert out['segments'][0] == plan['segments'][0]
    assert len(notes) == 3
    for seg, new, logs in zip(plan['segments'], out['segments'], notes):
        assert new == dict(seg, shots=new['shots'])
        assert new['shots'][0][2:] == seg['shots'][0][2:]
        assert all(x['kind'] == '跨段调度' and x['frame'] == 0 and x['action'] == 'apply' for x in logs)
    assert source_schedule.schedule(cfg, out) == (out, [[], [], []])


def test_alias_with_locked_later_take_and_unused_nonadjacent_footage():
    cfg, plan = fixture(1, 1, 0)
    cfg['assets']['alias'] = dict(start=0, end=2, source_id='take', source_offset=1)
    cfg['assets']['bridge'] = dict(start=0, end=3)
    plan['segments'][1]['shots'][0][0] = 'bridge'
    plan['segments'][2]['shots'][0][0] = 'alias'
    cfg['units'][2]['locked'] = True
    out, notes = source_schedule.schedule(cfg, plan)
    assert out['segments'][1:] == plan['segments'][1:]
    assert overlaps(cfg, out) == 0 and notes[0][0]['action'] == 'apply'


@pytest.mark.parametrize('pin', [
    'locked', 'preserve_shots', 'required', 'must_use', 'source_audio', 'recorded_events',
    'confirmed_fx', 'action_windows', 'opening', 'locked_asset', 'labels', 'confirmed_label',
    'events', 'screen', 'reading', 'excluded', 'contact', 'role_bounds', 'subject_range',
    'safe_range', 'supported', 'soft', 'overexposed', 'underexposed', 'quality', 'peak', 'beat', 'need',
])
def test_no_trade_of_an_obligation_for_unused_footage(pin):
    cfg, plan = fixture(1, 1)
    cfg['units'][0]['locked'] = True
    unit, seg, asset = cfg['units'][1], plan['segments'][1], cfg['assets']['take']
    if pin == 'labels':
        seg['labels'] = [[10, 40, 'TL', 'tag', '倒水动作']]
    elif pin == 'confirmed_label':
        seg.update(confirmed_labels=True, labels=[[5, 40, 'TL', 'tag', '样本示意']])
    elif pin == 'locked_asset':
        asset['locked'] = True
    elif pin in ('screen', 'reading', 'excluded'):
        asset[pin] = True
    elif pin in ('must_use', 'required'):
        unit[pin] = ['take']
    elif pin == 'contact':
        asset['roles'].append(pin)
    elif pin == 'events':
        unit[pin] = [['take', 2, 30, '倒水']]
    elif pin == 'role_bounds':
        asset[pin] = dict(pour=[1, 3])
    elif pin in ('subject_range', 'safe_range'):
        asset[pin] = [1, 3]
    elif pin == 'supported':
        asset['visual'] = {pin: [1, 3]}
    elif pin in ('soft', 'underexposed', 'overexposed'):
        asset['visual'] = {pin: [[3, 8]]}
    elif pin == 'quality':
        asset['windows'] = [dict(start=3, end=8, quality=40)]
    elif pin == 'peak':
        asset['expressions'] = [dict(kind='reaction', start=1, end=5, peak=[1, 1.4])]
    elif pin in ('beat', 'need'):
        goal = dict(range=[0, 60], text='倒水', assets=['take'], min=40)
        if pin == 'beat':
            unit['beats'] = [dict(goal, source_by_asset={'take': [1, 3]})]
        else:
            unit['needs'] = [dict(goal, source=[1, 3])]
    else:
        unit[pin] = True
    out, notes = source_schedule.schedule(cfg, plan)
    assert out == plan
    assert notes[1][0]['action'] == 'review'


@pytest.mark.parametrize('guard', ['missing', 'forbid', 'unrelated', 'short', 'example', 'ok'])
def test_only_authorized_alternate_with_matching_semantics(guard):
    cfg, plan = fixture(1, 1)
    cfg['units'][0]['locked'] = True
    cfg['assets']['take']['end'] = 3
    cfg['assets']['take']['role_bounds']['pour'][1] = 3
    unit = cfg['units'][1]
    unit['alternates'] = ['other']
    alt = cfg['assets']['other'] = dict(roles=['pour'], start=0, end=4)
    if guard == 'missing':
        unit['alternates'] = []
    if guard == 'unrelated':
        alt['roles'] = ['surface']
    if guard == 'forbid':
        unit['forbid'] = ['other']
    if guard == 'short':
        alt['role_bounds'] = {'pour': [0, 1.9]}
    if guard == 'example':
        unit['intent'] = [dict(cue=0, direct=[], support=['pour'])]
    out, _ = source_schedule.schedule(cfg, plan)
    assert (overlaps(cfg, out) == 0) == (guard == 'ok')
    assert out['segments'][0] == plan['segments'][0]


def test_opted_in_slowdown_preserves_continuous_role_and_illustration():
    cfg, plan = fixture(1, 1)
    src = cfg['assets']['take']
    src.update(role_bounds={'pour': [1, 4]})
    unit = cfg['units'][1]
    unit['intent'] = [dict(cue=0, direct=[], support=['pour'])]
    plan['segments'][1]['labels'] = [[2, 48, 'TL', 'tag', '画面示例']]
    normal, _ = source_schedule.schedule(cfg, plan)
    assert overlaps(cfg, normal) == 30
    src['retime_ok'] = True
    out, _ = source_schedule.schedule(cfg, plan)
    assert overlaps(cfg, out) < overlaps(cfg, normal)
    assert out['segments'][1]['labels'] == plan['segments'][1]['labels']
    for u, s in zip(cfg['units'], out['segments']):
        assert editorial_balance.sequence(cfg, u, s) == [60]
        assert .7 <= s['shots'][0][3] <= 1


def test_authorized_reprise_has_no_notes():
    cfg, plan = fixture(1, 1)
    cfg['units'][1]['reuse_ok'] = ['take']
    assert source_schedule.schedule(cfg, plan) == (plan, [[], []])


def test_reprise_reserves_its_first_owner_even_if_there_is_another_collision():
    cfg, plan = fixture(1, 1, 1)
    cfg['units'][1]['locked'] = True
    cfg['units'][2]['reuse_ok'] = ['take']
    out, notes = source_schedule.schedule(cfg, plan)
    assert out == plan and notes[0] == notes[2] == []
