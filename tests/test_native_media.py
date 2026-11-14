import copy,json
from pathlib import Path
import cv2,numpy as np,pytest
from PIL import Image
from backend import core,media,production as pr,production_build as build,production_render as renderer,production_privacy as privacy,generated_graphics as graphics,agent_api,agent_runner,storyboard,render,concat_bridge
from backend.intelligence import make_scene

class Task:
    process=None
    def check(self):pass
    def update(self,*args):pass

SPEC={'template':'comparison','heading':'两款产品对比','frames':90,'columns':[{'title':'产品 A','rows':[{'label':'功率','value':'42 W'}]},{'title':'产品 B','accent':True,'rows':[{'label':'功率','value':'80 W'}]}]}

def test_mcp_accepts_running_release(monkeypatch):
    from agent_mcp import Bridge
    from backend.runtime import VERSION
    b=Bridge(auto_start=False);monkeypatch.setattr(b,'request',lambda path:{'app':'yingxu-workbench','version':VERSION,'restart_required':False})
    b.connect()

@pytest.fixture
def project(tmp_path):
    core.init()
    image=tmp_path/'portrait.png';im=Image.new('RGBA',(400,800),(80,170,210,255));im.paste((255,0,0,0),(0,0,400,100));im.save(image)
    mix=tmp_path/'mix.m4a';media.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=6','-c:a','aac',mix])
    p=core.create_project('图形与打码验证',audio_mode='mixed',mix_path=str(mix),voice_duration=6,auto_sfx=False,editing_profile='tech-review-v1')
    p['assets']=[dict(id='still',kind='image',name='portrait',path=str(image),duration=0,width=400,height=800,tags=[])]
    core.save_project(p);return p

def add_graphic(p,spec=None):
    return graphics.create(dict(project_id=p['id'],expected_revision=p['revision'],name='可编辑示意',spec=spec or SPEC))

def test_graphic_validation_no_code_execution_and_stable_letters(project):
    p=project;before=copy.deepcopy(p)
    assert graphics.create(dict(project_id=p['id'],expected_revision=0,name='示意',spec=SPEC,dry_run=True))['can_apply']
    assert core.get_project(p['id'])==before
    for patch in ({'code':'print(1)'},{'frames':True},{'theme':'invalid'},{'heading':'x\nscript'}):
        with pytest.raises(ValueError):add_graphic(p,{**SPEC,**patch})
    assert core.get_project(p['id'])==before
    r=add_graphic(p);q=core.get_project(p['id']);a=q['assets'][-1]
    assert a['id']==r['asset_id'] and a['graphic_spec']==SPEC
    rendered=graphics.Renderer(SPEC)
    assert np.array_equal(rendered.frame(60),rendered.frame(75))
    assert not np.array_equal(rendered.frame(0),rendered.frame(60))
    assert agent_api.frame(dict(project_id=p['id'],asset_id=a['id'],seconds=2))['frame']['mimeType']=='image/jpeg'
    assert storyboard.validate_assignment(q,dict(duration=2,frames=60),dict(asset_id=a['id'],source_in=0,reason='原理解释'),{x['id']:x for x in q['assets']})
    with pytest.raises(ValueError):storyboard.validate_assignment(q,dict(duration=5,frames=150),dict(asset_id=a['id'],source_in=0,reason='过长选段'),{x['id']:x for x in q['assets']})
    media.scan_project(p['id'],Task());assert core.get_project(p['id'])['assets'][0]['id']==a['id']

def test_signal_flow_renders_and_schema_rejects_mismatched_rows():
    spec={'template':'signal_flow','frames':120,'theme':'light','columns':[{'title':'模拟分频','nodes':['功放','感容分频','单元']},{'title':'数字分频','accent':True,'nodes':['数字处理','独立功放','单元']}]}
    r=graphics.Renderer(spec);assert r.frame(50).shape==(1080,1920,3)
    assert not np.array_equal(r.frame(50),r.frame(60))
    bad=copy.deepcopy(SPEC);bad['columns'][1]['rows'].append({'label':'extra','value':'value'})
    with pytest.raises(ValueError,match='行数'):graphics.validate(bad)

def test_image_graphic_export_redactions_roundtrip_and_audio_unchanged(project):
    p=project;r=add_graphic(p);p=core.get_project(p['id'])
    p['scenes']=[make_scene(dict(frames=90,text='静态图'),'still',0),make_scene(dict(frames=90,text='对比示意'),r['asset_id'],0)]
    core.save_project(p);assert build.preflight(p)['can_prepare']
    build.prepare(p['id'],Task(),p['revision']);p=core.get_project(p['id'])
    out=render.render_project(p['id'],Task());assert out['checks']['frames']==180 and out['checks']['audio_bitstream_identical']
    cap=cv2.VideoCapture(out['path']);cap.set(cv2.CAP_PROP_POS_FRAMES,30);ok,im=cap.read();cap.release()
    assert ok and np.max(im[400,100])<5 and np.min(im[400,960])>65 # contain, no stretch
    assert np.max(im[20:90,850:1050])<5 # transparent red pixels must not leak
    q=core.get_project(p['id']);sid=q['scenes'][0]['id'];value={'reference_export_id':out['id'],'regions':[{'rect':[.4,.2,.2,.3],'mode':'solid'}]}
    mutation=dict(project_id=p['id'],expected_revision=q['revision'],changes=[dict(kind='redactions',id=sid,value=value)])
    pr.edit({**mutation,'dry_run':True});assert core.get_project(p['id'])==q
    pr.edit(mutation);q=core.get_project(p['id']);masked=render.render_project(p['id'],Task())
    assert masked['checks']['audio_bitstream_identical']
    cap=cv2.VideoCapture(masked['path'])
    for fi in (0,30,89):
        cap.set(cv2.CAP_PROP_POS_FRAMES,fi);ok,im=cap.read();assert ok
        patch=im[300:400,850:1000];assert np.max(patch[:,:,2])<30 and np.std(patch)<12
    cap.release();m=q['production']['plan'];aid=m['scenes'][0]['asset'];g={**m['assets'][aid]['grade'],'brightness':.1}
    with pytest.raises(ValueError,match='遮挡参考画面'):pr.edit(dict(project_id=p['id'],expected_revision=q['revision'],changes=[dict(kind='grade',id=aid,value=g)]))
    assert core.get_project(p['id'])['revision']==q['revision']
    build.release(dict(project_id=p['id'],expected_revision=q['revision']));q=core.get_project(p['id']);assert q['scenes'][0]['redactions']
    assert build.preflight(q)['can_prepare'];build.prepare(p['id'],Task(),q['revision']);q=core.get_project(p['id']);assert pr.status(q,True)['ready']
    sid=q['scenes'][0]['id'];aid=q['production']['plan']['scenes'][0]['asset']
    pr.edit(dict(project_id=p['id'],expected_revision=q['revision'],changes=[dict(kind='redactions',id=sid,value=[]),dict(kind='grade',id=aid,value=g)]));q=core.get_project(p['id'])
    with pytest.raises(ValueError,match='参考预览'):pr.edit(dict(project_id=p['id'],expected_revision=q['revision'],changes=[dict(kind='redactions',id=sid,value=value)]))

def test_keyframes_cover_every_frame_and_mask_bounds():
    rows=[{'keyframes':[{'frame':0,'rect':[.1,.2,.2,.2]},{'frame':29,'rect':[.6,.2,.2,.2]}]}]
    privacy.regions(rows,30)
    for i in range(30):
        frame=np.full((1080,1920,3),220,np.uint8);im=privacy.apply(frame,{'regions':rows},i);x,y,w,h=privacy.at(rows[0],i)
        assert np.max(im[int(y*1080)+2:int((y+h)*1080)-2,int(x*1920)+2:int((x+w)*1920)-2])<36
    for bad in ([{'rect':[.9,0,.2,.1]}],[{'rect':[0,0,.2,.2],'keyframes':[]}],[{'keyframes':[{'frame':1,'rect':[.1,.1,.1,.1]},{'frame':29,'rect':[.2,.2,.1,.1]}]}],[{'rect':[0,0,.1,.1],'block':2}]):
        with pytest.raises(ValueError):privacy.regions(bad,30)

def test_scoped_agent_cannot_create_graphic_or_redact(project):
    p=project
    for scope in ('labels','audio','color','inspect'):
        with pytest.raises(ValueError):agent_runner.policy(dict(project_id=p['id'],scope=scope),'graphic_create',dict(project_id=p['id'],expected_revision=0,name='test',spec=SPEC))
        with pytest.raises(ValueError):agent_runner.policy(dict(project_id=p['id'],scope=scope),'production_edit',dict(project_id=p['id'],expected_revision=0,changes=[dict(kind='redactions',id='s',value=[])]))
    agent_runner.policy(dict(project_id=p['id'],scope='full'),'graphic_create',dict(project_id=p['id'],expected_revision=0,name='test',spec=SPEC))

def test_unsupported_render_routes_and_stabilization_fail_explicitly(project):
    p=project;r=add_graphic(p);p=core.get_project(p['id']);p['scenes']=[make_scene(dict(frames=180,text=''),'still',0)];p['scenes'][0]['stabilize']=True
    assert not build.preflight(p)['can_prepare']
    p['scenes'][0].update(asset_id=r['asset_id'],frames=90,stabilize=False);p['voice_duration']=3;core.save_project(p)
    with pytest.raises(ValueError,match='准备精剪'):render.render_project(p['id'],Task())
    with pytest.raises(ValueError,match='Concat'):concat_bridge.make_project(p['id'],Task())
