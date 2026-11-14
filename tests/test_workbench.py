import os,tempfile,copy,json,threading,time
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from backend import core,media,intelligence as ai
from backend.server import app

client=TestClient(app,headers={'X-Workbench':'1'})
class Dummy:
    id='test';pid='test';process=None
    def check(self):pass
    def update(self,*a):pass

@pytest.fixture
def project(tmp_path):
    f=tmp_path/'真实片段.mp4';f.write_bytes(b'fixture')
    p=core.create_project('测试',voice_duration=10,audio_ranges=[[0,10]])
    p['assets']=[{'id':'a','path':str(f),'name':f.name,'kind':'video','duration':20,'description':'设备接口','tags':[],'motion_start':0,'excluded':False}]
    p['scenes']=[ai.make_scene({'frames':150,'text':'前半句'},'a',2),ai.make_scene({'frames':150,'text':'后半句'},'a',10)]
    p['captions']=[{'start':0,'end':5,'text':'前半句'},{'start':5,'end':10,'text':'后半句'}]
    core.save_project(p);return p

def test_local_requests_only():
    assert client.post('/api/projects',json={'name':'x'},headers={'Origin':'https://external.example'}).status_code==403
    assert TestClient(app).post('/api/projects',json={'name':'x'}).status_code==403
    assert client.get('/api/health',headers={'Host':'external.example'}).status_code==403

def test_key_is_encrypted_and_not_returned():
    token='test-key-not-a-real-secret'
    r=client.put('/api/provider',json={'api_key':token,'model':'test-model'})
    assert r.status_code==200 and r.json()['has_key']
    assert token not in r.text and token.encode() not in core.key_path().read_bytes()
    assert core.api_key()==token
    client.put('/api/provider',json={'api_key':'','model':'test-model'})
    assert core.api_key()==token
    core.store_key('__DELETE__')

def test_scene_change_restore_previous_version(project):
    p=project;sid=p['scenes'][0]['id']
    r=client.patch(f'/api/projects/{p["id"]}/scenes/{sid}',json={'title':'真实接口'})
    assert r.status_code==200,r.text
    q=r.json();assert q['revision']==1 and q['scenes'][0]['title']=='真实接口'
    v=q['versions'][-1]['id']
    r=client.post(f'/api/projects/{p["id"]}/restore/{v}')
    assert r.status_code==200 and r.json()['scenes'][0]['title']=='' and r.json()['revision']==2

def test_reject_out_of_bounds_and_locked(project):
    p=project;url=f'/api/projects/{p["id"]}/scenes/{p["scenes"][0]["id"]}'
    assert client.patch(url,json={'source_in':19}).status_code==400
    assert core.get_project(p['id'])['revision']==0
    assert client.patch(url,json={'saturation':9}).status_code==400
    assert client.patch(url,json={'locked':True}).status_code==200
    assert client.patch(url,json={'title':'changed'}).status_code==400
    assert client.patch(url,json={'locked':False}).status_code==200

def test_cut_conforms_audio_frames_and_subtitles(project):
    q=copy.deepcopy(project);ai.remove_range(q,4,6)
    assert sum(s['frames'] for s in q['scenes'])==240
    assert q['audio_ranges']==[[0,4],[6,10]]
    assert q['voice_duration']==8
    assert [s['source_in'] for s in q['scenes']]==[2,11]
    assert q['captions']==[{'start':0,'end':4,'text':'前半句'},{'start':4,'end':8,'text':'后半句'}]
    ai.remove_range(q,3,5)
    assert q['audio_ranges']==[[0,3],[7,10]]
    assert sum(s['frames'] for s in q['scenes'])==180
    assert not media.validate_plan(q)

def test_cut_locked_atomic(project):
    project['scenes'][1]['locked']=True;old=copy.deepcopy(project)
    with pytest.raises(ValueError):ai.remove_range(project,4,6)
    assert project==old

def test_invalid_ai_plan_never_committed(project,monkeypatch):
    monkeypatch.setattr(ai,'ask',lambda *a,**k:{'scenes':[{'index':0,'asset_id':'invented','source_in':0}]})
    with pytest.raises(ValueError):ai.create_plan(project['id'],Dummy())
    assert core.get_project(project['id'])['scenes']==project['scenes']

def test_ai_revision_records_original_and_rejects_unknown_asset(project,monkeypatch):
    sid=project['scenes'][0]['id']
    monkeypatch.setattr(ai,'ask',lambda *a,**k:{'summary':'修改标题','operations':[{'op':'update_scene','scene_id':sid,'patch':{'title':'新标题'}}]})
    ai.revise(project['id'],Dummy(),'修改第一条标题')
    p=core.get_project(project['id']);v=p['versions'][-1]['id']
    assert json.loads((core.project_dir(p['id'])/'versions'/f'{v}.json').read_text(encoding='utf8'))['scenes'][0]['title']==''
    monkeypatch.setattr(ai,'ask',lambda *a,**k:{'operations':[{'op':'update_scene','scene_id':sid,'patch':{'asset_id':'missing'}}]})
    with pytest.raises(ValueError):ai.revise(project['id'],Dummy(),'test')
    assert core.get_project(project['id'])['revision']==1

def test_provider_real_http_roundtrip_to_controlled_mock():
    from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
    seen=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def do_POST(self):
            body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            seen.append((self.path,body))
            payload=json.dumps({'choices':[{'message':{'content':'OK'}}],'usage':{'total_tokens':2}}).encode()
            self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(payload)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    original=core.provider_config()
    try:
        config={**original,'base_url':f'http://127.0.0.1:{server.server_port}/v1','model':'controlled-mock'};config.pop('has_key',None);core.set_setting('provider',config)
        assert ai.test_provider()['reply']=='OK'
        assert seen[0][0]=='/v1/chat/completions'
        assert seen[0][1]['model']=='controlled-mock'
    finally:server.shutdown();server.server_close();original.pop('has_key',None);core.set_setting('provider',original)

def test_job_cancellation_keeps_project():
    p=core.create_project('取消测试')
    def work(t):
        for _ in range(400):t.check();time.sleep(.01)
    jid=core.submit(p['id'],'测试任务',work)['job_id'];core.cancel_job(jid)
    deadline=time.monotonic()+3
    while time.monotonic()<deadline:
        if core.job_list(p['id'])[0]['status']=='cancelled':break
        time.sleep(.02)
    assert core.job_list(p['id'])[0]['status']=='cancelled'
    assert core.get_project(p['id'])['name']=='取消测试'

def test_srt_chinese_roundtrip():
    cues=[{'start':.033,'end':3.125,'text':'中文第一行\n第二行'}]
    assert media.parse_srt(media.srt_text(cues))==cues

def test_concat_uses_returned_lanes_and_only_creates_missing():
    from backend.concat_bridge import pick_lanes
    class Mock:
        def __init__(self):self.calls=[]
        def call(self,name,args):
            self.calls.append((name,args));return {'createdId':'new-lane'}
    c=Mock()
    assert pick_lanes(c,'project',{'timeline':{'tracks':[{'id':'upper-real-id','index':9},{'id':'bottom-real-id','index':2}]}})==('upper-real-id','bottom-real-id')
    assert c.calls==[]
    assert pick_lanes(c,'project',{'timeline':{'tracks':[{'id':'existing','index':0}]}})==('new-lane','existing')
    assert c.calls==[('track_add',{'path':'project'})]

def test_stream_reads_content_not_reasoning_and_captures_usage(monkeypatch):
    raw='\n\n'.join(['data: '+json.dumps(c) for c in [
        {'choices':[{'delta':{'reasoning_content':'private reasoning must not be exposed'}}]},
        {'choices':[{'delta':{'content':'{"ok":'}}]},
        {'choices':[{'delta':{'content':'true}'}}]},
        {'choices':[],'usage':{'total_tokens':18}}
    ]])+ '\n\ndata: [DONE]\n\n'
    real_client=ai.httpx.Client
    transport=ai.httpx.MockTransport(lambda r:ai.httpx.Response(200,headers={'content-type':'text/event-stream'},text=raw))
    monkeypatch.setattr(ai.httpx,'Client',lambda **kw:real_client(transport=transport,**kw))
    content,usage=ai._ask_once('http://mock/v1/chat/completions',{}, {},2,None)
    assert content=='{"ok":true}' and usage['total_tokens']==18

def test_timeout_is_not_retried_and_key_is_redacted(monkeypatch):
    calls=[]
    def fail(*a,**kw):
        calls.append(1);raise ai.httpx.ReadTimeout('simulated-secret')
    monkeypatch.setattr(ai,'_ask_once',fail)
    monkeypatch.setattr(ai,'api_key',lambda:'simulated-secret')
    with pytest.raises(ValueError) as e:ai.ask([{'role':'user','content':'test'}])
    assert len(calls)==1 and 'simulated-secret' not in str(e.value) and '未自动重试' in str(e.value)

def test_media_is_seekable_via_http_range(project):
    r=client.get(f'/api/projects/{project["id"]}/assets/a/media',headers={'Range':'bytes=0-3'})
    assert r.status_code==206 and r.content==b'fixt'
    assert r.headers['content-range'].startswith('bytes 0-3/')
