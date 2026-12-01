import copy,io,json
from pathlib import Path
import numpy as np
import pytest
import soundfile as sf
from PIL import Image
from backend import core,media,production as pr,production_build,production_render,render
from backend import graphic_templates as gt,generated_graphics as gg,media_library as lib,sound_tools,sound_design,export_scan,render_resume,agent_api,agent_runner
from backend.intelligence import make_scene

class Task:
    process=None
    def check(self):pass
    def update(self,*a):pass

@pytest.fixture
def project(tmp_path):
    core.init();p=core.create_project('Creative verification',audio_mode='mixed',auto_sfx=False,voice_duration=4,editing_profile='tech-review-v1')
    for i in range(2):
        image=tmp_path/f'product-{i}.png';Image.new('RGBA',(320,500),(80+i*80,130,200,255)).save(image)
        p['assets'].append(dict(id=f'p{i}',name=f'Product {i}',kind='image',path=str(image),duration=0,width=320,height=500,tags=[]))
    voice=tmp_path/'voice.m4a';media.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=440:duration=4','-c:a','aac',voice]);p['mix_path']=str(voice)
    p['scenes']=[make_scene(dict(frames=60,text='One'),'p0',0),make_scene(dict(frames=60,text='Two'),'p1',0)]
    core.save_project(p);return p

def specs():
    catalog={x['id']:x['spec'] for x in gt.catalog()['templates']}
    rows=[copy.deepcopy(catalog[k]) for k in ('product_compare','signal_split','report_focus')]
    for c in rows[0]['columns']:c['image']={'asset_id':'p0','seconds':0}
    rows[2]['image']={'asset_id':'p1','seconds':0}
    return rows

@pytest.mark.parametrize('index',[0,1,2])
def test_components_real_pictures_deterministic_seek_and_no_project_mutation(project,tmp_path,index):
    spec=specs()[index];frozen=gt.freeze(spec,project,tmp_path/'frozen');r=gg.Renderer(frozen)
    frames={i:r.frame(i) for i in (0,7,20,60,110,149)}
    for i in (149,7,110,0,60,20):assert np.array_equal(r.frame(i),frames[i])
    if index!=1:assert np.array_equal(r.frame(110),r.frame(140))
    assert not np.array_equal(frames[0],frames[60])
    assert gt.preview(dict(project_id=project['id'],spec=spec))['frame']['mimeType']=='image/png'
    assert gg.create(dict(project_id=project['id'],expected_revision=0,name='Test',spec=spec,dry_run=True))['can_apply']
    assert core.get_project(project['id'])==project
    if gt.dependencies(frozen):
        Image.new('RGB',(100,100)).save(gt.dependencies(frozen)[0])
        with pytest.raises(ValueError,match='变化'):gg.Renderer(frozen)

def test_component_rejects_paths_and_out_of_bounds_highlights(project,tmp_path):
    spec=specs()[0];spec['columns'][0]['image']={'path':project['assets'][0]['path'],'sha256':pr.sha(project['assets'][0]['path'])}
    with pytest.raises(ValueError,match='任意路径'):gt.freeze(spec,project,tmp_path)
    spec=specs()[2];spec['highlights']=[[.99,0,.2,.1]]
    with pytest.raises(ValueError,match='越界'):gt.validate(spec)
    spec=specs()[0];spec['columns'][1]['rows'].append({'label':'Extra','value':'3'})
    with pytest.raises(ValueError,match='行数'):gt.validate(spec)

def test_real_component_export_resume_invalidates_changes_and_keeps_audio(project,monkeypatch):
    result=gg.create(dict(project_id=project['id'],expected_revision=0,name='Products',spec=specs()[0]));p=core.get_project(project['id'])
    p['scenes'][1]['asset_id']=result['asset_id'];core.save_project(p)
    production_build.prepare(p['id'],Task(),p['revision']);q=core.get_project(p['id'])
    m=q['production']['plan'];deps=[d for d in m['dependencies'] if 'image-0.png' in d['path']]
    assert deps and deps[0]['sha256']
    original=render_resume.chunk;calls=[]
    def interrupt(folder,key,n,produce,verify,task):
        calls.append(key)
        if len(calls)==2:raise core.Cancelled('simulated interruption')
        return original(folder,key,n,produce,verify,task)
    with monkeypatch.context() as mp:
        mp.setattr(render_resume,'chunk',interrupt)
        with pytest.raises(core.Cancelled):render.render_project(p['id'],Task())
    assert not core.get_project(p['id'])['exports']
    exported=render.render_project(p['id'],Task())
    assert exported['checks']['composition_reused']==1 and exported['checks']['audio_bitstream_identical']
    again=render.render_project(p['id'],Task());assert again['checks']['composition_reused']==2
    assert pr.sha(again['path'])==pr.sha(exported['path'])
    # Native finishing edits must not reuse old pixels, even when the base is unchanged.
    q=core.get_project(p['id']);pr.edit(dict(project_id=p['id'],expected_revision=q['revision'],changes=[dict(kind='labels',id=q['scenes'][0]['id'],value=[dict(primary='Changed',secondary='Label',x=.5,y=.2)])]))
    changed=render.render_project(p['id'],Task());assert changed['checks']['composition_reused']==1 and changed['checks']['audio_bitstream_identical']
    # Corruption is rejected even with a plausible filename and old receipt.
    chunk=next((core.project_dir(p['id'])/'composition_cache').glob('*/clip.mp4'));chunk.write_bytes(b'broken')
    Image.new('RGB',(20,20)).save(deps[0]['path'])
    with pytest.raises(ValueError,match='依赖|变化'):render.render_project(p['id'],Task())

def test_resume_rejects_incomplete_or_corrupt_receipts(tmp_path):
    calls=[]
    def produce(p):calls.append(p);p.write_bytes(b'complete')
    def verify(p,n):
        if p.read_bytes()!=b'complete':raise ValueError('bad clip')
    result,cached=render_resume.chunk(tmp_path,'abc',60,produce,verify,Task());assert not cached
    assert render_resume.chunk(tmp_path,'abc',60,produce,verify,Task())[1]
    result.write_bytes(b'incomplete')
    assert not render_resume.chunk(tmp_path,'abc',60,produce,verify,Task())[1] and len(calls)==2

def test_catalog_search_audition_import_cache_and_no_network_in_search(project,monkeypatch,tmp_path):
    # Deterministic offline search over the shipped source catalog.
    def no_network(*a,**kw):raise AssertionError('unexpected network')
    with monkeypatch.context() as mp:
        mp.setattr(lib.urllib.request,'urlopen',no_network)
        result=lib.search(dict(kind='music',query='ambient',max_seconds=70,limit=5))
        assert len(result['items'])==5 and all(r['kind']=='music' for r in result['items'])
    row=result['items'][0];asset=tmp_path/'download.wav'
    samples=np.sin(2*np.pi*220*np.arange(48000)/48000)*.1;sf.write(asset,samples,48000)
    receipt={'id':row['id'],'sha256':pr.sha(asset),'license':'CC0-1.0','duration':1}
    monkeypatch.setattr(lib,'fetch',lambda ident:(asset,row,receipt))
    assert lib.use(dict(project_id=project['id'],expected_revision=0,library_id=row['id'],dry_run=True))['downloads'] is False
    audio=lib.audition(dict(project_id=project['id'],library_id=row['id'],seconds=.2))
    assert audio['seconds']==.2 and audio['peak_dbfs']<0 and core.get_project(project['id'])==project
    r=lib.use(dict(project_id=project['id'],expected_revision=0,library_id=row['id']));q=core.get_project(project['id'])
    assert r['revision']==1 and q['assets'][-1]['license']['license']=='CC0-1.0'
    assert lib.use(dict(project_id=q['id'],expected_revision=1,library_id=row['id']))['already_added']
    media.scan_project(q['id'],Task());assert any(a['id']==r['asset_id'] for a in core.get_project(q['id'])['assets'])
    with pytest.raises(ValueError):lib.item('../../secret.wav')

def test_asset_sfx_mix_tail_listening_and_bindings(project,tmp_path):
    p=project;p['audio_mode']='narration';fx=tmp_path/'sfx.wav';sf.write(fx,np.ones((48000,2),np.float32)*.1,48000,subtype='FLOAT')
    p['assets'].append(dict(id='fx',kind='audio',name='fx',path=str(fx),duration=1));core.save_project(p)
    cue=dict(scene_id=p['scenes'][0]['id'],offset=.5,type='asset',asset_id='fx',source_in=0,seconds=.5,gain_db=-6)
    args=dict(project_id=p['id'],expected_revision=0,cues=[cue],music={'mode':'none'})
    p['listening']=[dict(start=.9,end=1.5)] ;core.save_project(p)
    with pytest.raises(ValueError,match='尾音'):sound_tools.save_plan(args)
    p['listening']=[];core.save_project(p);sound_tools.save_plan(args);q=core.get_project(p['id'])
    assert sound_design.current_design(q)
    mix=sound_design.add_cues(np.zeros((4*48000,2),np.float32),q)
    assert np.max(abs(mix[:23000]))==0 and np.max(abs(mix[25000:47000]))>.04 and np.max(abs(mix[49000:]))==0
    fx.write_bytes(b'changed');assert sound_design.current_design(q) is None

def test_detector_stream_flash_cut_long_still_and_dark():
    f=lambda v:np.full((54,96),v,np.uint8)
    frames=[f(90) for _ in range(30)]+[f(250)]+[f(90) for _ in range(30)]+[f(0) for _ in range(20)]+[f(120) for _ in range(190)]
    r=export_scan.detect(iter(frames),30,expected_cuts=[61,81])
    assert r['frames_scanned']==len(frames)
    assert any(c['kind']=='flash' and c['start']==1 for c in r['candidates'])
    assert any(c['kind']=='dark' for c in r['candidates']) and any(c['kind']=='still' for c in r['candidates'])
    assert not any(c['kind']=='jump' and abs(c['start']-61/30)<.01 for c in r['candidates'])

def test_real_export_scan_file_binding_and_partial_read(project):
    production_build.prepare(project['id'],Task(),0);e=render.render_project(project['id'],Task())
    r=export_scan.scan(project['id'],e['id'],Task());assert r['frames_scanned']==120
    args=dict(project_id=project['id'],export_id=e['id'],limit=1)
    assert export_scan.read(args)['file_current']
    Path(e['path']).write_bytes(b'changed');assert not export_scan.read(args)['file_current']

def test_agent_scopes_and_new_contract(project):
    p=project
    for scope in ('labels','color','inspect'):
        with pytest.raises(ValueError):agent_runner.policy(dict(project_id=p['id'],scope=scope),'sound_library_use',dict(project_id=p['id'],expected_revision=0,library_id='x'))
    for scope in ('full','audio'):agent_runner.policy(dict(project_id=p['id'],scope=scope),'sound_library_use',dict(project_id=p['id'],expected_revision=0,library_id='x'))
    agent_api.validate_arguments('sound_plan',dict(project_id=p['id'],expected_revision=0,cues=[dict(scene_id='s',offset=0,type='asset',asset_id='a',source_in=0,seconds=.2,gain_db=-12)]))
    agent_api.validate_arguments('run_job',dict(project_id=p['id'],kind='export_scan',export_id='e'))
