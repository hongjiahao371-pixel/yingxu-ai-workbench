import json
import pytest
from backend import core, agent_api, agent_runner as ar
from backend.agent_failure import narration_recovery
from test_narration import voice, args
from test_agent_runner import response, wait


def failed_call(p, operations, revision=1):
    return response('narration_patch', {'project_id': p['id'], 'expected_revision': revision,
                                      'operations': operations})['tool_calls'][0]


def test_worker_reports_actual_draft_after_atomic_batch_failure(voice, monkeypatch):
    p, _ = voice
    take = args(p)['takes'][0]
    agent_api.execute('narration_patch', {'project_id': p['id'], 'expected_revision': 0,
                      'operations': [{'op': 'upsert_take', 'take': take}]}, None)
    before = core.get_project(p['id'])
    call = failed_call(p, [{'op': 'remove_take', 'take_id': 'correct'},
                          {'op': 'remove_take', 'take_id': 'never-saved'}])
    seen = []
    def model(config, messages, *_):
        if not seen:
            seen.append(True)
            return {'tool_calls': [call]}, {}
        failure = json.loads(next(m['content'] for m in reversed(messages) if m['role'] == 'tool'))
        assert '要移除的选段不存在' in failure['error']
        recovery = failure['recovery']
        assert recovery['revision_unchanged_since_expected']
        assert recovery['saved_take_count'] == 1 and recovery['current_revision'] == 1
        assert recovery['requested_take_state'] == [
            {'take_id': 'correct', 'exists_in_saved_draft': True},
            {'take_id': 'never-saved', 'exists_in_saved_draft': False}]
        assert recovery['next_read']['arguments']['project_id'] == p['id']
        seen.append(recovery)
        return {'content': '错误已保留，先重新读取草案。'}, {}
    monkeypatch.setattr(core, 'provider_config', lambda: {'base_url': 'https://example.invalid/v1', 'model': 'test', 'timeout': 10})
    monkeypatch.setattr(core, 'api_key', lambda: '')
    monkeypatch.setattr(ar, 'request_model', model)
    run = ar.start(p['id'], {'scope': 'full', 'instruction': '核对失败批次', 'request_limit': 2}, None)
    result = wait(run['id'])
    assert result['status'] == 'review' and len(seen) == 2
    assert core.get_project(p['id']) == before  # No partial removal or automatic retry.


def test_changed_revision_is_not_reported_as_rollback(voice):
    p, _ = voice
    info = narration_recovery({'project_id': p['id'], 'scope': 'full'}, failed_call(p, [], revision=7))
    assert not info['revision_unchanged_since_expected']
    assert '不能推断' in info['instruction']


@pytest.mark.parametrize('case', ['scope', 'other_project', 'invalid_json', 'wrong_tool'])
def test_recovery_does_not_expand_scope_or_hide_original_error(voice, case):
    p, _ = voice
    run = {'project_id': p['id'], 'scope': 'full'}
    call = failed_call(p, [])
    if case == 'scope': run['scope'] = 'labels'
    if case == 'other_project': call['function']['arguments'] = json.dumps({'project_id': 'other', 'operations': []})
    if case == 'invalid_json': call['function']['arguments'] = 'not json'
    if case == 'wrong_tool': call['function']['name'] = 'run_job'
    assert narration_recovery(run, call) is None


def test_recovery_is_bounded(voice):
    p, _ = voice
    call = failed_call(p, [{'op': 'remove_take', 'take_id': f'T{i}'} for i in range(100)])
    info = narration_recovery({'project_id': p['id'], 'scope': 'full'}, call)
    assert len(info['requested_take_state']) == 40 and info['requested_take_state_truncated']
