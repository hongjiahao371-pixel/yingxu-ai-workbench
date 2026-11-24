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


def test_export_target_continues_without_delivery_directory_and_renders(project,monkeypatch):
    from pathlib import Path
    from backend import agent_api
    agent_api.execute('sound_plan',{'project_id':project['id'],'expected_revision':project['revision'],
        'cues':[],'music':{'mode':'none'},'summary':'本测试明确不配背景音乐'},None)
    replies=[{'content':'已经完成阶段检查，下一步导出。'},
             response('run_job',{'project_id':project['id'],'kind':'render'}),
             response('sound_read',{'project_id':project['id'],'section':'coverage'},'coverage'),
             response('export_scan_read',{'project_id':project['id'],'export_id':'LATEST'},'scan'),
             {'content':'完整导出结束，画面声音仍需检查。'}]
    def model(*args):
        row=replies.pop(0)
        if row.get('tool_calls') and row['tool_calls'][0]['id']=='scan':
            row=response('export_scan_read',{'project_id':project['id'],'export_id':core.get_project(project['id'])['exports'][-1]['id']},'scan')
        return row,{}
    monkeypatch.setattr(ar,'request_model',model)
    r=wait(start(project,scope='full',completion_target='export',request_limit=None)['id'])
    assert r['requests']==5 and r['status']=='review'
    assert r['completion_target']=='export' and not r['delivery_directory']
    q=core.get_project(project['id'])
    assert q['exports'] and Path(q['exports'][-1]['path']).is_file()
    from backend import export_scan
    e=q['exports'][-1]
    scan=export_scan.read({'project_id':q['id'],'export_id':e['id']})
    assert scan['file_current'] and scan['project_current']
    assert scan['frames_scanned']==round(e['duration']*q['fps'])
    assert r['workflow']['delivery_check']['file_verified']
    assert r['workflow']['latest_export'] and not r['workflow']['deliveries']
    assert sum(e['kind']=='unfinished_continue' for e in r['events'])==1
    assert r['finish_checks']['complete'] and not r['finish_checks']['full_visual_review']


def test_export_target_respects_finite_budget_and_persists_on_resume(project,monkeypatch):
    monkeypatch.setattr(ar,'request_model',lambda *args:({'content':'阶段汇报'},{}))
    r=wait(start(project,scope='full',completion_target='export',request_limit=2)['id'])
    assert r['status']=='budget' and r['requests']==2
    r=wait(ar.resume(r['id'],{'request_limit':None},start_job)['id'])
    assert r['completion_target']=='export' and r['requests']==5 and r['continuation_stalled']


def test_full_task_default_does_not_force_export(project,monkeypatch):
    monkeypatch.setattr(ar,'request_model',lambda *args:({'content':'按要求检查完成'},{}))
    r=wait(start(project,scope='full',request_limit=None)['id'])
    assert r['completion_target']=='review' and r['requests']==1 and not core.get_project(project['id'])['exports']
    r=wait(ar.resume(r['id'],{'completion_target':'export','request_limit':None},start_job)['id'])
    assert r['completion_target']=='export' and r['requests']==4
    r=wait(ar.resume(r['id'],{'completion_target':'review'},start_job)['id'])
    assert r['completion_target']=='review' and r['requests']==5


@pytest.mark.parametrize('scope',['inspect','labels','audio','color'])
def test_export_target_cannot_expand_narrow_scope(project,scope):
    with pytest.raises(ValueError,match='完整剪辑范围'):
        start(project,scope=scope,completion_target='export')


@pytest.mark.parametrize('value',['finish_everything',None,True,{}])
def test_export_target_rejects_unknown_value(project,value):
    with pytest.raises(ValueError,match='完成目标'):
        start(project,scope='full',completion_target=value)
