"""Independent checks of the 0.39 editorial pass and final choice."""
from copy import deepcopy

import pytest

from backend import (auto_director as director, editorial_balance as balance,
                     narrative_selection as selection, revision_review as review,
                     source_reuse)


def shot(key, at=0, count=60, speed=1):
    return [key, at, count, speed, 'still', 'cut']


def asset(*roles, **kw):
    return dict(dict(start=0, end=6, roles=list(roles)), **kw)


def make(*shots):
    config = dict(fps=30, min_frames=15, max_shots=6, edition=39, units=[], assets={})
    plan = dict(segments=[])
    for n, item in enumerate(shots, 1):
        frames = item[2]
        config['units'].append(dict(id=n, name=f'段 {n}', frames=frames, needs=[],
                                    cues=[[0, frames, '展示操作']], sight=[]))
        plan['segments'].append(dict(id=n, shots=[item], labels=[], fx=[],
                                     focus=[], music=[1, 0, -20]))
    return config, plan


def action_case():
    cfg, plan = make(shot('demo'))
    u = cfg['units'][0]
    u['sight'] = [dict(text='旋转', range=[0, 60], roles=['turn'], sequence=True)]
    cfg['assets']['demo'] = asset('turn', role_bounds=dict(turn=[1, 5]))
    return cfg, plan


def missing_case():
    cfg, plan = make(shot('scene'))
    u = cfg['units'][0]
    u['intent'] = [dict(cue=0, direct=[], support=['hardware'])]
    u['alternates'] = ['invalid', 'display']
    cfg['assets'] = dict(scene=asset('scene'), display=asset('hardware'))
    return cfg, plan


def edits(notes):
    return [item for row in notes for item in row if item['action'] == 'apply']


def test_count_single_continuous_moving_shot_inside_requested_frames():
    cfg, plan = action_case()
    unit, seg = cfg['units'][0], plan['segments'][0]
    goal = unit['sight'][0]
    unit['sight'] += [dict(goal, range=[0, 20]), dict(goal, range=[20, 48]),
                      dict(goal, sequence=False)]
    cfg['assets']['photo'] = asset('turn', still=True)
    seg['shots'] = [shot('demo', .5, 20, 1.5), shot('demo', .75, 25, .75),
                    shot('photo', 0, 15)]
    # Local motion intervals are [10,20) and [30,45) and may not be summed.
    assert balance.sequence(cfg, unit, seg) == [15, 10, 15]


@pytest.mark.parametrize('allowed,expected', [(True, (1, .9, 60)), (False, (0, 1, 30))])
def test_retime_requires_opt_in_and_preserves_segment(allowed, expected):
    cfg, plan = action_case()
    cfg['assets']['demo'].update(retime_ok=allowed, role_bounds={'turn': [1, 2.8]})
    out, notes = balance.refine(cfg, plan)
    at, speed, count = expected
    assert out['segments'][0]['shots'] == [shot('demo', at, speed=speed)]
    assert balance.sequence(cfg, cfg['units'][0], out['segments'][0]) == [count]
    assert bool(edits(notes)) is allowed


def test_aliases_with_source_offsets_avoid_used_frames():
    cfg, plan = make(shot('master', 3), shot('trim'))
    cfg['assets'] = dict(master=asset('turn', end=12),
                         trim=asset('turn', source_id='master', source_offset=3,
                                    role_bounds={'turn': [0, 5]}))
    cfg['units'][1]['sight'] = action_case()[0]['units'][0]['sight']
    initial = deepcopy((cfg, plan))
    first = source_reuse.measure(cfg, plan['segments'])
    out, notes = balance.refine(cfg, plan)
    last = source_reuse.measure(cfg, out['segments'])
    assert (cfg, plan) == initial and out['segments'][0] == plan['segments'][0]
    assert out['segments'][1]['shots'] == [shot('trim', 2)]
    assert [first[1]['overlap_frames'], last[1]['overlap_frames']] == [60, 0]
    event, = edits(notes)
    assert event['frame'] == 0 and event['kind'] == '动作区间'
    assert '60 → 0' in event['text']
    again, logs = balance.refine(cfg, out)
    assert again == out and not edits(logs)


def test_keep_action_even_when_only_valid_range_was_used():
    cfg, plan = make(shot('d', 2), shot('d', 0))
    cfg['assets']['d'] = asset('turn', role_bounds={'turn': [2, 4]})
    unit = cfg['units'][-1]
    unit['sight'] = action_case()[0]['units'][0]['sight']
    out, notes = balance.refine(cfg, plan)
    assert balance.sequence(cfg, unit, plan['segments'][1]) == [0]
    assert balance.sequence(cfg, unit, out['segments'][1]) == [60]
    assert source_reuse.measure(cfg, out['segments'])[1]['overlap_frames'] == 60
    assert '0 → 60' in edits(notes)[0]['text']


@pytest.mark.parametrize('edition', [38, 39])
def test_real_decide_reserves_later_action_if_enabled(edition):
    cfg, plan = make(shot('d', 3), shot('d', 3))
    cfg['edition'] = edition
    cfg['assets']['d'] = asset('turn', role_bounds={'turn': [1, 5]})
    for unit in cfg['units']:
        unit['sight'] = action_case()[0]['units'][0]['sight']
    chosen, report = director.decide(cfg, plan)
    assert report['engine'] == f'0.{edition}'
    assert report['source'] == review.digest(plan)
    assert report['result'] == review.digest(chosen)
    before, after = report['sections']
    if edition == 38:
        assert chosen == plan and 'editorial39' not in before and 'editorial39' not in after
        return
    assert [s['shots'][0][1] for s in chosen['segments']] == [1, 3]
    assert before['automation']['status'] == 'repaired'
    assert before['editorial39']['items'][0]['action'] == 'apply'
    assert after['editorial39']['items'][0]['action'] == 'keep'
    assert [row['continuity']['reuse']['overlap_frames'] for row in report['sections']] == [0, 0]


@pytest.mark.parametrize('guard', [
    'no_asset', 'forbid', 'locked', 'asset_lock', 'segment_lock', 'preserve_shots',
    'screen', 'still', 'reading', 'excluded', 'repeatable', 'contact', 'reuse_ok',
    'events', 'labels', 'confirmed_fx', 'no_role_match', 'too_short', 'soft',
    'action', 'need', 'direct', 'support', 'subject_absent', 'subject_too_short',
])
def test_unsafe_fallback_preserves_picture_and_missing_evidence(guard):
    cfg, plan = missing_case()
    alt = cfg['assets']['display']
    unit, seg = cfg['units'][0], plan['segments'][0]
    if guard == 'no_asset':
        del cfg['assets']['display']
    elif guard in ('reuse_ok', 'forbid'):
        unit[guard] = ['display']
    elif guard in ('locked', 'preserve_shots'):
        unit[guard] = True
    elif guard == 'asset_lock':
        alt['locked'] = True
    elif guard == 'segment_lock':
        seg['locked'] = True
    elif guard in ('screen', 'still', 'reading', 'excluded', 'repeatable'):
        alt[guard] = True
    elif guard == 'contact':
        alt['roles'].append('contact')
    elif guard == 'events':
        unit['events'] = [['scene', 1, 30, '摆放']]
    elif guard == 'labels':
        seg['labels'] = [[29, 59, 'TR', 'tag', '原位置']]
    elif guard == 'confirmed_fx':
        seg.update(fx=[[18, 'tap']], confirmed_fx=True)
    elif guard == 'no_role_match':
        alt['roles'] = ['other']
    elif guard == 'too_short':
        alt['role_bounds'] = {'hardware': [1, 2.99]}
    elif guard == 'soft':
        alt['visual'] = {'soft': [[0, 6]]}
    elif guard == 'subject_too_short':
        alt['subject_range'] = [3, 4]
    elif guard == 'subject_absent':
        alt.update(subject_range=[0, 2], role_bounds=dict(hardware=[2, 6]))
    elif guard == 'action':
        unit['sight'] = [dict(sequence=True, range=[0, 60], roles=['scene'], text='伸手')]
    elif guard == 'need':
        unit['needs'] = [dict(text='场地', range=[0, 60], assets=['scene'], min=1)]
    else:
        unit['cues'] = [[0, 25, '场地'], [25, 60, '展示操作']]
        unit['intent'] = [dict(cue=0, **{guard: ['scene']}), dict(cue=1, support=['hardware'])]
    initial = deepcopy((cfg, plan))
    out, notes = balance.refine(cfg, plan)
    assert (cfg, plan) == initial and out == plan and not edits(notes)
    assert any(i['action'] == 'review' and '缺直接实录' in i['text'] for i in notes[0])


def test_prefer_real_primary_over_illustration_and_respect_exclusions():
    cfg, plan = missing_case()
    unit = cfg['units'][0]
    unit['intent'][0]['direct'] = ['control']
    cfg['assets']['control'] = asset('control')
    assert balance.refine(cfg, plan) == (plan, [[]])
    unit['forbid'] = ['control']
    out, notes = balance.refine(cfg, plan)
    assert out['segments'][0]['shots'][0][0] == 'display'
    assert edits(notes)[0]['kind'] == '替代镜头'
    assert notes[0][0]['action'] == 'review'


def test_choose_highest_quality_visible_window_without_changing_style():
    cfg, plan = missing_case()
    s = plan['segments'][0]
    s['shots'][0][4:] = ['out', 'fade']
    cfg['assets']['close'] = asset('hardware', role_bounds=dict(hardware=[1, 5]),
                                   subject_range=[2.5, 6],
                                   windows=[dict(start=2.5, end=2.8, quality=95)])
    cfg['units'][0]['alternates'].append('close')
    out, notes = balance.refine(cfg, plan)
    assert out['segments'][0]['shots'] == [['close', 2.5, 60, 1, 'out', 'fade']]
    assert edits(notes)[0]['kind'] == '替代镜头'
    cue, = selection.relevance(cfg, cfg['units'][0], out['segments'][0])['cues']
    assert cue['support'] == 60 and cue['direct'] == 0 and cue['illustrative']


def test_trim_already_used_does_not_count_as_fresh():
    cfg, plan = make(shot('first'), shot('scene'))
    alt, _ = missing_case()
    cfg['assets'].update(alt['assets'])
    cfg['assets']['first'] = asset('hardware', source_id='record', source_offset=4)
    cfg['assets']['display'].update(end=2, source_id='record', source_offset=4)
    cfg['units'][-1].update(intent=alt['units'][0]['intent'], alternates=['display'])
    out, notes = balance.refine(cfg, plan)
    assert out == plan and not edits(notes)
    assert notes[-1][0]['action'] == 'review'


@pytest.mark.parametrize('end', [30, 10])
def test_optional_tag_with_no_frames_is_removed_and_logged(end):
    cfg, plan = make(shot('demo'))
    cfg['assets']['demo'] = asset('scene')
    real = [1, 50, 'TR', 'tag', '实录']
    plan['segments'][0]['labels'] = [[30, end, 'TL', 'tag', '空'], real]
    old = deepcopy((cfg, plan))
    out, report = director.decide(cfg, plan)
    assert (cfg, plan) == old
    assert out['segments'][0] == dict(plan['segments'][0], labels=[real])
    note, = report['sections'][0]['automation']['edits']
    assert note['frame'] == 30 and '撤下无有效帧' in note['text']
    assert report['summary']['changes'] == 1


@pytest.mark.parametrize('mode', ['legacy', 'locked', 'protected', 'all'])
def test_invalid_protected_graphic_is_not_silently_removed(mode):
    cfg, plan = make(shot('demo'))
    cfg['assets']['demo'] = asset('scene')
    seg = plan['segments'][0]
    seg['labels'] = [[10, 10, 'TL', 'tag', '保留']]
    if mode == 'legacy':
        cfg['edition'] = 38
    elif mode == 'locked':
        cfg['units'][0]['locked'] = True
    else:
        cfg['units'][0]['confirmed_labels'] = True if mode == 'all' else deepcopy(seg['labels'])
    with pytest.raises(ValueError, match='图注或时间无效'):
        director.decide(cfg, plan)


@pytest.mark.parametrize('edition', [38, 39])
def test_selected_illustration_logs_survive_recomposition(monkeypatch, edition):
    # Only decoded-media evidence is synthetic. Run the full decision and selection.
    cfg, raw = missing_case()
    cfg['edition'] = edition
    alt = deepcopy(raw)
    alt['segments'][0]['shots'] = [shot('display', 2)]
    plan1, r1 = director.decide(cfg, raw)
    plan2, r2 = director.decide(cfg, alt, plan1)
    draft = (plan1, r1, 'a')
    revision = (plan2, r2, 'b')

    def verified(config, pair):
        content = dict(samples=6, uncertain=0, conflicts=0, missed=[], cue_hits=[], action_windows=[])
        entry = dict(penalty=0, blocked=pair[2] == 'b', flags=[], content=content)
        return dict(sha256=pair[2]*64, size=[1280, 720], sections=[entry])

    monkeypatch.setattr(selection, '_verify', verified)
    winner, report = selection.choose(cfg, draft, revision)
    assert winner == plan1 and report['result'] == review.digest(plan1)
    selection.finish(cfg, winner, report, 'c')
    row, = report['sections']
    assert row['screening']['stage'] == '已复核'
    assert row['screening']['winner'] == '初剪'
    if edition == 38:
        assert winner == raw and 'editorial39' not in row
        return
    assert winner['segments'][0]['shots'] == [shot('display')]
    assert row['editorial39'] == r1['sections'][0]['editorial39']
    assert row['editorial39'] != r2['sections'][0]['editorial39']
    assert row['editorial39'] is not r1['sections'][0]['editorial39']
    gap, change = row['editorial39']['items']
    assert gap['action'] == 'review' and gap['text'] in row['automation']['remaining']
    assert row['automation']['status'] == 'review'
    assert change in row['automation']['edits'] and change['text'] in row['changes']
    chosen, = [q for q in row['narrative']['choices'] if q['selected']]
    assert chosen['sha256'] == review.digest(winner['segments'][0])
    assert report['summary']['changes'] == len(row['changes']) == 1
