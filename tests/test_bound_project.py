import copy,json,threading
import pytest
from backend import core,agent_api,agent_runner as ar,agent_history as ah
from backend.server import start_job
from test_agent_runner import project,response,start,wait,op

def test_real_run_binds_missing_project_only_and_records_model_input(project,monkeypatch):
    p=project;original={'expected_revision':0,'scope':'labels','operations':[op(p)]}
    replies=[response('project_edit',original),{'content':'待画面审阅'}]
    monkeypatch.setattr(ar,'request_model',lambda *a:(replies.pop(0),{}))
    r=wait(start(p)['id'])
    assert r['requests']==2 and r['status']=='review' and core.get_project(p['id'])['revision']==1
    step=json.loads((ah.folder(r['id'])/'step_000000.json').read_text('utf8'))
    assert step['submitted_arguments']==original
    assert step['arguments']==dict(original,project_id=p['id'])
    assert step['bound_defaults']=={'project_id':p['id']}

@pytest.mark.parametrize('explicit',['foreign','',None])
def test_explicit_wrong_project_is_never_retargeted(project,explicit):
    call=response('project_read',{'project_id':explicit})['tool_calls'][0]
    r={'id':core.uid(),'project_id':project['id'],'scope':'inspect','observed_revision':0}
    with pytest.raises(ValueError):ar.execute_step(r,call,start_job,threading.Event())
    assert json.loads(call['function']['arguments'])['project_id']==explicit
    assert 'bound_defaults' not in call

def test_no_optimistic_revision_inference(project):
    call=response('project_edit',{'scope':'labels','operations':[op(project)]})['tool_calls'][0]
    r={'id':core.uid(),'project_id':project['id'],'scope':'labels','observed_revision':0}
    with pytest.raises(ValueError,match='expected_revision'):ar.execute_step(r,call,start_job,threading.Event())
    assert core.get_project(project['id'])['revision']==0

def test_unbound_external_call_still_requires_project_id(project):
    with pytest.raises(ValueError,match='project_id'):agent_api.execute('project_read',{},None)

def test_unknown_tool_and_foreign_asset_not_granted_access(project):
    r={'id':core.uid(),'project_id':project['id'],'scope':'inspect','observed_revision':0}
    call=response('invented',{})['tool_calls'][0]
    with pytest.raises(ValueError):ar.execute_step(r,call,start_job,threading.Event())
    assert 'bound_defaults' not in call
    call=response('inspect_frame',{'asset_id':'foreign','seconds':0})['tool_calls'][0]
    with pytest.raises(ValueError):ar.execute_step(r,call,start_job,threading.Event())

def test_manual_stop_still_precedes_defaults_and_mutation(project):
    call=response('project_edit',{'expected_revision':0,'scope':'labels','operations':[op(project)]})['tool_calls'][0]
    r={'id':core.uid(),'project_id':project['id'],'scope':'labels','observed_revision':0}
    stopped=threading.Event();stopped.set()
    with pytest.raises(ValueError,match='停止'):ar.execute_step(r,call,start_job,stopped)
    assert 'bound_defaults' not in call and core.get_project(project['id'])['revision']==0
