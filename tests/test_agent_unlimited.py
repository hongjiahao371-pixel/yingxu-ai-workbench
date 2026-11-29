"""Explicit unlimited mode removes only the request ceiling, not stop/error gates."""
import threading
import pytest
from backend import agent_runner as ar,core
from backend.server import start_job
from test_agent_runner import project,start,wait,response,op


@pytest.mark.parametrize('scope',['inspect','labels','color','audio','full'])
def test_start_and_resume_only_request_progress_writes_when_scope_allows(project,monkeypatch,scope):
    from backend.agent_progress import INSTRUCTION
    captured=[]
    def model(config,messages,tools,vision):
        captured.append([m.get('content','') for m in messages if isinstance(m.get('content'),str)])
        return {'content':'本轮检查结束，未修改内容。'},{}
    monkeypatch.setattr(ar,'request_model',model)
    r=wait(start(project,scope=scope)['id'])
    assert any(INSTRUCTION in s for s in captured[-1])==(scope=='full')
    r=wait(ar.resume(r['id'],{'instruction':'继续只核对现有依据'},start_job)['id'])
    assert r['status']=='review'
    assert any(INSTRUCTION in s for s in captured[-1])==(scope=='full')

def test_continuous_run_crosses_24_with_counted_vision(project,monkeypatch):
    p=project;calls=[]
    def model(config,messages,tools,vision):
        calls.append(vision)
        if vision:return {'content':'仅单帧观察。'}, {'total_tokens':2}
        if len(calls)==1:return response('inspect_frame',{'project_id':p['id'],'asset_id':'a','seconds':0}),{}
        if len(calls)<27:return response('project_read',{'project_id':p['id']},f'c{len(calls)}'),{}
        return {'content':'执行记录已保存；此测试不代表成片验收。'},{}
    monkeypatch.setattr(ar,'request_model',model)
    r=wait(start(p,request_limit=None,allow_vision=True)['id'])
    assert r['requests']==27 and r['request_limit'] is None and r['status']=='review'
    assert calls.count(True)==1 and len(r['usage'])==27

def test_resume_cancels_old_ceiling_and_preserves_unlimited(project,monkeypatch):
    p=project
    monkeypatch.setattr(ar,'request_model',lambda *a:(response('project_read',{'project_id':p['id']}),{}))
    r=wait(start(p,request_limit=1)['id']);assert r['status']=='budget'
    monkeypatch.setattr(ar,'request_model',lambda *a:({'content':'已检查'},{}))
    r=wait(ar.resume(r['id'],{'request_limit':None,'instruction':'取消次数上限'},start_job)['id'])
    assert r['request_limit'] is None and r['requests']==2
    r=wait(ar.resume(r['id'],{},start_job)['id']);assert r['request_limit'] is None and r['requests']==3
    r=wait(ar.resume(r['id'],{'additional_requests':2},start_job)['id']);assert r['request_limit']==5

def test_unlimited_manual_stop_prevents_returned_mutation(project,monkeypatch):
    p=project;entered=threading.Event();release=threading.Event()
    def model(*a):
        entered.set();release.wait(5)
        return response('project_edit',{'project_id':p['id'],'expected_revision':0,'scope':'labels','operations':[op(p)]}),{}
    monkeypatch.setattr(ar,'request_model',model)
    r=start(p,request_limit=None);assert entered.wait(3)
    ar.stop_run(r['id']);release.set();r=wait(r['id'])
    assert r['status']=='stopped' and r['requests']==1 and core.get_project(p['id'])['revision']==0

def test_unlimited_service_error_is_not_retried(project,monkeypatch):
    calls=[]
    def failed(*a):calls.append(1);raise ValueError('quota exhausted')
    monkeypatch.setattr(ar,'request_model',failed)
    r=wait(start(project,request_limit=None)['id'])
    assert r['status']=='error' and r['requests']==1 and len(calls)==1

def test_unlimited_still_stops_three_tool_failures(project,monkeypatch):
    monkeypatch.setattr(ar,'request_model',lambda *a:(response('project_read',{'project_id':'wrong-project'}),{}))
    r=wait(start(project,request_limit=None)['id']);assert r['status']=='error' and r['requests']==3

def test_unlimited_is_explicit_and_conflicting_resume_does_not_change_record(project,monkeypatch):
    monkeypatch.setattr(ar,'request_model',lambda *a:({'content':'已检查'},{}))
    r=wait(ar.start(project['id'],{'instruction':'检查工程'},start_job)['id'])
    assert r['request_limit']==8
    for body in ({'request_limit':0},{'request_limit':None,'additional_requests':4}):
        with pytest.raises(ValueError):ar.resume(r['id'],body,start_job)
        assert ar.read(r['id'])==r
