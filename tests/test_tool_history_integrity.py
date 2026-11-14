import copy,json
import httpx
import pytest
from backend import agent_history as ah,agent_runner as ar,core
from test_agent_runner import project,start,wait,response,op

def assert_pairs(messages):
    pending=set()
    for m in messages:
        if m['role']=='assistant':
            assert not pending
            pending={x['id'] for x in m.get('tool_calls',[])}
        elif m['role']=='tool':
            assert m['tool_call_id'] in pending
            pending.remove(m['tool_call_id'])
        else:assert not pending
    assert not pending

def test_executed_queue_does_not_erase_http_tool_history(project,monkeypatch):
    requests=[];client=httpx.Client
    def handler(req):
        payload=json.loads(req.content);assert_pairs(payload['messages']);requests.append(payload)
        if len(requests)==1:
            a=response('project_read',{'project_id':project['id']},'read')['tool_calls'][0]
            b=response('project_edit',{'project_id':project['id'],'expected_revision':0,'scope':'labels','operations':[op(project)]},'edit')['tool_calls'][0]
            message={'content':'','tool_calls':[a,b]}
        else:message={'content':'已执行，仍需验收'}
        return httpx.Response(200,json={'choices':[{'message':message,'finish_reason':'stop'}]})
    transport=httpx.MockTransport(handler)
    monkeypatch.setattr(ar.httpx,'Client',lambda **kw:client(transport=transport,**kw))
    r=wait(start(project)['id'])
    assert r['status']=='review' and len(requests)==2
    assert core.get_project(project['id'])['revision']==1
    assert len(next(m for m in requests[1]['messages'] if m.get('tool_calls'))['tool_calls'])==2
    assert_pairs(r['messages'])

def damaged(project,with_assistant=True):
    r={'id':core.uid(),'project_id':project['id'],'observed_revision':0,'pending':[],'inflight':None,
       'messages':[{'role':'system','content':'test'},{'role':'user','content':'continue'}]}
    if with_assistant:r['messages'].append({'role':'assistant','content':'实际已调用','tool_calls':[]})
    for i in range(2):
        call=response('project_read',{'project_id':project['id'],'offset':i},f'c{i}')['tool_calls'][0]
        result={'source':i,'proof':'local'}
        step=ah.record_step(r,call,result)
        r['messages'].append({'role':'tool','tool_call_id':call['id'],'content':ah.result_message(r,step,result)})
    return r

@pytest.mark.parametrize('with_assistant',[False,True])
def test_old_orphan_recovery_is_exact_local_and_does_not_queue_actions(project,with_assistant):
    r=damaged(project,with_assistant);before=copy.deepcopy(r['messages'])
    assert ah.repair_tool_history(r)
    assert_pairs(r['messages'])
    assert r['pending']==[] and core.get_project(project['id'])['revision']==0
    saved=json.loads((ah.folder(r['id'])/'repair_000000.json').read_text('utf8'))
    assert saved['original_messages']==before and saved['replayed_operations']==0
    assert saved['recovered_calls']==2
    calls=next(m['tool_calls'] for m in r['messages'] if m.get('tool_calls'))
    assert [json.loads(c['function']['arguments'])['offset'] for c in calls]==[0,1]
    assert not ah.repair_tool_history(r)

def test_missing_or_changed_journal_evidence_fails_without_partial_repair(project):
    r=damaged(project);r['messages'][-1]['content']='unrecorded'
    before=copy.deepcopy(r)
    with pytest.raises(ValueError,match='唯一对应'):ah.repair_tool_history(r)
    assert r==before

def test_ambiguous_same_id_result_is_not_guessed(project):
    r=damaged(project)
    call=response('project_edit',{'project_id':project['id'],'different':True},'c0')['tool_calls'][0]
    ah.record_step(r,call,{'source':0,'proof':'local'})
    before=copy.deepcopy(r)
    with pytest.raises(ValueError,match='唯一对应'):ah.repair_tool_history(r)
    assert r==before

def test_unfinished_calls_not_repaired_and_valid_cancellation_retained(project):
    r=damaged(project);r['pending']=[{'id':'new'}];before=copy.deepcopy(r)
    assert not ah.repair_tool_history(r) and r==before
    r={'pending':[],'inflight':None,'messages':[
       {'role':'assistant','content':'','tool_calls':response('project_read',{},'cancelled')['tool_calls']},
       {'role':'tool','tool_call_id':'cancelled','content':'停止前未完成，不重放'}]}
    assert not ah.repair_tool_history(r)

def test_restored_groups_survive_checkpoint(project,monkeypatch):
    r=damaged(project);ah.repair_tool_history(r)
    r.update(instruction='继续完整目标',scope='full',status='error',requests=2,request_limit=None,created=core.now())
    monkeypatch.setattr(ah,'CONTEXT_TRIGGER',10)
    assert ah.checkpoint(r);assert_pairs(r['messages'])
    assert not ah.repair_tool_history(r)
