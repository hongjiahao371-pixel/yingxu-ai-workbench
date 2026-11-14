import copy,json,shutil,threading
from pathlib import Path
import numpy as np,pytest,soundfile as sf
from PIL import Image
from fastapi.testclient import TestClient
from backend import core,agent_api,agent_runner,delivery,production_build,production as pr,render
from backend import timeline_view as tv,style_packs as packs,project_transfer as transfer,edit_evaluations as ev
from backend.intelligence import make_scene
from backend.server import app,start_job

class Task:
    id='studio-test';process=None
    def check(self):pass
    def update(self,*args):pass

@pytest.fixture
def project(tmp_path):
    image=tmp_path/'product.png';Image.new('RGB',(640,360),(90,110,120)).save(image)
    audio=tmp_path/'voice.wav';sf.write(audio,np.sin(np.arange(48000*4)*.07)*.05,48000)
    p=core.create_project('Studio',audio_mode='mixed',mix_path=str(audio),voice_duration=4,auto_sfx=False,editing_profile='tech-review-v1')
    p['assets']=[{'id':'product','kind':'image','path':str(image),'name':'产品','duration':60,'width':640,'height':360,'tags':[]},
        {'id':'audio','kind':'audio','path':str(audio),'name':'录音','duration':4,'has_audio':True,'tags':[]}]
    p['scenes']=[make_scene({'frames':60,'text':'A'},'product',0),make_scene({'frames':60,'text':'B'},'product',0)]
    p['scenes'][0]['labels']=[{'primary':'产品 A','secondary':'4 英寸','x':.3,'y':.1}]
    p['scenes'][1]['labels']=[{'primary':'产品 B','secondary':'4.5 英寸','x':.7,'y':.1}]
    p['captions']=[{'start':0,'end':2,'text':'第一句'},{'start':2,'end':4,'text':'第二句'}]
    core.save_project(p);return p

def export(p):
    production_build.prepare(p['id'],Task(),p['revision']);render.render_project(p['id'],Task());return core.get_project(p['id'])

def test_render_annotation_stable_repair_diff_and_restore(project):
    p=export(project);entry=p['exports'][-1];sid=p['scenes'][1]['id']
    result=delivery.review_update({'project_id':p['id'],'expected_revision':p['revision'],'expected_review_revision':0,'action':'report','export_id':entry['id'],'category':'visual','start':2.3,'end':2.5,'rect':[.1,.2,.3,.4],'note':'第二行需要更清楚'})
    ctx=tv.repair_context({'project_id':p['id'],'issue_id':result['issue_id']})
    assert [s['id'] for s in ctx['current_scenes']]==[sid] and ctx['anchor']['rect']==[.1,.2,.3,.4]
    before=p['revision'];production_build.release({'project_id':p['id'],'expected_revision':before})
    q=core.get_project(p['id']);r=copy.deepcopy(q);r['scenes'][0]['frames']=30;core.commit_change(q,r,'缩短前一镜头')
    ctx=tv.repair_context({'project_id':p['id'],'issue_id':result['issue_id']});assert ctx['current_scenes'][0]['start']==1
    d=tv.diff({'project_id':p['id'],'from_revision':before});assert any('frames' in x.get('fields',[]) for x in d['items'])
    agent_api.execute('project_restore',{'project_id':p['id'],'expected_revision':r['revision'],'version_id':d['restore_version_id']},start_job)
    assert core.get_project(p['id'])['scenes'][0]['frames']==60

def test_annotations_reject_invalid_region_and_scope_escape(project):
    p=project;sid=p['scenes'][0]['id']
    with pytest.raises(ValueError,match='区域'):tv.anchors(p,{'revision':0},0,1,[.9,.1,.2,.2])
    with pytest.raises(ValueError,match='快照'):tv.at_revision(p,999)
    r={'id':'x','project_id':p['id'],'scope':'labels','repair_scene_ids':[sid]}
    with pytest.raises(ValueError,match='绑定范围'):agent_runner.policy(r,'visual_edit',{'project_id':p['id'],'expected_revision':0,'scene_id':p['scenes'][1]['id'],'labels':[]})

def test_style_dry_run_apply_protection_lut_and_no_content_changes(project):
    p=project;sids=[s['id'] for s in p['scenes']];p['scenes'][1]['locked']=True;core.save_project(p)
    args={'project_id':p['id'],'expected_revision':0,'pack_id':'review-clean','scene_ids':sids,'parts':['labels','color'],'dry_run':True}
    check=packs.apply(args);assert check['skipped'] and core.get_project(p['id'])==p
    result=packs.apply(dict(args,dry_run=False));q=core.get_project(p['id'])
    assert q['scenes'][0]['labels'][0]['primary']=='产品 A' and q['scenes'][0]['labels'][0]['x']==.3
    assert q['scenes'][1]==p['scenes'][1] and q['mix_path']==p['mix_path'] and result['version_id']
    saved=packs.capture({'project_id':p['id'],'expected_revision':1,'scene_id':sids[0],'name':'已确认风格'})
    assert 'primary' not in saved['label'] and 'x' not in saved['label']
    with pytest.raises(ValueError,match='版本'):packs.apply(args)

def test_style_sound_palette_never_touches_listening_recording(project):
    p=project;p.update(audio_mode='narration',narration=p['mix_path'],mix_path='',audio_ranges=[[0,4]])
    p['listening']=[{'start':2,'end':4,'asset_id':'audio','source_in':0,'gain_db':0,'product':'A','group':'test'}];core.save_project(p)
    result=packs.apply({'project_id':p['id'],'expected_revision':0,'pack_id':'review-clean','scene_ids':[s['id'] for s in p['scenes']],'parts':['sound'],'dry_run':False})
    q=core.get_project(p['id']);assert q['listening']==p['listening']
    assert all(c['scene_id']==p['scenes'][0]['id'] for c in q['sound_design']['cues']) and result['changed']

def test_package_moved_files_hash_relink_and_real_roundtrip_render(project,tmp_path):
    p=export(project);before=copy.deepcopy(p)
    result=transfer.package(p['id'],Task(),p['revision']);src=Path(result['folder']);moved=tmp_path/'moved';shutil.copytree(src,moved)
    # Hide original footage/audio; full package must be self-contained.
    for a in p['assets']:Path(a['path']).rename(Path(a['path']).with_suffix('.hidden'))
    checked=transfer.import_package({'folder':str(moved)});assert checked['can_import']
    imported=transfer.import_package({'folder':str(moved),'dry_run':False});q=core.get_project(imported['project_id'])
    assert core.get_project(p['id'])==before and q['exports']==[] and q['versions']==[] and q['id']!=p['id']
    assert pr.status(q,True)['ready']
    out=render.render_project(q['id'],Task());assert Path(out['path']).is_file()
    report=json.loads(Path(out['quality']).read_text('utf8'));assert report['full_decode'] and report['frames']==120

def test_manifest_only_relink_rejects_same_name_wrong_content_and_traversal(project,tmp_path):
    p=project;result=transfer.package(p['id'],Task(),0,False);folder=Path(result['folder']);new=tmp_path/'new';new.mkdir()
    for a in p['assets']:shutil.move(a['path'],new/Path(a['path']).name)
    assert not transfer.import_package({'folder':str(folder)})['can_import']
    assert transfer.import_package({'folder':str(folder),'search_roots':[str(new)]})['can_import']
    (new/'product.png').write_bytes(b'wrong image')
    assert not transfer.import_package({'folder':str(folder),'search_roots':[str(new)]})['can_import']
    with pytest.raises(ValueError,match='缺失'):transfer.import_package({'folder':str(folder),'search_roots':[str(new)],'dry_run':False})
    data=json.loads((folder/'project.yingxu.json').read_text('utf8'));data['files'][0]['relative']='../../escape';core.write_json(folder/'project.yingxu.json',data)
    with pytest.raises(ValueError,match='越界'):transfer.read_package(folder)

def test_otio_handoff_roundtrip_and_no_effect_overclaim(project):
    import opentimelineio as otio
    result=transfer.handoff(project['id'],Task(),0);timeline=otio.adapters.read_from_file(result['path'])
    assert result['video_clips']==2 and len(timeline.tracks)==2 and timeline.duration().to_seconds()==4
    assert timeline.tracks[0][1].source_range.duration.value==60
    assert '仅原片剪点' in timeline.tracks[0][0].metadata['yingxu']['note']

def test_otio_handoff_uses_actual_audio_cuts_and_rejects_stale_mix(project):
    p=project
    raw=np.repeat([.1,.2,.3,.4],48000).astype('float32')
    sf.write(p['mix_path'],np.column_stack([raw,raw]),48000,subtype='FLOAT')
    p['audio_ranges']=[[1,2],[3,4]]
    p['voice_duration']=2
    p['captions']=[{'start':0,'end':1,'text':'第一句'},{'start':1,'end':2,'text':'第二句'}]
    for s in p['scenes']:s['frames']=30
    core.save_project(p)
    out=transfer.handoff(p['id'],Task(),0)
    actual,sr=sf.read(Path(out['folder'])/'mix.wav',always_2d=True)
    assert sr==48000 and len(actual)==96000
    assert np.allclose(actual[:48000],.2,atol=1e-6) and np.allclose(actual[48000:],.4,atol=1e-6)
    production_build.prepare(p['id'],Task(),0)
    q=core.get_project(p['id']);locked=Path(q['production']['plan']['audio'])
    locked.write_bytes(b'changed')
    with pytest.raises(ValueError,match='依赖已变化'):transfer.handoff(q['id'],Task(),q['revision'])

def test_real_task_replay_changes_only_trial_and_reports_difference(project):
    p=project;q=copy.deepcopy(p);q['scenes'][0]['labels'][0]['secondary']='42 W';core.commit_change(p,q,'修正参数')
    baseline=core.get_project(p['id'])
    args={'project_id':p['id'],'expected_revision':1,'from_revision':0,'name':'修正参数','instruction':'将产品 A 参数改为 42 W','approved':True,'facets':['labels']}
    case=ev.capture(args);trial=ev.trial({'case_id':case['id']});tid=trial['project_id']
    result=ev.evaluate({'project_id':tid,'case_id':case['id']});assert not result['automatic_match']
    t=core.get_project(tid);u=copy.deepcopy(t);u['scenes'][0]['labels'][0]['secondary']='42 W';core.commit_change(t,u,'试验修订')
    result=ev.evaluate({'project_id':tid,'case_id':case['id']});assert result['automatic_match'] and not result['export_check']['can_copy']
    assert core.get_project(p['id'])==baseline and not trial['model_called']
    with pytest.raises(ValueError,match='试验副本'):ev.evaluate({'project_id':p['id'],'case_id':case['id']})

def test_api_new_tools_schema_and_version_required(project):
    names={t['name'] for t in agent_api.TOOLS}
    assert {'timeline_read','review_context','revision_diff','project_package','evaluation_trial','style_pack_apply'}<=names
    page=agent_api.execute('timeline_read',{'project_id':project['id'],'section':'scenes','limit':1},start_job)
    assert page['total']==2 and page['next_offset']==1
    with TestClient(app) as client:
        assert client.get('/api/projects/'+project['id']+'/timeline').json()['duration']==4
        r=client.post('/api/projects/'+project['id']+'/jobs',headers={'X-Workbench':'1'},json={'kind':'timeline_preview','expected_revision':99})
        assert r.status_code==400

def test_real_agent_repair_loop_is_scoped_and_preserves_original(project,monkeypatch):
    import time
    p=export(project);e=p['exports'][-1];sid=p['scenes'][0]['id']
    issue=delivery.review_update({'project_id':p['id'],'expected_revision':p['revision'],'expected_review_revision':0,'action':'report','export_id':e['id'],'start':.2,'end':.4,'note':'将参数改为42 W'})
    monkeypatch.setattr(core,'provider_config',lambda:{'base_url':'https://example.invalid','model':'mock-editor','vision_model':'mock-vision','max_tokens':1000})
    monkeypatch.setattr(core,'api_key',lambda:'')
    def response(name,args):return {'tool_calls':[{'id':core.uid(),'type':'function','function':{'name':name,'arguments':json.dumps(args)}}]}
    labels=copy.deepcopy(p['scenes'][0]['labels']);labels[0]['secondary']='42 W'
    replies=[response('review_context',{'project_id':p['id'],'issue_id':issue['issue_id']}),
             response('visual_edit',{'project_id':p['id'],'expected_revision':p['revision'],'scene_id':sid,'labels':labels}),
             response('revision_diff',{'project_id':p['id'],'from_revision':p['revision']}),{'content':'已修改，等待实际预览复查。'}]
    monkeypatch.setattr(agent_runner,'request_model',lambda *args:(replies.pop(0),{'total_tokens':12}))
    run=agent_runner.start(p['id'],{'instruction':'修复指定批注','scope':'labels','request_limit':4,'repair_issue_id':issue['issue_id']},start_job)
    until=time.time()+15
    while run['id'] in agent_runner.ACTIVE and time.time()<until:time.sleep(.02)
    finished=agent_runner.read(run['id']);q=core.get_project(p['id'])
    assert finished['status']=='review' and finished['requests']==4
    assert q['scenes'][0]['labels'][0]['secondary']=='42 W' and q['scenes'][1]==p['scenes'][1]
    assert q['production']['plan']['audio']==p['production']['plan']['audio']
    assert delivery.unresolved(q,delivery.state(q['id']))

def test_migrated_graphic_remains_editable_after_release(project,tmp_path):
    from backend import graphic_templates as gt,generated_graphics as gg
    p=project;spec={'template':'product_compare','frames':120,'theme':'dark','heading':'Compare','columns':[{'title':'A','image':{'asset_id':'product'},'rows':[{'label':'Power','value':'42 W'}]},{'title':'B','image':{'asset_id':'product'},'rows':[{'label':'Power','value':'80 W'}]}]}
    created=gt.create({'project_id':p['id'],'expected_revision':0,'name':'对比图','spec':spec})
    q=core.get_project(p['id']);q['scenes']=[make_scene({'frames':120,'text':'图形'},created['asset_id'],0)];core.save_project(q)
    exported=export(q);result=transfer.package(p['id'],Task(),exported['revision']);moved=tmp_path/'graphic-package';shutil.copytree(result['folder'],moved)
    imported=transfer.import_package({'folder':str(moved),'dry_run':False});r=core.get_project(imported['project_id'])
    production_build.release({'project_id':r['id'],'expected_revision':0});r=core.get_project(r['id']);m=production_build.timeline_plan(r)
    graphic=m['assets'][m['scenes'][0]['asset']]['graphic_spec']
    assert all(Path(path).is_relative_to(moved) for path in gt.dependencies(graphic))
    assert gg.Renderer(graphic).frame(60).shape==(1080,1920,3)

def test_package_does_not_collect_a_file_path_written_in_instructions(project,tmp_path):
    secret=tmp_path/'provider.key';secret.write_text('do not copy')
    project['instructions']=str(secret)
    data=transfer.manifest(project)
    assert str(secret) not in {f['source'] for f in data['files']}
