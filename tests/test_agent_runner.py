import json,threading,time,copy
from pathlib import Path
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from backend import core,agent_runner as ar
from backend.server import app,start_job
from backend.intelligence import make_scene

client=TestClient(app,headers={'X-Workbench':'1'})

@pytest.fixture
def project(tmp_path,monkeypatch):
    monkeypatch.setattr(core,'provider_config',lambda:{'base_url':'https://example.invalid/v1','model':'test-model','vision_model':'test-vision','timeout':10,'max_tokens':1000})
    monkeypatch.setattr(core,'api_key',lambda:'')
    picture=tmp_path/'picture.png';Image.new('RGB',(640,360),(120,130,140)).save(picture)
    p=core.create_project('Agent loop test',width=640,height=360,voice_duration=2)
    p['assets']=[{'id':'a','kind':'image','name':'picture','path':str(picture),'duration':0,'tags':[]}]
    p['scenes']=[make_scene({'frames':60,'text':'一句完整的口播'},'a',0)]
    p['captions']=[{'start':0,'end':2,'text':'一句完整的口播'}];core.save_project(p)
    yield p
    for rid,event in list(ar.ACTIVE.items()):event.set()
    deadline=time.time()+10
    while ar.ACTIVE and time.time()<deadline:time.sleep(.01)

def response(name,args,cid='c1'):
    return {'role':'assistant','content':'','tool_calls':[{'id':cid,'type':'function','function':{'name':name,'arguments':json.dumps(args)}}]}
def wait(rid):
    deadline=time.time()+15
    while time.time()<deadline:
        r=ar.read(rid)
        if r['status']!='running' and rid not in ar.ACTIVE:return r
        time.sleep(.01)
    raise AssertionError('worker not completed')
def start(p,**kw):return ar.start(p['id'],{'instruction':'只修改标识，检查结果','scope':'labels','request_limit':4,**kw},start_job)
def op(p):return {'op':'update_scene','scene_id':p['scenes'][0]['id'],'patch':{'labels':[{'primary':'MR4BT','secondary':'80 W','x':.5,'y':.1}]}}

def test_timeline_replacement_preserves_grade_for_same_source(project):
    from backend import agent_api
    shot = project['scenes'][0]
    grade = {'profile': 'neutral', 'rgb_gains': [1.05,1,.98], 'midtone_delta': .02}
    shot.update(finishing_grade=grade, exposure=.2, saturation=1.1)
    core.save_project(project)
    first = {key: shot[key] for key in ('id','asset_id','source_in')}
    second = {**first, 'id': 'new-shot'}
    agent_api.edit({'project_id': project['id'], 'scope': 'full', 'expected_revision': 0,
                    'operations': [{'op': 'replace_timeline', 'scenes': [dict(first,frames=30,saturation=.95),dict(second,frames=30)]}]})
    shots = core.get_project(project['id'])['scenes']
    assert shots[0]['finishing_grade'] == grade
    assert shots[0]['exposure'] == .2 and shots[0]['saturation'] == .95
    assert 'finishing_grade' not in shots[1]


def test_repeated_caption_read_returns_advice_without_forcing_mutation(project,monkeypatch):
    p=project;answers=[response('project_read',{'project_id':p['id'],'section':'caption_overview'},f'read{i}') for i in range(3)]+[{'content':'保留待复核'}]
    def reply(*a,**kw):return answers.pop(0),{}
    monkeypatch.setattr(ar,'request_model',reply)
    rid=start(p,scope='full',request_limit=6)['id'];run=wait(rid)
    from backend import agent_history
    row=json.loads((agent_history.folder(rid)/'step_000002.json').read_text('utf8'))
    assert row['result']['execution_advice']['same_page_reads']==3
    assert core.get_project(p['id'])==p and run['requests']==4


def test_real_tool_loop_edits_then_checks(project,monkeypatch):
    p=project;seen=[]
    replies=[response('project_read',{'project_id':p['id'],'section':'scenes'}),response('project_edit',{'project_id':p['id'],'expected_revision':0,'scope':'labels','operations':[op(p)]},'c2'),response('quality_check',{'project_id':p['id']},'c3'),{'content':'完成标识修改；画面和声音仍需验收。'}]
    def model(config,messages,tools,vision):seen.append(copy.deepcopy(messages));return replies.pop(0),{'total_tokens':20}
    monkeypatch.setattr(ar,'request_model',model)
    r=wait(start(p)['id']);q=core.get_project(p['id'])
    assert r['status']=='review' and r['requests']==4 and q['revision']==1
    assert q['scenes'][0]['labels'][0]['secondary']=='80 W'
    assert q['narration']==p['narration'] and q['music_db']==p['music_db']
    assert any(x['role']=='tool' and 'revision' in x['content'] for x in seen[2])
    assert not r['workflow']['latest_export'] and any('导出' in s for s in r['workflow']['next_steps'])
    assert 'messages' not in ar.public(r) and 'provider_signature' not in ar.public(r)

def test_scope_project_paths_and_nested_api_protected(project,monkeypatch):
    p=project
    calls=[response('project_edit',{'project_id':p['id'],'scope':'full','expected_revision':0,'operations':[op(p)]}),response('run_job',{'project_id':p['id'],'kind':'plan'},'c2'),response('project_read',{'project_id':'other'},'c3')]
    monkeypatch.setattr(ar,'request_model',lambda *a:(calls.pop(0),{}))
    r=wait(start(p)['id']);assert r['status']=='error' and r['requests']==3 and core.get_project(p['id'])['revision']==0
    r['scope']='full'
    for patch in ({'roots':['C:/private']},{'narration':'C:/private.wav'}):
        with pytest.raises(ValueError):ar.policy(r,'project_edit',{'project_id':p['id'],'scope':'full','expected_revision':0,'operations':[{'op':'set_project','patch':patch}]})

def test_budget_resume_does_not_repeat_tools(project,monkeypatch):
    p=project
    monkeypatch.setattr(ar,'request_model',lambda *a:(response('project_edit',{'project_id':p['id'],'expected_revision':0,'scope':'labels','operations':[op(p)]}),{'total_tokens':15}))
    r=wait(start(p,request_limit=1)['id']);assert r['status']=='budget' and core.get_project(p['id'])['revision']==1
    monkeypatch.setattr(ar,'request_model',lambda *a:({'content':'修改已保留，请检查预览。'},{}))
    r=wait(ar.resume(r['id'],{'additional_requests':1},start_job)['id'])
    assert r['requests']==2 and r['status']=='review' and core.get_project(p['id'])['revision']==1


def test_resume_cannot_present_a_previous_summary_as_current(project,monkeypatch):
    old='上一轮阶段结果，仅属于原检查点。'
    monkeypatch.setattr(ar,'request_model',lambda *a:({'content':old},{}))
    r=wait(start(project)['id'])
    assert r['summary']==old and r['workflow']
    entered=threading.Event();release=threading.Event()
    def failure(*a):
        entered.set();release.wait(5)
        raise ValueError('本轮请求失败')
    monkeypatch.setattr(ar,'request_model',failure)
    try:
        running=ar.resume(r['id'],{'additional_requests':1},start_job)
        assert entered.wait(3)
        for key in ('summary','check','workflow','final_revision'):
            assert key not in running and key not in ar.public(ar.read(r['id']))
    finally:release.set()
    failed=wait(r['id'])
    assert failed['status']=='error' and 'summary' not in failed
    assert failed['workflow']['revision']==project['revision']
    assert any(m.get('content')==old for m in failed['messages'])

def test_stop_during_request_blocks_pending_edit_and_manual_edits(project,monkeypatch):
    p=project;entered=threading.Event();release=threading.Event()
    def model(*a):
        entered.set();release.wait(5)
        return response('project_edit',{'project_id':p['id'],'expected_revision':0,'scope':'labels','operations':[op(p)]}),{}
    monkeypatch.setattr(ar,'request_model',model)
    r=start(p);assert entered.wait(3)
    assert client.patch(f'/api/projects/{p["id"]}',json={'name':'bad'}).status_code==400
    with pytest.raises(ValueError):start(p)
    ar.stop_run(r['id']);release.set();r=wait(r['id'])
    assert r['status']=='stopped' and core.get_project(p['id'])['revision']==0
    assert len(r['pending'])==1
    def resumed(config,messages,*a):
        ids={c['id'] for m in messages for c in m.get('tool_calls',[])}
        assert ids=={m['tool_call_id'] for m in messages if m['role']=='tool'}
        return {'content':'已重新核对，不执行停止前的指令。'},{}
    monkeypatch.setattr(ar,'request_model',resumed)
    wait(ar.resume(r['id'],{'additional_requests':1,'instruction':'先别改，只核对'},start_job)['id'])
    assert core.get_project(p['id'])['revision']==0

def test_failed_request_counted_once_and_key_redacted(project,monkeypatch):
    monkeypatch.setattr(core,'api_key',lambda:'SECRET_TEST_KEY')
    def fail(*a):raise ValueError('SECRET_TEST_KEY timeout')
    monkeypatch.setattr(ar,'request_model',fail)
    r=wait(start(project)['id']);assert r['requests']==1 and r['status']=='error'
    assert 'SECRET_TEST_KEY' not in r['message'] and '[已隐藏]' in r['message']

def test_local_job_awaits_actual_render(project,monkeypatch):
    p=project;replies=[response('run_job',{'project_id':p['id'],'kind':'preview','start':0,'seconds':2}),{'content':'预览已生成，待审阅。'}]
    monkeypatch.setattr(ar,'request_model',lambda *a:(replies.pop(0),{}))
    r=wait(start(p)['id']);assert r['status']=='review'
    q=core.get_project(p['id']);assert q['exports'] and Path(q['exports'][-1]['path']).is_file()
    assert r['child_job'] is None and p['id'] not in core.AGENT_PROJECTS

def test_frame_extracted_without_false_visual_claim(project,monkeypatch):
    p=project;seen=[];replies=[response('inspect_frame',{'project_id':p['id'],'asset_id':'a','seconds':1.5}),{'content':'只抽取了画面，未进行视觉解读。'}]
    def model(c,m,*a):seen.append(copy.deepcopy(m));return replies.pop(0),{}
    monkeypatch.setattr(ar,'request_model',model)
    r=wait(start(p)['id']);assert r['requests']==2
    result=json.loads(next(x['content'] for x in seen[-1] if x['role']=='tool'))
    assert '未发送' in result['visual_review']
    assert result['seconds']==0 and result['requested_seconds']==1.5
    assert client.get(result['image_url']).status_code==200

def test_visual_request_shares_budget_and_records_observation(project,monkeypatch):
    p=project;calls=[]
    def model(config,messages,tools,vision):
        calls.append(vision)
        if vision:return {'content':core.dump({'views':[{'asset_id':'a','objects':[], 'composition':'灰色背景，没有可读文字','uncertainties':[]}],'comparison':''})},{'total_tokens':12}
        return response('inspect_frame',{'project_id':p['id'],'asset_id':'a','seconds':0}),{}
    monkeypatch.setattr(ar,'request_model',model)
    r=wait(start(p,allow_vision=True,request_limit=2)['id'])
    assert r['status']=='budget' and r['requests']==2 and calls==[False,True]
    assert '灰色背景' in r['messages'][-1]['content']

def test_api_validation_and_restart_journal(project,monkeypatch):
    p=project
    assert client.post(f'/api/projects/{p["id"]}/agent-runs',json={'instruction':'检查','request_limit':99}).status_code==400
    monkeypatch.setattr(ar,'request_model',lambda *a:({'content':'已检查，待用户审阅。'},{}))
    r=wait(start(p)['id']);r.update(status='running',inflight='x');ar.save(r);ar.recover()
    assert ar.read(r['id'])['status']=='interrupted'
    assert TestClient(app).post(f'/api/projects/{p["id"]}/agent-runs',json={'instruction':'检查'}).status_code==403
    assert client.get(f'/api/projects/{p["id"]}/agent-runs').json()[0]['id']==r['id']
