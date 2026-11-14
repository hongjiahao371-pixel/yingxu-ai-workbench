import json, threading, time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import httpx,pytest
from backend import core,agent_runner as ar
from backend.model_stream import receive_sse,ModelResponseError
from test_agent_runner import project,start,wait,response,op

def event(delta=None,finish=None,usage=None):
    v={'choices':[{'index':0,'delta':delta or {},'finish_reason':finish}]}
    if usage is not None:v['usage']=usage
    return 'data: '+json.dumps(v,ensure_ascii=False)+'\n\n'

def install(monkeypatch,text):
    real=httpx.Client;seen=[]
    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200,headers={'content-type':'text/event-stream'},text=text)
    transport=httpx.MockTransport(handler)
    monkeypatch.setattr(ar.httpx,'Client',lambda **kw:real(transport=transport,**kw))
    return seen

def test_interleaved_tools_reasoning_unicode_and_usage_are_accumulated_once(project,monkeypatch):
    text=event({'reasoning_content':'内部思考'})
    text+=event({'content':'处理','tool_calls':[{'index':1,'id':'b','type':'function','function':{'name':'project_','arguments':'{"project_id":'}},{'index':0,'id':'a','function':{'name':'narration_read','arguments':'{"section":"'}}]})
    text+=event({'content':'完成','tool_calls':[{'index':0,'function':{'arguments':'概览"}'}},{'index':1,'function':{'name':'read','arguments':'"测试"}'}}]},'tool_calls')
    text+='data: '+json.dumps({'choices':[],'usage':{'total_tokens':123}})+'\n\ndata: [DONE]\n\n'
    seen=install(monkeypatch,text);progress=[]
    message,usage=ar.request_model(dict(core.provider_config(),base_url='https://open.bigmodel.cn/api/coding/paas/v4',model='glm-5.3-flash',_progress=progress.append),[],tools=[{}])
    assert len(seen)==1 and seen[0]['stream'] and seen[0]['tool_stream']
    assert message['content']=='处理完成' and message['reasoning_content']=='内部思考'
    assert [c['id'] for c in message['tool_calls']]==['a','b']
    assert message['tool_calls'][1]['function']['name']=='project_read'
    assert json.loads(message['tool_calls'][0]['function']['arguments'])=={'section':'概览'}
    assert usage=={'total_tokens':123} and progress[-1]['complete']
    assert '内部思考' not in json.dumps(progress,ensure_ascii=False)

@pytest.mark.parametrize('failure',['missing_done','length','provider_error','malformed'])
def test_partial_or_failed_stream_never_executes_mutation(project,monkeypatch,failure):
    call=response('project_edit',{'project_id':project['id'],'scope':'labels','expected_revision':0,'operations':[op(project)]})['tool_calls'][0]
    text=event({'tool_calls':[dict(call,index=0)]},None,{'total_tokens':55})
    if failure=='length':text+=event(finish='length')+'data: [DONE]\n\n'
    elif failure=='provider_error':text+='data: {"error":{"message":"stream error"}}\n\n'
    elif failure=='malformed':text+='data: {broken\n\n'
    seen=install(monkeypatch,text);run=wait(start(project)['id'])
    assert run['status']=='error' and run['requests']==1 and len(seen)==1
    assert run['usage']==[{'total_tokens':55}] and core.get_project(project['id'])['revision']==0

def test_disconnect_keeps_partial_usage_and_does_not_return_tools():
    def lines():
        yield from event({'content':'partial'},usage={'total_tokens':7}).splitlines()
        raise httpx.ReadTimeout('connection stalled')
    with pytest.raises(ModelResponseError) as exc:receive_sse(lines())
    assert exc.value.usage=={'total_tokens':7} and '未自动重试' in str(exc.value)

def test_stream_total_deadline_and_bad_indices_fail():
    ticks=iter([0,601])
    with pytest.raises(ModelResponseError,match='时限'):receive_sse(iter([': heartbeat']),clock=lambda:next(ticks))
    text=event({'tool_calls':[{'index':8,'id':'x','function':{'name':'project_edit','arguments':'{}'}}]},'tool_calls')+'data: [DONE]\n\n'
    with pytest.raises(ModelResponseError,match='数量'):receive_sse(iter(text.splitlines()))

def test_real_local_http_stream_worker_saves_one_edit_after_full_response(project,monkeypatch):
    requests=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            body=json.loads(self.rfile.read(int(self.headers['Content-Length'])));requests.append(body)
            self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers()
            if len(requests)==1:
                c=response('project_edit',{'project_id':project['id'],'scope':'labels','expected_revision':0,'operations':[op(project)]})['tool_calls'][0]
                chunks=[event({'reasoning_content':'private'}),event({'tool_calls':[dict(c,index=0)]},'tool_calls')]
            else:chunks=[event({'content':'修改完成，待真实审阅'},'stop')]
            chunks+=['data: {"choices":[],"usage":{"total_tokens":12}}\n\n','data: [DONE]\n\n']
            for chunk in chunks:self.wfile.write(chunk.encode());self.wfile.flush();time.sleep(.01)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    config=dict(core.provider_config(),base_url=f'http://127.0.0.1:{server.server_port}/v1')
    monkeypatch.setattr(core,'provider_config',lambda:config)
    try:
        run=wait(start(project)['id'])
        assert run['status']=='review' and run['requests']==2
        assert core.get_project(project['id'])['revision']==1
        assert len(requests)==2 and all(r['stream'] and 'tool_stream' not in r for r in requests)
        assert run['usage']==[{'total_tokens':12},{'total_tokens':12}]
        assert any(e['kind']=='stream_progress' and e.get('complete') for e in run['events'])
    finally:server.shutdown();server.server_close();thread.join(timeout=2)
