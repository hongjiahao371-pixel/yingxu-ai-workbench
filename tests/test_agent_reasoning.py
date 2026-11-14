import copy
import pytest
from fastapi.testclient import TestClient
from backend import agent_runner as ar,core,server
from test_agent_runner import project,start,wait
from test_agent_model_transport import mock_http


@pytest.mark.parametrize('effort',['','low','high','max'])
@pytest.mark.parametrize('vision',[False,True])
def test_selected_effort_reaches_real_transport(project,monkeypatch,effort,vision):
    sent=mock_http(monkeypatch,{'choices':[{'message':{'content':'ok'},'finish_reason':'stop'}]})
    config=dict(core.provider_config(),agent_reasoning_effort=effort)
    ar.request_model(config,[{'role':'user','content':'check'}],vision=vision)
    assert len(sent)==1
    assert sent[0]['model']==('test-vision' if vision else 'test-model')
    if effort:assert sent[0]['reasoning_effort']==effort
    else:assert 'reasoning_effort' not in sent[0]


def test_missing_effort_keeps_provider_default(project,monkeypatch):
    sent=mock_http(monkeypatch,{'choices':[{'message':{'content':'ok'},'finish_reason':'stop'}]})
    ar.request_model(core.provider_config(),[{'role':'user','content':'check'}])
    assert 'reasoning_effort' not in sent[0]


def test_invalid_effort_is_rejected_before_network(project,monkeypatch):
    sent=mock_http(monkeypatch,{})
    with pytest.raises(ValueError):
        ar.request_model(dict(core.provider_config(),agent_reasoning_effort='unsupported'),[])
    assert sent==[]


def test_reasoning_exhaustion_preserves_usage_and_settings(project,monkeypatch):
    config=dict(core.provider_config(),agent_reasoning_effort='high')
    monkeypatch.setattr(core,'provider_config',lambda:copy.deepcopy(config))
    usage={'completion_tokens':1000,'completion_tokens_details':{'reasoning_tokens':995}}
    sent=mock_http(monkeypatch,{'choices':[{'message':{'content':''},'finish_reason':'length'}],'usage':usage})
    r=wait(start(project,request_limit=None)['id'])
    assert r['status']=='error' and r['requests']==1 and len(sent)==1
    assert r['usage']==[usage] and '995 tokens' in r['message']
    assert r['last_request_options']=={'max_tokens':1000,'reasoning_effort':'high'}
    assert core.get_project(project['id'])['revision']==0


def test_provider_setting_saves_effort_and_rejects_invalid_atomically(monkeypatch):
    config={'base_url':'https://example.invalid/v1','model':'glm-5.3-flash','max_tokens':8192,'timeout':120,'max_assets_per_run':60}
    writes=[];keys=[]
    monkeypatch.setattr(server,'provider_config',lambda:copy.deepcopy(config))
    monkeypatch.setattr(server,'set_setting',lambda name,value:writes.append((name,value)))
    monkeypatch.setattr(server,'store_key',lambda key:keys.append(key))
    client=TestClient(server.app,headers={'X-Workbench':'1'})
    assert client.put('/api/provider',json={'agent_reasoning_effort':'high'}).status_code==200
    assert writes[0][1]['agent_reasoning_effort']=='high' and keys==['']
    writes.clear();keys.clear()
    assert client.put('/api/provider',json={'agent_reasoning_effort':'unsupported','api_key':'test-placeholder'}).status_code==400
    assert writes==[] and keys==[]
