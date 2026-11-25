import json
import httpx
import pytest
from backend import agent_runner as ar,core
from test_agent_runner import project,start,wait,response,op

def mock_http(monkeypatch,payload):
    requests=[];client=httpx.Client
    def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200,json=payload)
    transport=httpx.MockTransport(handler)
    monkeypatch.setattr(ar.httpx,'Client',lambda **kw:client(transport=transport,**kw))
    return requests

@pytest.mark.parametrize('limit',[256,4000,8192,64000])
def test_configured_output_budget_reaches_provider(project,monkeypatch,limit):
    requests=mock_http(monkeypatch,{'choices':[{'message':{'content':'ok'},'finish_reason':'stop'}]})
    ar.request_model(dict(core.provider_config(),max_tokens=limit),[{'role':'user','content':'check'}])
    assert len(requests)==1 and requests[0]['max_tokens']==limit

def test_truncated_tool_response_keeps_usage_and_executes_nothing(project,monkeypatch):
    message=response('project_edit',{'project_id':project['id'],'scope':'labels','expected_revision':0,'operations':[op(project)]})
    usage={'prompt_tokens':120,'completion_tokens':1000,'total_tokens':1120}
    requests=mock_http(monkeypatch,{'choices':[{'message':message,'finish_reason':'length'}],'usage':usage})
    run=wait(start(project)['id'])
    assert run['status']=='error' and run['requests']==1 and len(requests)==1
    assert run['usage']==[usage] and '1000 tokens' in run['message']
    assert core.get_project(project['id'])['revision']==0 and not run['pending']

def test_empty_model_message_preserves_reported_usage(project,monkeypatch):
    requests=mock_http(monkeypatch,{'choices':[{'message':{},'finish_reason':'stop'}],'usage':{'total_tokens':35}})
    run=wait(start(project)['id'])
    assert run['status']=='error' and run['usage']==[{'total_tokens':35}] and len(requests)==1

def test_unknown_failure_records_unknown_usage_without_retry(project,monkeypatch):
    count=[]
    def fail(*args):count.append(1);raise ValueError('timeout')
    monkeypatch.setattr(ar,'request_model',fail)
    run=wait(start(project)['id'])
    assert run['usage']==[{}] and run['requests']==1 and len(count)==1


@pytest.mark.parametrize('host',['api.minimax.cn','api.minimaxi.com','api.minimax.io','example.invalid'])
def test_minimax_requests_usage_and_separate_reasoning_without_changing_other_providers(project,monkeypatch,host):
    requests=mock_http(monkeypatch,{'choices':[{'message':{'content':'OK','reasoning_content':'private'},'finish_reason':'stop'}],
        'usage':{'total_tokens':42}})
    history=[{'role':'assistant','content':'','reasoning_content':'previous private reasoning','tool_calls':[
        {'id':'a','type':'function','function':{'name':'echo','arguments':'{}'}}]},
        {'role':'tool','tool_call_id':'a','content':'OK'}]
    reply,usage=ar.request_model(dict(core.provider_config(),base_url='https://'+host+'/v1',model='MiniMax-M3.1-Flash'),history,[{}])
    request=requests[0]
    assert request['messages']==history and reply['reasoning_content']=='private' and usage=={'total_tokens':42}
    if host=='example.invalid':
        assert 'reasoning_split' not in request and 'stream_options' not in request
    else:
        assert request['reasoning_split'] and request['stream_options']=={'include_usage':True}
    assert 'tool_stream' not in request and len(requests)==1
