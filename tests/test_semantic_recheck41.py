from copy import deepcopy

import pytest

from backend.semantic_recheck import conflicts, refine
from backend import auto_director, content_watch, context_link, revision_review


def shot(key, n, start=0., speed=1.):
    return [key, start, n, speed, 'still', 'cut']


def recut():
    cfg = dict(fps=30, assets=dict(
        water=dict(roles=['pet', 'drinking'], role_bounds=dict(drinking=[1.5, 7.1])),
        other=dict(roles=['pet', 'portrait']),
        bowl=dict(roles=['idle', 'contrast'], role_bounds=dict(idle=[0, 1.64]),
                  moments=[[0, 2.1, '坐在饮水机旁，起身走开，无持续饮水']])))
    orig = dict(shots=[shot('water', 60, 4), shot('other', 52), shot('bowl', 42)],
                labels=[[1, 58, 'TL', 'tag', '示例 A · 饮水'], [61, 111, 'TR', 'tag', '示例 B · 静坐']],
                fx=[[5, 'water']], captions=['口播'])
    new = dict(deepcopy(orig), shots=[shot('water', 112, 4.2972, .75), shot('bowl', 42, .01388, .8)])
    return cfg, dict(frames=154), orig, new


def test_recut_does_not_infer_sitting_from_a_negative_example():
    args = recut()
    before = deepcopy(args)
    out, log = refine(*args)
    assert before == args
    assert out == dict(args[-1], labels=args[-1]['labels'][:1])
    assert len(log) == 1 and log[0]['action'] == 'apply' and log[0]['frame'] == 61
    assert refine(*args[:3], out) == (out, [])
    out['shots'][0][1] = 0
    assert before == args


@pytest.mark.parametrize('text', ['静坐', '在旁张望', '起身离开', '只是坐着', '路过', '静静坐着'])
def test_opposites(text):
    assert conflicts(text, ['drinking'])
    assert not conflicts(text, ['drinking', 'contrast'])
    assert not conflicts(text, ['pet'])
    assert conflicts('饮水样本', ['contrast'])


@pytest.mark.parametrize('text', ['静坐吗', '不是静坐', '静坐还是在喝水', '静坐与饮水对比',
                                  '连续观察', '静坐？', '静坐判断标准', '饮水机', '喝水量'])
def test_abstain(text):
    cfg, u, orig, s = recut()
    s['labels'][1][4] = text
    assert not conflicts(text, ['drinking'])
    assert not conflicts(text, ['contrast'])
    assert refine(cfg, u, orig, s) == (s, [])


def test_precise_interval_speed_and_no_overlap():
    cfg, u, orig, s = recut()
    s['shots'][1] = shot('bowl', 42, .2, .75)
    cfg['assets']['bowl'].update(subject_range=[.3, 1.2], moments=[[.25, 1.1, '猫在碗边静坐']])
    out, _ = refine(cfg, u, orig, s)
    assert out['labels'][1][:2] == [116, 148]
    assert refine(cfg, u, orig, out) == (out, [])
    s['labels'].append([114, 150, 'TR', 'tag', '已保留'])
    assert refine(cfg, u, orig, s)[0]['labels'] == s['labels'][::2]


@pytest.mark.parametrize('desc', ['没有静坐', '猫静坐，起身离开', '静坐'])
def test_weak_or_too_short(desc):
    cfg, u, orig, s = recut()
    cfg['assets']['bowl']['moments'] = [[.1, .5, desc]]
    assert refine(cfg, u, orig, s)[0]['labels'] == s['labels'][:1]


def test_unknown_and_out_of_bounds():
    cfg, u, orig, s = recut()
    cfg['assets']['water']['role_bounds']['drinking'] = [1.5, 5.8]
    out, notes = refine(cfg, u, orig, s)
    assert out == s and {x['action'] for x in notes} == {'review'}


def test_ambiguous_whole_file_roles_cannot_prove_a_pose_wrong():
    cfg, u, orig, s = recut()
    cfg['assets']['water'] = dict(roles=['drinking', 'contrast'])
    out, notes = refine(cfg, u, orig, s)
    assert out == s and {x['action'] for x in notes} == {'review'}


def test_protected_and_unrelated_labels():
    cfg, u, orig, s = recut()
    for opt in [dict(locked=True), dict(confirmed_labels=True),
                dict(confirmed_labels=s['labels'][1:]), dict(events=[['other', 0, 61, '静坐']])]:
        assert refine(cfg, dict(u, **opt), orig, s) == (s, [])
    s['labels'][1][3] = 'progress'
    assert refine(cfg, u, orig, s) == (s, [])


def test_decision_report_exposes_semantic_change_and_preserves_legacy():
    cfg, u, _, s = recut()
    for asset in cfg['assets'].values():
        asset.update(start=0, end=10)
    u.update(id=1, cues=[[0, 112, '看看这个动作'], [112, 154, '再看第二段']], needs=[])
    cfg.update(edition=41, units=[u], min_frames=15, max_shots=6)
    plan = dict(segments=[dict(s, id=1, focus=[], music=[1, 0, -20])])
    before = deepcopy(plan)
    legacy, _ = auto_director.decide(dict(cfg, edition=40), plan)
    out, report = auto_director.decide(cfg, plan)
    assert plan == before
    assert legacy['segments'][0]['labels'] == s['labels']
    assert out['segments'][0] == dict(legacy['segments'][0], labels=s['labels'][:1])
    row = report['sections'][0]
    event, = [z for z in row['linkage'] if z['kind'] == '图注语义复核']
    assert event['action'] == 'apply' and event['frame'] == 61
    assert event in row['automation']['edits'] and event['text'] in row['changes']
    assert report['result'] == revision_review.digest(out)
    selected, = [c for c in row['narrative']['choices'] if c['selected']]
    assert selected['plan'] == out['segments'][0]


@pytest.mark.parametrize('text', ['路过还是喝水', '不是路过', '是否在发呆', '饮水与静坐对比', '回头了吗？'])
def test_question_survives_initial_binding(text):
    cfg, u, orig, s = recut()
    s['labels'][1][4] = text
    cfg.update(edition=41)
    out, logs = context_link.apply(cfg, u, orig, s)
    assert out == s and not logs
    assert refine(cfg, u, orig, out) == (s, [])


def test_confirmation_in_submitted_segment_survives_initial_binding():
    cfg, u, orig, s = recut()
    orig['labels'][1][4] = s['labels'][1][4] = '低头饮水'
    cfg.update(edition=41)
    s['shots'] = [shot('bowl', 154)]
    orig.update(confirmed_labels=True)
    out, _ = context_link.apply(cfg, u, orig, s)
    assert out['labels'] == s['labels']


def observed(text='示例 B · 静坐', edition=41, visible=True, ticks=(4, 12, 16), uncertain=(), cross=False):
    item = dict(name='喝水', roles=['drinking'], confidence=.92, margin=.04)
    obs = {t: dict(item, certain=t not in uncertain) for t in ticks}
    shots = [shot('one', 15), shot('two', 15)] if cross else [shot('one', 30)]
    s = dict(shots=shots, labels=[[1, 29, 'TL', 'tag', text]])
    return content_watch.describe(dict(edition=edition, fps=30), {}, s, obs, {(t, 0): visible for t in ticks})


def test_visible_contradiction_only_in_new_edition():
    assert not observed(edition=40)['blocked']
    result = observed()
    assert result['blocked'] and result['conflicts'] == 2
    assert '连续实拍相反' in result['flags'][0]['text']
    assert observed(text='路过吗', visible=False)['blocked']  # absent graphic is a separate defect


@pytest.mark.parametrize('change', [
    dict(visible=None), dict(text='路过还是喝水'), dict(text='静坐对比'), dict(cross=True),
    dict(uncertain=[12]), dict(ticks=(4, 6, 8)), dict(ticks=(2, 21, 24)),
    dict(ticks=(2, 9, 10, 12, 20), uncertain=[10])])
def test_no_hard_veto_without_continuous_evidence(change):
    assert not observed(**change)['blocked']
