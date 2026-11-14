import copy,threading
import pytest
from backend import core,agent_runner as ar
from backend.agent_continuation import nudge
from backend.server import start_job
from test_agent_runner import project,start,wait,response,op


def run_options(tmp_path):
    return {'scope':'full','request_limit':None,'delivery_directory':str(tmp_path/'delivery')}


def test_unlimited_full_delivery_summary_does_not_immediately_finish(project,monkeypatch,tmp_path):
    messages=[]
    def model(config,history,*args):
        messages.append(copy.deepcopy(history));return {'content':'我会继续剪辑下一步。'},{}
    monkeypatch.setattr(ar,'request_model',model)
    r=wait(start(project,**run_options(tmp_path))['id'])
    assert r['requests']==3 and r['status']=='review' and r['request_limit'] is None
    assert '停止空转' in r['message'] and r['continuation_stalled']
    assert sum(e['kind']=='unfinished_continue' for e in r['events'])==2
    assert 'execution_checkpoint' in messages[1][-1]['content']
    assert core.get_project(project['id'])['revision']==0


def test_real_edit_after_nudge_executes_once_and_resets_stall(project,monkeypatch,tmp_path):
    calls=[]
    def model(*args):
        calls.append(1)
        if len(calls)==2:return response('project_edit',{'project_id':project['id'],'scope':'full','expected_revision':0,'operations':[op(project)]}),{}
        return {'content':'阶段记录。'},{}
    monkeypatch.setattr(ar,'request_model',model)
    r=wait(start(project,**run_options(tmp_path))['id'])
    assert r['requests']==5 and core.get_project(project['id'])['revision']==1
    assert len(r['history_steps'])==1 and r['history_steps'][0]['succeeded']


@pytest.mark.parametrize('change',[{'scope':'inspect'},{'scope':'labels'},{'request_limit':20},{'delivery_directory':''}])
def test_other_scopes_or_budgets_are_not_extended(project,change,tmp_path):
    r=run_options(tmp_path);r.update(change)
    assert nudge(r,project,{'stage':'editing','next_steps':['继续编排']}) is None
    assert 'unfinished_continuation' not in r


@pytest.mark.parametrize('stage',['exported','technically_checked','copied'])
def test_exported_state_requires_review_instead_of_forcing_acceptance(project,tmp_path,stage):
    assert nudge(run_options(tmp_path),project,{'stage':stage,'next_steps':['回听实际声音']}) is None


def test_manual_stop_after_text_response_has_priority(project,monkeypatch,tmp_path):
    entered=threading.Event();release=threading.Event()
    def model(*args):
        entered.set();release.wait(5);return {'content':'本轮总结'},{}
    monkeypatch.setattr(ar,'request_model',model)
    started=start(project,**run_options(tmp_path));assert entered.wait(3)
    ar.stop_run(started['id']);release.set();r=wait(started['id'])
    assert r['status']=='stopped' and r['requests']==1
    assert not any(e['kind']=='unfinished_continue' for e in r['events'])


def test_service_error_does_not_enter_continuation(project,monkeypatch,tmp_path):
    def model(*args):raise ValueError('model service unavailable')
    monkeypatch.setattr(ar,'request_model',model)
    r=wait(start(project,**run_options(tmp_path))['id'])
    assert r['status']=='error' and r['requests']==1
    assert not any(e['kind']=='unfinished_continue' for e in r['events'])


def test_resume_explicit_feedback_clears_previous_stall(project,monkeypatch,tmp_path):
    monkeypatch.setattr(ar,'request_model',lambda *args:({'content':'阶段汇报'},{}))
    r=wait(start(project,**run_options(tmp_path))['id']);assert r['requests']==3
    r=wait(ar.resume(r['id'],{'instruction':'新的信息，请继续核对'},start_job)['id'])
    assert r['requests']==6 and r['request_limit'] is None
