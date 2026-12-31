import base64
import copy
import json

import cv2
import httpx
import numpy as np
import pytest
from backend import model_trial as trial, agent_runner as runner, core
from test_workbench import project, client


@pytest.fixture
def config(monkeypatch):
    conf=dict(base_url='http://127.0.0.1:1234/v1',model='local',vision_model='eye',vision=True)
    monkeypatch.setattr(core,'provider_config',lambda:conf.copy())
    return dict(confirm=True,visual=False,expected=runner.signature(conf))


def reply(shift):
    return {str(i+1):'ABC'[(row[-1]-shift)%3] for i,row in enumerate(trial.CASES)}


def simulate(monkeypatch,fault=None):
    trace=[]
    def send(cfg,msgs,tools=None,vision=False):
        i=len(trace)
        trace.append((msgs,tools,vision))
        if i<2:
            if fault=='timeout':raise ValueError('private prompt')
            result=reply(i)
            if fault=='mismatch' and i:result['1']='C'
            if fault=='skip':del result['2']
            return {'content':json.dumps(result)},{}
        if i==2:
            fn='read_sample' if fault!='unsafe' else 'project_edit'
            return {'tool_calls':[dict(id='abc',type='function',function=dict(name=fn,arguments='{"shot":17}'))]},{}
        if i==3:
            assert msgs[-1]['tool_call_id']=='abc' and msgs[-2]['tool_calls'][0]['id']=='abc'
            return {'content':'no' if fault=='receipt' else json.loads(msgs[-1]['content'])['回执码']},{}
        assert vision and i==4
        url=msgs[0]['content'][1]['image_url']['url']
        image=cv2.imdecode(np.frombuffer(base64.b64decode(url.split(',')[1]),np.uint8),cv2.IMREAD_COLOR)
        def color(x,y):
            b,g,r=image[y,x]
            return 'blue' if b>150 else 'yellow' if g>150 and r>150 else 'green' if g>150 else 'red'
        items=[color(x,y) for y in (90,270) for x in (120,360)]
        return {'content':' '.join(items+[items[2]])},{}
    monkeypatch.setattr(runner,'request_model',send)
    return trace


def test_real_route_no_project_data_or_writes(monkeypatch,project,config):
    trace=simulate(monkeypatch)
    project['name']='工程隐私检查标记-20261227'
    core.save_project(project)
    before=core.get_project(project['id'])
    r=client.post('/api/provider/edit-check',json=dict(config,visual=True))
    assert r.status_code==200
    data=r.json()
    assert len(trace)==data['requests']==5 and data['scores']==[8,8]
    assert all(c['correct'] for c in data['cases'])
    assert data['visual']==data['tools']=='pass'
    assert project['id'] not in core.dump(trace) and project['name'] not in core.dump(trace)
    assert 'base_url' not in data and before==core.get_project(project['id'])


@pytest.mark.parametrize('failure,count',[('timeout',1),('skip',1),('unsafe',3),('receipt',4),('mismatch',4)])
def test_errors_stop_no_tools_no_unvalidated_score(monkeypatch,config,failure,count):
    trace=simulate(monkeypatch,failure)
    r=trial.run(config)
    assert len(trace)==count and 'private prompt' not in core.dump(r)
    if failure in ('timeout','skip'):assert r['error'] and not r['cases']
    if failure=='unsafe':assert r['tools']=='invalid'
    if failure=='receipt':assert r['tools']=='receipt'
    if failure=='mismatch':
        assert r['scores']==[8,7]
        assert not r['cases'][0]['consistent'] and not r['cases'][0]['correct']


@pytest.mark.parametrize('override',[dict(confirm=False),dict(confirm=1),dict(expected=[]),dict(visual=1),dict(prompt='invalid')])
def test_confirmation_and_target_required(config,monkeypatch,override):
    trace=simulate(monkeypatch)
    assert client.post('/api/provider/edit-check',json={**config,**override}).status_code==400
    assert not trace


def test_reject_repeated_ids_and_missing_or_repeated_requests(monkeypatch,config):
    with pytest.raises(ValueError):trial.strict_object('{"1":"A","1":"B"}')
    with trial._LOCK,pytest.raises(ValueError):trial.run(config)
    trace=simulate(monkeypatch)
    conf=core.provider_config()
    monkeypatch.setattr(core,'provider_config',lambda:dict(conf,vision=False))
    with pytest.raises(ValueError):trial.run(dict(config,visual=True))
    assert not trace


def test_wire_patch_only_for_local_tool_turns(monkeypatch):
    seen=[]
    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200,json={'choices':[{'message':{'content':'ok'}}]})
    real=httpx.Client
    monkeypatch.setattr(core,'api_key',lambda:'')
    monkeypatch.setattr(runner.httpx,'Client',lambda **kw:real(transport=httpx.MockTransport(handler),**kw))
    msgs=[dict(role='assistant',content='',tool_calls=[dict(id='use')]),dict(role='tool',content='data')]
    before=copy.deepcopy(msgs)
    for url in ['http://127.0.0.1:9188/v1','https://remote.invalid/v1']:
        runner.request_model(dict(base_url=url,model='foo'),msgs)
    assert seen[0]['messages'][0]['content']==' ' and seen[1]['messages']==msgs==before
