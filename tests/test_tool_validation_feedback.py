import copy
import pytest
from backend import agent_api


def test_missing_progress_fields_are_reported_in_one_failure():
    args = dict(project_id='project', key='shot', phase='storyboard',
                status='decided', decision='已选择画面', asset_ids=['asset'])
    original = copy.deepcopy(args)
    with pytest.raises(ValueError) as caught:
        agent_api.validate_arguments('progress_record', args)
    assert "'expected_revision' is a required property" in str(caught.value)
    assert "'basis' is a required property" in str(caught.value)
    assert args == original  # No guessed revision or evidence is filled in.


def test_independent_invalid_values_remain_strict():
    with pytest.raises(ValueError) as caught:
        agent_api.validate_arguments('listening_align', dict(
            project_id='p', reference_asset_id='a', target_asset_id='b',
            reference_start=-1, seconds=40))
    assert 'reference_start' in str(caught.value)
    assert 'seconds' in str(caught.value)


def test_many_errors_have_bounded_feedback(monkeypatch):
    entry = agent_api.tool('feedback_test', 'test',
                          {f'field{i}': agent_api.S for i in range(30)},
                          [f'field{i}' for i in range(30)])
    monkeypatch.setattr(agent_api, 'TOOLS', [entry])
    with pytest.raises(ValueError) as caught:
        agent_api.validate_arguments('feedback_test', {})
    message = str(caught.value)
    assert message.count('is a required property') == 8
    assert '还有其他参数问题' in message
    assert len(message) < 1000


def test_valid_call_is_unchanged():
    args = dict(project_id='p', expected_revision=5, key='shot',
                phase='storyboard', status='decided', decision='已选择画面',
                basis='素材第3秒抽帧', asset_ids=['a'])
    original = copy.deepcopy(args)
    assert agent_api.validate_arguments('progress_record', args) is None
    assert args == original
