import copy,json
from pathlib import Path
import pytest
from backend import core,media,production as pr,production_render as renderer,agent_api,agent_runner,render
from backend.server import app
from fastapi.testclient import TestClient

class Task:
    process=None
    def check(self):pass
    def update(self,*args):pass

@pytest.fixture(scope='module')
def footage(tmp_path_factory):
    d=tmp_path_factory.mktemp('finishing_source')
    media.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=size=1920x1080:rate=30:duration=2','-an','-c:v','libx264','-preset','ultrafast',d/'source.mp4'])
    media.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=550:sample_rate=48000:duration=2','-c:a','aac','-b:a','192k',d/'locked.m4a'])
    return d

@pytest.fixture
def bundle(tmp_path,footage):
    p=core.create_project('制作验证',audio_mode='mixed',mix_path=str(footage/'locked.m4a'),voice_duration=2)
    a=dict(id='real',path=str(footage/'source.mp4'),kind='video',duration=2,width=1920,height=1080,name='source',tags=[])
    p['assets']=[a];p['scenes']=[dict(id='s0',asset_id='real',source_in=0,frames=30,labels=[],title='',locked=False),dict(id='s1',asset_id='real',source_in=1,frames=30,labels=[],title='',locked=False)]
    core.save_project(p)
    m=dict(engine=pr.ENGINE,width=1920,height=1080,fps=30,total_frames=60,captions=[],assets={'A001':dict(id='A001',path=a['path'],duration=2,width=1920,height=1080,grade=dict(profile='standard',rgb_gains=[1,1,1],midtone_delta=0,saturation=1,stabilization='none'))},audio=str(footage/'locked.m4a'),lut=str(tmp_path/'dlog2.cube'),continuity_groups=[dict(id=1000,scenes=[0,1],asset='A001',source_in=0,start_frame=0,end_frame=60)])
    m['scenes']=[dict(index=i,asset='A001',source_in=i,start=i,end=i+1,start_frame=i*30,end_frame=(i+1)*30,kind='footage',base_group=1000,base_start_frame=i*30) for i in range(2)]
    (tmp_path/'dlog2.cube').write_text('LUT_3D_SIZE 2\n0 0 0\n1 0 0\n0 1 0\n1 1 0\n0 0 1\n1 0 1\n0 1 1\n1 1 1\n')
    core.write_json(tmp_path/'production.json',m)
    return p,m,tmp_path

def attach(bundle,**kw):
    p,m,d=bundle;return pr.attach(dict(project_id=p['id'],expected_revision=p['revision'],folder=str(d),**kw))

def test_attach_dry_run_revision_and_does_not_execute_python(bundle):
    p,m,d=bundle;(d/'render.py').write_text("raise RuntimeError('must not execute')")
    assert attach(bundle,dry_run=True)['can_apply']
    assert not core.get_project(p['id']).get('production')
    assert attach(bundle)['revision']==1
    assert pr.read({'project_id':p['id']})['ready']
    with pytest.raises(ValueError,match='版本冲突'):attach(bundle)

def test_unknown_source_and_inconsistent_continuity_blocked(bundle):
    p,m,d=bundle;m['assets']['A001']['path']=str(d/'not_imported.mp4');core.write_json(d/'production.json',m)
    with pytest.raises(ValueError,match='未导入'):attach(bundle)
    m['assets']['A001']['path']=p['assets'][0]['path'];m['scenes'][1]['base_start_frame']=0;core.write_json(d/'production.json',m)
    with pytest.raises(ValueError,match='共享增稳偏移'):attach(bundle)
    assert core.get_project(p['id'])['revision']==0

def test_edit_scope_cache_invalidation_restore_and_stale_guard(bundle):
    p,m,d=bundle;attach(bundle);q=core.get_project(p['id']);old=copy.deepcopy(q['production']['plan'])
    g={**old['assets']['A001']['grade'],'midtone_delta':.04}
    args=dict(project_id=p['id'],expected_revision=1,changes=[{'kind':'grade','id':'A001','value':g}])
    with pytest.raises(ValueError,match='范围'):agent_runner.policy({'project_id':p['id'],'scope':'labels'},'production_edit',args)
    r=pr.edit(args);q=core.get_project(p['id']);row=renderer.sources(old)[1000]
    assert renderer.base_key(old,row)!=renderer.base_key(q['production']['plan'],row)
    assert q['production']['plan']['audio']==old['audio'] and q['captions']==p['captions']
    agent_api.execute('project_restore',dict(project_id=p['id'],expected_revision=2,version_id=r['version_id']),None)
    q=core.get_project(p['id']);assert pr.status(q,True)['ready'] and q['production']['plan']==old
    q['scenes'][0]['frames']+=1;core.save_project(q)
    assert not pr.status(q)['ready']
    with pytest.raises(ValueError,match='旧效果'):render.render_project(p['id'],Task())

def test_dependency_changes_and_generic_edits_are_not_ignored(bundle):
    p,m,d=bundle;attach(bundle)
    with pytest.raises(ValueError,match='production_edit'):agent_api.edit(dict(project_id=p['id'],expected_revision=1,scope='labels',operations=[dict(op='update_scene',scene_id='s0',patch={'title':'wrong path'})]))
    (d/'dlog2.cube').write_text('changed')
    assert not pr.read({'project_id':p['id']})['ready']
    with pytest.raises(ValueError,match='依赖'):render.render_project(p['id'],Task())

def test_actual_native_render_locked_audio_preview_and_cancel(bundle):
    p,m,d=bundle;attach(bundle)
    l=dict(primary='Product',secondary='12 mm',x=960,y=100,on_light=False,style='fade')
    pr.edit(dict(project_id=p['id'],expected_revision=1,changes=[dict(kind='label',id='s0',value=l)]))
    result=render.render_project(p['id'],Task())
    report=json.loads(Path(result['quality']).read_text('utf8'))
    assert result['engine']==pr.ENGINE and report['frames']==60 and report['audio_bitstream_identical']
    assert report['records'][0]['base_origin']=='built_from_source' and report['records'][1]['base_origin']=='cache'
    assert report['records'][0]['base_key']==report['records'][1]['base_key']
    preview=render.render_project(p['id'],Task(),.9,.3)
    assert json.loads(Path(preview['quality']).read_text('utf8'))['frames']==9
    class Stop(Task):
        def check(self):raise core.Cancelled('cancel test')
    before=len(core.get_project(p['id'])['exports'])
    with pytest.raises(core.Cancelled):render.render_project(p['id'],Stop())
    assert len(core.get_project(p['id'])['exports'])==before

def test_mcp_tool_discovery_and_http_validation(bundle):
    client=TestClient(app,headers={'X-Workbench':'1'});names={x['name'] for x in client.get('/api/agent/tools').json()['tools']}
    assert {'production_attach','production_read','production_edit'}<=names
    p,m,d=bundle
    r=client.post('/api/agent/call',json={'name':'production_attach','arguments':{'project_id':p['id'],'expected_revision':0,'folder':str(d),'dry_run':True}})
    assert r.status_code==200 and r.json()['can_apply']
    assert client.post('/api/agent/call',json={'name':'production_read','arguments':{'project_id':p['id'],'limit':1000}}).status_code==400

def test_mcp_summary_audio_field_is_not_media(monkeypatch):
    from agent_mcp import Bridge
    b=Bridge(auto_start=False);b.ready=True;b.initialized=True
    monkeypatch.setattr(b,'connect',lambda:None)
    monkeypatch.setattr(b,'request',lambda *args:{'audio':'AAC packet copy','ready':True})
    value=b.handle({'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'production_read','arguments':{'project_id':'x'}}})
    assert value['result']['content']==[{'type':'text','text':json.dumps({'audio':'AAC packet copy','ready':True})}]

def test_run_job_rebuild_parameter_reaches_actual_renderer(bundle,monkeypatch):
    from backend import server
    seen=[]
    monkeypatch.setattr(server,'render_project',lambda pid,t,start,seconds,rebuild_bases:seen.append((pid,start,seconds,rebuild_bases)) or {'ok':True})
    monkeypatch.setattr(server,'submit',lambda pid,kind,fn:fn(Task()))
    p,_,_=bundle;client=TestClient(app,headers={'X-Workbench':'1'})
    r=client.post('/api/agent/call',json={'name':'run_job','arguments':{'project_id':p['id'],'kind':'preview','start':.5,'seconds':1,'rebuild_bases':True}})
    assert r.status_code==200 and seen==[(p['id'],.5,1.0,True)]
    client.post('/api/agent/call',json={'name':'run_job','arguments':{'project_id':p['id'],'kind':'render','rebuild_bases':True}})
    assert seen[-1]==(p['id'],0,None,True)

def test_summary_is_compact_and_locked_source_cannot_change_grade(bundle):
    p,m,d=bundle;attach(bundle);q=core.get_project(p['id'])
    summary=agent_api.execute('project_read',{'project_id':p['id']},None)
    assert summary['production']['ready'] and 'plan' not in summary['production']
    q['scenes'][0]['locked']=True;q['production']['project_basis']=pr.basis(q);core.save_project(q)
    with pytest.raises(ValueError,match='锁定'):
        pr.edit(dict(project_id=p['id'],expected_revision=1,changes=[{'kind':'grade','id':'A001','value':m['assets']['A001']['grade']}]))

def test_mux_rounding_is_tolerated_but_missing_frames_are_not(monkeypatch):
    stream=dict(width=1920,height=1080,nb_frames='23617',avg_frame_rate='362757120/12091903',time_base='1/15360',duration='787.233268')
    monkeypatch.setattr(media,'run',lambda *a,**k:json.dumps({'streams':[stream]}).encode())
    renderer.verify_clip('mux.mp4',23617)
    with pytest.raises(ValueError):renderer.verify_clip('mux.mp4',23618)
    stream['avg_frame_rate']='299/10'
    with pytest.raises(ValueError):renderer.verify_clip('mux.mp4',23617)
    stream.update(nb_frames='118',duration='3.933008',avg_frame_rate='30/1')
    renderer.verify_clip('dji.mp4',118)
    stream['duration']='3.92'
    with pytest.raises(ValueError):renderer.verify_clip('dji.mp4',118)

def test_caption_float_boundary_renders_only_one_sentence(monkeypatch):
    import numpy as np
    from backend import production_graphics as gfx
    boundary=683.1333333333333
    captions=[dict(start=680.2,end=683.1333333333334,text='previous'),dict(start=boundary,end=684.5133333333333,text='next')]
    assert pr.caption_span(captions[0])[1]==pr.caption_span(captions[1])[0]==20494
    assert pr.caption_span(dict(start=.001,end=.034))==(1,2)
    s=dict(index=154,start=boundary,end=685,start_frame=20494,end_frame=20550,kind='footage')
    glyphs={'previous':np.zeros((2,2,4),dtype=np.uint8),'next':np.ones((2,2,4),dtype=np.uint8)}
    monkeypatch.setattr(gfx,'subtitle',lambda text:glyphs[text])
    drawn=[];monkeypatch.setattr(gfx,'blend',lambda image,glyph,*args:drawn.append(glyph))
    class Cap:
        def read(self):return True,np.zeros((1080,1920,3),dtype=np.uint8)
    gfx.frame(s,gfx.prepare(s,captions),Cap(),0,181)
    assert len(drawn)==1 and drawn[0] is glyphs['next']

def test_genuine_caption_frame_overlap_rejected(bundle):
    p,m,d=bundle
    m['captions']=[dict(start=0,end=1.0000000000000002,text='a'),dict(start=1,end=2,text='b')]
    pr.validate(m)
    m['captions'][0]['end']=1.04
    with pytest.raises(ValueError,match='重叠'):pr.validate(m)
