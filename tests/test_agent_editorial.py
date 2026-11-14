import copy,json,sys,subprocess,threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import numpy as np
import pytest,soundfile as sf
from PIL import Image
from fastapi.testclient import TestClient
from backend import core,agent_api,editorial,render,media
from backend.intelligence import make_scene
from backend.server import app

client=TestClient(app,headers={'X-Workbench':'1'})
class Task:
    process=None;id='test';pid='test'
    def check(self):pass
    def update(self,*args):pass

@pytest.fixture
def project(tmp_path):
    picture=tmp_path/'frame.png';Image.new('RGB',(640,360),(120,130,140)).save(picture)
    p=core.create_project('Agent 验证',width=640,height=360,voice_duration=2)
    p['assets']=[{'id':'a','kind':'image','path':str(picture),'name':'frame','duration':0,'tags':[]}]
    p['scenes']=[make_scene({'frames':60,'text':'完整的一句话'},'a',0)]
    p['captions']=[{'start':.1,'end':1.8,'text':'完整的一句话'}]
    core.save_project(p);return p

def call(name,arguments):return client.post('/api/agent/call',json={'name':name,'arguments':arguments})
def args(p,operations,**extra):return {'project_id':p['id'],'expected_revision':p['revision'],'scope':'labels','operations':operations,**extra}
def label_op(p):return {'op':'update_scene','scene_id':p['scenes'][0]['id'],'patch':{'labels':[{'primary':'MR4BT','secondary':'80 W','x':.5,'y':.1}]}}

def test_scope_conflict_dry_run_and_restore(project):
    p=project;operations=[label_op(p)]
    r=call('project_edit',args(p,operations,dry_run=True));assert r.status_code==200 and r.json()['can_apply']
    assert core.get_project(p['id'])['revision']==0
    r=call('project_edit',args(p,operations));assert r.status_code==200,r.text
    result=r.json();q=core.get_project(p['id'])
    for k in ('captions','music','narration','music_db','sfx_db','assets'):assert q[k]==p[k]
    for k in ('asset_id','source_in','frames','exposure'):assert q['scenes'][0][k]==p['scenes'][0][k]
    assert call('project_edit',args(p,operations)).status_code==400
    bad={'op':'set_project','patch':{'music_db':-10}}
    assert call('project_edit',args(q,[bad])).status_code==400
    assert core.get_project(p['id'])['revision']==1
    r=call('project_restore',{'project_id':p['id'],'expected_revision':1,'version_id':result['version_id']})
    assert r.status_code==200 and core.get_project(p['id'])['scenes']==p['scenes']

def test_atomic_failure_and_type_bounds(project):
    p=project;bad=label_op(p);bad['patch']['labels'][0]['x']=-.2
    r=call('project_edit',args(p,[bad]));assert r.status_code==400 and core.get_project(p['id'])['revision']==0
    good=label_op(p);bad={'op':'update_scene','scene_id':'missing','patch':{'title':'bad'}}
    assert call('project_edit',args(p,[good,bad])).status_code==400
    assert core.get_project(p['id'])['scenes']==p['scenes']

def test_agent_schema_and_origin(project):
    assert client.get('/api/agent/tools').json()['tools']
    assert call('unknown',{}).status_code==400
    assert call('project_read',{'project_id':project['id'],'limit':500}).status_code==400
    assert TestClient(app).post('/api/agent/call',json={'name':'project_create','arguments':{'name':'bad'}}).status_code==403
    assert client.post('/api/agent/call',headers={'Origin':'https://evil.example'},json={'name':'workbench_status','arguments':{}}).status_code==403

def test_repeat_take_is_blocked_and_no_records_stays_review(project):
    p=project
    r=call('quality_check',{'project_id':p['id']}).json();assert any(i['code']=='unverified_takes' for i in r['issues'])
    op={'op':'set_takes','items':[{'sentence_id':'one','start':0,'end':1},{'sentence_id':'one','start':1,'end':2}]}
    assert call('project_edit',args(p,[op],scope='full')).status_code==400
    assert not core.get_project(p['id']).get('voice_takes')

def test_label_raster_stable_and_audio_cue_basis(project,tmp_path):
    from backend.sound_design import timeline_signature,sound_scenes
    p=project;p['scenes'][0]['title']='原有音效点';core.save_project(p);before=timeline_signature(p)
    op=label_op(p);op['patch']['title']=''
    assert call('project_edit',args(p,[op])).status_code==200
    q=core.get_project(p['id']);assert timeline_signature(q)==before and sound_scenes(q)[0]['title']=='原有音效点'
    cache=editorial.label_layers(q,q['scenes'][0]);style=editorial.style_for(q);bg=Image.new('RGB',(640,360),'black')
    a=editorial.paint_labels(bg,cache,.7,style);b=editorial.paint_labels(bg,cache,1.2,style)
    assert a.tobytes()==b.tobytes() and a.tobytes()!=bg.tobytes()
    one=tmp_path/'one';two=tmp_path/'two';one.mkdir();two.mkdir()
    render.audio_mix(p,Task(),one);render.audio_mix(q,Task(),two)
    assert (one/'mix.wav').read_bytes()==(two/'mix.wav').read_bytes()

def test_listening_real_mix_mutes_other_stems(project,tmp_path):
    p=project;p['voice_duration']=11;p['scenes'][0]['frames']=330;p['auto_sfx']=True;p['scenes'][0]['title']='入口'
    t=np.arange(11*48000)/48000
    for role,freq in [('voice',300),('music',600),('recording',1000)]:sf.write(tmp_path/f'{role}.wav',(.12*np.sin(2*np.pi*freq*t)).astype('float32'),48000,subtype='FLOAT')
    p['narration']=str(tmp_path/'voice.wav');p['music']=str(tmp_path/'music.wav');p['audio_ranges']=[[0,11]]
    p['assets'].append({'id':'recording','kind':'audio','path':str(tmp_path/'recording.wav'),'duration':11})
    p['listening']=[{'start':1,'end':11,'source_in':0,'asset_id':'recording','product':'A'}]
    assert not [x for x in media.validate_plan(p) if x['severity']=='error']
    folder=tmp_path/'mix';folder.mkdir();out=render.audio_mix(p,Task(),folder)
    for role in ('voice','music','sfx'):
        samples,_=sf.read(folder/f'stem_{role}.wav');assert not np.any(samples[48000:])
    actual,_=sf.read(out);original,_=sf.read(tmp_path/'recording.wav')
    assert np.max(abs(actual[48000+144:-144,0]-original[144:480000-144]))<2e-7
    p['listening'][0]['end']=10
    assert any(i.get('code')=='listening' for i in media.validate_plan(p))

def test_real_render_frame_inspection_and_delivery(project,tmp_path,monkeypatch):
    p=project;p['scenes'][0].update(label_op(p)['patch']);core.save_project(p)
    monkeypatch.setattr(render,'ENCODERS','libx264')
    task=Task();task.pid=p['id'];entry=render.render_project(p['id'],task)
    assert media.probe(entry['path'])['duration']==pytest.approx(2,abs=.05)
    r=call('inspect_frame',{'project_id':p['id'],'export_id':entry['id'],'seconds':1})
    assert r.status_code==200 and r.json()['frame']['mimeType']=='image/jpeg'
    destination=tmp_path/'成片'
    body={'project_id':p['id'],'export_id':entry['id'],'destination':str(destination)}
    first=call('deliver_export',body);second=call('deliver_export',body)
    assert first.status_code==second.status_code==200
    assert first.json()['path']!=second.json()['path'] and first.json()['sha256']==second.json()['sha256']

def test_mcp_child_lifecycle_and_http_tool_roundtrip():
    from agent_mcp import Bridge
    b=Bridge(auto_start=False)
    assert b.handle({'jsonrpc':'2.0','id':1,'method':'tools/list'})['error']['code']==-32002
    seen=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def reply(self,value):
            self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(json.dumps(value).encode())
        def do_GET(self):
            self.reply({'app':'yingxu-workbench','version':'0.5.0'} if self.path.endswith('health') else {'tools':agent_api.TOOLS})
        def do_POST(self):
            seen.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))));self.reply({'revision':7})
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start()
    messages=[{'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-06-18'}},
              {'jsonrpc':'2.0','method':'notifications/initialized'}, {'jsonrpc':'2.0','id':2,'method':'tools/list'},
              {'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'project_read','arguments':{'project_id':'abc'}}}]
    try:
        result=subprocess.run([sys.executable,'-X','utf8','agent_mcp.py','--url',f'http://127.0.0.1:{server.server_port}','--no-start'],input='\n'.join(json.dumps(x) for x in messages)+'\n',capture_output=True,text=True,encoding='utf8',timeout=20)
        lines=[json.loads(x) for x in result.stdout.splitlines()]
        assert result.returncode==0 and len(lines)==3
        assert lines[0]['result']['protocolVersion']=='2025-06-18'
        assert len(lines[1]['result']['tools'])==len(agent_api.TOOLS)
        assert json.loads(lines[2]['result']['content'][0]['text'])['revision']==7
        assert seen[0]['arguments']['project_id']=='abc'
    finally:server.shutdown();server.server_close()
