"""Offline evaluation tests. No model, production DB, or real export is needed."""
import copy
import json

import pytest

from backend import agent_runner, core, delivery, edit_evaluations as ev, editorial


@pytest.fixture
def trial(tmp_path, monkeypatch):
    monkeypatch.setattr(core, 'DATA', tmp_path)
    baseline = dict(scenes=[dict(id='s1', asset_id='a', source_in=0, frames=30)],
                    captions=[dict(start=0, end=1, text='设备接口')], fps=30,
                    audio_ranges=[[0, 1]], music_db=-24, sfx_db=-16)
    case = dict(id='a'*16, instruction='保留口播，选择合适画面', facets=list(ev.FACETS),
                trials=['test'], baseline=dict(project=baseline, files=[]))
    core.write_json(ev.folder() / (case['id']+'.json'), case)
    p = copy.deepcopy(baseline)
    p.update(id='test', revision=1, evaluation_trial=dict(case_id=case['id']),
             exports=[dict(id='film', revision=1, kind='完整成片')])
    runs = [dict(status='review', scope='full', instruction=case['instruction'],
                 completion_target='export', final_revision=1,
                 finish_checks=dict(revision=1, export_id='film', complete=True, pending=[]))]
    technical = dict(can_copy=True, file_verified=True, export_id='film', revision=1, export_revision=1)
    monkeypatch.setattr(core, 'get_project', lambda pid: p)
    monkeypatch.setattr(agent_runner, 'listing', lambda pid: runs)
    monkeypatch.setattr(editorial, 'quality_report', lambda project: dict(ready_for_render=True, issues=[]))
    monkeypatch.setattr(delivery, 'check', lambda args: technical)

    def evaluate():
        return ev.evaluate(dict(project_id=p['id'], case_id=case['id']))

    return p, runs, technical, evaluate


def test_different_shot_can_still_be_viewed(trial):
    p, _, _, evaluate = trial
    p['scenes'][0]['asset_id'] = 'alternative'
    result = evaluate()
    assert not result['automatic_match']
    assessment = result['assessment']
    assert assessment['task'] == 'completed' and assessment['technical'] == 'verified'
    assert assessment['ready_for_blind_review'] and not assessment['blockers']
    assert not assessment['quality_accepted']
    assert any('选镜' in s for s in assessment['review_notes'])
    path = core.project_dir(p['id']) / 'evaluations' / (result['id']+'.json')
    assert json.loads(path.read_text('utf8'))['assessment'] == assessment


def test_caption_and_narration_checks_are_independent(trial):
    p, _, _, evaluate = trial
    p['captions'][0]['text'] = '错误型号'
    result = evaluate()
    assert result['automatic_match']  # Six legacy facets remain unchanged.
    a = result['assessment']
    assert a['caption_text'] == 'different' and a['caption_timing'] == 'match'
    assert not a['ready_for_blind_review']
    p['captions'][0]['text'] = '设备接口'
    p['caption_suppression'] = [[0, 0.5]]
    assert evaluate()['assessment']['caption_timing'] == 'different'
    p['caption_suppression'] = []
    p['captions'][0]['end'] = 0.9
    assert evaluate()['assessment']['caption_timing'] == 'different'
    p['captions'][0]['end'] = 1
    p['audio_ranges'] = [[1, 2]]
    a = evaluate()['assessment']
    assert a['narration'] == 'different' and not a['ready_for_blind_review']


@pytest.mark.parametrize('changes,status', [
    ({'status': 'budget'}, 'budget'), ({'status': 'queued'}, 'running'),
    ({'final_revision': 0}, 'stale'), ({'continuation_stalled': True}, 'stalled'),
    ({'instruction': '另一项任务'}, 'incomplete'), ({'completion_target': 'review'}, 'review'),
    ({'finish_checks': dict(revision=1, export_id='other', complete=True, pending=[])}, 'incomplete'),
    ({'finish_checks': dict(revision=1, export_id='film', complete=True, pending=[{}])}, 'incomplete'),
    ({'finish_checks': dict(revision=1, export_id='film', complete=True, pending=[],
                            dispositions={'unresolved': 1})}, 'incomplete'),
])
def test_run_is_not_a_completion_claim(trial, changes, status):
    _, runs, _, evaluate = trial
    runs[0].update(changes)
    a = evaluate()['assessment']
    assert a['task'] == status and a['technical'] == 'verified'
    assert not a['ready_for_blind_review']


def test_file_verification_and_missing_export(trial):
    p, runs, technical, evaluate = trial
    technical['file_verified'] = False
    a = evaluate()['assessment']
    assert a['technical'] == 'blocked' and not a['ready_for_blind_review']
    runs.clear()
    p['exports'][0]['revision'] = 0
    a = evaluate()['assessment']
    assert a['technical'] == 'missing_export' and a['task'] == 'not_run'
    assert not a['ready_for_blind_review']


def test_invalid_baseline_prevents_review(trial, monkeypatch):
    _, _, _, evaluate = trial
    monkeypatch.setattr(ev.transfer, 'resolve', lambda *args: ([{'status': 'missing'}], {}))
    result = evaluate()
    assert not result['automatic_match']
    a = result['assessment']
    assert a['caption_text'] == a['caption_timing'] == a['narration'] == 'stale_baseline'
    assert not a['ready_for_blind_review']


def test_project_errors_prevent_review_even_with_a_verified_file(trial, monkeypatch):
    _, _, _, evaluate = trial
    monkeypatch.setattr(editorial, 'quality_report',
                        lambda project: dict(ready_for_render=False, issues=[dict(severity='error')]))
    a = evaluate()['assessment']
    assert a['task'] == 'completed' and a['technical'] == 'verified'
    assert not a['ready_for_blind_review'] and a['blockers']


def test_no_evidence_is_not_a_match():
    assert ev._comparison(ev._narration({}), ev._narration({}), True) == 'not_available'
    assert ev._comparison(ev._timing({}), ev._timing({}), True) == 'not_available'
    assert ev._comparison([], [], True) == 'not_available'
