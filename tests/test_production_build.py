import copy,json,shutil
from pathlib import Path
import numpy as np
import pytest,soundfile as sf
from fastapi.testclient import TestClient
from backend import core,media,narration,storyboard,production as pr,production_build as build,production_render,production_graphics as gfx,render,agent_api,agent_runner
from backend.server import app
from backend.intelligence import make_scene

class Task:
    id='native-build-test'
    process=None
    def check(self):pass
    def update(self,*a):pass

@pytest.fixture(scope='module')
def sources(tmp_path_factory):
    d=tmp_path_factory.mktemp('native_sources')
    media.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=size=640x360:rate=30:duration=16','-an','-c:v','libx264','-preset','ultrafast',d/'video.mp4'])
    media.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=300:sample_rate=48000:duration=2','-c:a','aac',d/'mix.m4a'])
    return d

@pytest.fixture
def project(sources,tmp_path):
    mix=tmp_path/'mix.m4a';shutil.copy2(sources/'mix.m4a',mix)
    p=core.create_project('原生新片',audio_mode='mixed',mix_path=str(mix),voice_duration=2,auto_sfx=False,editing_profile='tech-review-v1')
    p['assets']=[dict(id='v',kind='video',name='实拍',path=str(sources/'video.mp4'),duration=16,width=640,height=360,tags=[])]
    p['scenes']=[make_scene(dict(frames=30,text='first'),'v',0),make_scene(dict(frames=30,text='second'),'v',1)]
    p['captions']=[dict(start=0,end=1,text='第一句'),dict(start=1,end=2,text='第二句')]
    core.save_project(p);return p

def prepare(p):return build.prepare(p['id'],Task(),p['revision'])

def test_new_project_preflight_readonly_compile_render_and_release(project):
    p=project;before=copy.deepcopy(p);check=build.preflight(p)
    assert check['can_prepare'] and check['continuous_groups']==1 and not check['requires_external_project_script']
    assert core.get_project(p['id'])==before
    result=prepare(p);q=core.get_project(p['id']);m=q['production']['plan']
    assert result['revision']==1 and q['production']['origin']=='workbench'
    assert m['lut'] is None and all(a['grade']['profile']=='neutral' for a in m['assets'].values())
    assert not m.get('reused_bases') and pr.status(q,True)['ready']
    assert q['scenes']==p['scenes'] and q['audio_mode']=='mixed' and q['mix_path']==p['mix_path']
    out=render.render_project(p['id'],Task());report=json.loads(Path(out['quality']).read_text('utf8'))
    assert report['full_decode'] and report['frames']==60 and report['audio_bitstream_identical']
    assert [x['base_origin'] for x in report['records']]==['built_from_source','cache']
    saved=core.get_project(p['id']);assert build.release(dict(project_id=p['id'],expected_revision=1,dry_run=True))['can_apply']
    assert core.get_project(p['id'])==saved
    r=build.release(dict(project_id=p['id'],expected_revision=1));q=core.get_project(p['id'])
    assert not q.get('production') and q['exports']==saved['exports'] and r['revision']==2
    assert prepare(q)['revision']==3


def test_production_media_ids_map_to_inspectable_sources_without_mutation(project):
    p=project;prepare(p);before=core.get_project(p['id'])
    for section in ('assets','scenes'):
        result=pr.read(dict(project_id=p['id'],section=section,limit=1))
        assert len(result['items'])==1 and result['items'][0]['source_asset_id']=='v'
        assert result['items'][0]['source_asset_name']=='实拍'
        assert 'source_asset_id' in result['id_usage']
    aid=next(iter(before['production']['plan']['assets']))
    with pytest.raises(ValueError,match='source_asset_id=v'):
        agent_api.frame(dict(project_id=p['id'],asset_id=aid,seconds=.5))
    result=agent_api.frame(dict(project_id=p['id'],asset_id='v',seconds=.5))
    assert result['frame']['data'] and result['seconds']==.5
    assert core.get_project(p['id'])==before


def test_production_source_mapping_never_falls_back_to_other_media(project):
    p=project;prepare(p);q=core.get_project(p['id']);aid=next(iter(q['production']['plan']['assets']))
    assert pr.source_asset(q,'unknown') is None
    q['assets'][0]['path']+='-different'
    assert pr.source_asset(q,aid) is None

def test_grade_and_all_labels_survive_prepare_release_cycle(project):
    p=project
    labels=[dict(primary='MR4',secondary='42 W',x=.3,y=.1,start=.1,end=.8),dict(primary='MR4BT',secondary='80 W',x=.7,y=.1)]
    p['scenes'][0]['labels']=labels;p['caption_suppression']=[[0,1]];core.save_project(p)
    prepare(p);q=core.get_project(p['id']);m=q['production']['plan'];s=m['scenes'][0]
    layout=gfx.prepare(s,m['captions'],m['caption_suppression'],m['label_style'])
    assert len(layout[2])==2 and layout[2][0][:2]==(.1,.8) and not layout[1]
    aid=s['asset'];g={**m['assets'][aid]['grade'],'rgb_gains':[1.03,1,1.02],'midtone_delta':.03,'brightness':.04,'saturation':1.07,'stabilization':'subpixel'}
    pr.edit(dict(project_id=p['id'],expected_revision=1,changes=[dict(kind='grade',id=aid,value=g)]))
    build.release(dict(project_id=p['id'],expected_revision=2));q=core.get_project(p['id']);prepare(q)
    m=core.get_project(p['id'])['production']['plan']
    assert m['assets'][m['scenes'][0]['asset']]['grade']==g and m['scenes'][0]['editorial_labels']==labels

def test_native_labels_composite_with_subtitles_as_rgb(project):
    p=project;p['scenes'][0]['labels']=[dict(primary='耳夹耳机',secondary='型号 A',x=.3,y=.1),dict(primary='Model B',secondary='另一款产品',x=.7,y=.1,start=.1)]
    m=build.timeline_plan(p);s=m['scenes'][0];layout=gfx.prepare(s,m['captions'],label_style=m['label_style'],caption_size=m['caption_size'])
    class Capture:
        def read(self):return True,np.full((1080,1920,3),70,np.uint8)
    result=gfx.frame(s,layout,Capture(),15,len(m['scenes']))
    assert result.shape==(1080,1920,3) and result.dtype==np.uint8
    assert np.any(result[70:250,400:1600]!=70) and np.any(result[900:1050]!=70)

def test_missing_log_lut_and_privacy_masks_block_prepare(project,tmp_path):
    p=project;p['assets'][0]['log_profile']='dlog2';core.save_project(p)
    assert any('LUT' in x['text'] and x['severity']=='error' for x in build.preflight(p)['issues'])
    with pytest.raises(ValueError,match='LUT'):prepare(p)
    lut=tmp_path/'test.cube';lut.write_text('LUT_3D_SIZE 2\n0 0 0\n1 0 0\n0 1 0\n1 1 0\n0 0 1\n1 0 1\n0 1 1\n1 1 1\n')
    p['assets'][0]['lut']=str(lut);assert build.preflight(p)['can_prepare']
    p['scenes'][0]['mosaic']={'x':.1};assert not build.preflight(p)['can_prepare']
    assert core.get_project(p['id'])['revision']==0

def test_per_scene_grade_and_source_jumps_do_not_share_stabilization(project):
    p=project;p['scenes'][1]['exposure']=.2
    assert build.preflight(p)['continuous_groups']==0
    p['scenes'][1]['exposure']=0;p['scenes'][1]['source_in']=2
    assert build.preflight(p)['continuous_groups']==0

def test_multiple_label_edit_keeps_audio_and_old_profiles_rejected(project):
    p=project;prepare(p);q=core.get_project(p['id']);before=copy.deepcopy(q['production']['plan'])
    labels=[dict(primary='Left',secondary='42 W',x=.25,y=.1),dict(primary='Right',secondary='80 W',x=.75,y=.1)]
    pr.edit(dict(project_id=p['id'],expected_revision=1,changes=[dict(kind='labels',id=p['scenes'][0]['id'],value=labels)]))
    q=core.get_project(p['id']);assert q['production']['plan']['audio']==before['audio'] and pr.status(q,True)['ready']
    assert q['production']['plan']['scenes'][0]['editorial_labels']==labels
    aid=next(iter(before['assets']));g={**before['assets'][aid]['grade'],'profile':'dlog2'}
    with pytest.raises(ValueError,match='旧项目'):pr.edit(dict(project_id=p['id'],expected_revision=2,changes=[dict(kind='grade',id=aid,value=g)]))

def test_running_backend_rejects_tasks_after_code_update(project,monkeypatch):
    from backend import runtime,server
    monkeypatch.setattr(runtime,'source_hash',lambda:'different-source-build')
    assert server.health()['restart_required']
    with pytest.raises(ValueError,match='重新启动'):server.start_job(project['id'],{'kind':'preview'})


def test_suspended_sound_blocks_exports_but_keeps_source_editable(project):
    from backend import editorial
    p=project;p['suspended_sound_design']={'cues':[],'music':{'mode':'none'}};core.save_project(p)
    assert any('暂存' in i['text'] for i in build.preflight(p)['issues'])
    assert any(i.get('code')=='sound_suspended' for i in editorial.quality_report(p)['issues'])
    with pytest.raises(ValueError,match='暂存'):render.render_project(p['id'],Task())
    result=agent_api.edit(dict(project_id=p['id'],expected_revision=p['revision'],scope='full',operations=[dict(op='update_scene',scene_id=p['scenes'][0]['id'],patch={'exposure':.1})]))
    assert result['revision']==1 and core.get_project(p['id'])['suspended_sound_design']==p['suspended_sound_design']

def test_cancel_and_stale_revision_cannot_attach_partial_plan(project):
    p=project
    with pytest.raises(ValueError,match='版本'):build.prepare(p['id'],Task(),99)
    class Stop(Task):
        def update(self,progress,*args):
            if progress>=88:raise core.Cancelled('stop before commit')
    with pytest.raises(core.Cancelled):build.prepare(p['id'],Stop(),0)
    assert core.get_project(p['id'])==p

def test_changed_source_during_mix_and_after_prepare_are_detected(project,monkeypatch):
    p=project;original=media.run
    def run(args,*a,**k):
        result=original(args,*a,**k)
        if str(args[-1]).endswith('locked_audio.m4a'):
            source=Path(p['mix_path']);source.write_bytes(source.read_bytes()+b'changed')
        return result
    monkeypatch.setattr(media,'run',run)
    with pytest.raises(ValueError,match='来源文件发生变化'):prepare(p)
    assert core.get_project(p['id'])['revision']==0

def test_native_tool_scope_and_job_routing(project,monkeypatch):
    from backend import server
    p=project;client=TestClient(app,headers={'X-Workbench':'1'})
    assert client.post('/api/agent/call',json={'name':'production_preflight','arguments':{'project_id':p['id']}}).json()['can_prepare']
    seen=[];monkeypatch.setattr(server.production_build,'prepare',lambda pid,t,revision:seen.append((pid,revision)) or {'ok':True})
    monkeypatch.setattr(server,'submit',lambda pid,kind,fn:fn(Task()))
    r=client.post('/api/agent/call',json={'name':'run_job','arguments':{'project_id':p['id'],'kind':'production_prepare','expected_revision':0}})
    assert r.status_code==200 and seen==[(p['id'],0)]
    assert client.post('/api/agent/call',json={'name':'run_job','arguments':{'project_id':p['id'],'kind':'production_prepare'}}).status_code==400
    for scope in ('inspect','labels','color'):
        with pytest.raises(ValueError):agent_runner.policy(dict(project_id=p['id'],scope=scope),'production_release',dict(project_id=p['id'],expected_revision=0))
    agent_runner.policy(dict(project_id=p['id'],scope='audio'),'production_release',dict(project_id=p['id'],expected_revision=0))
    agent_runner.policy(dict(project_id=p['id'],scope='full'),'production_release',dict(project_id=p['id'],expected_revision=0))

def test_raw_narration_to_storyboard_to_native_finishing(project,tmp_path):
    p=project;voice=tmp_path/'voice.wav';record=tmp_path/'listen.wav';music=tmp_path/'music.wav'
    t=np.arange(5*48000)/48000;sf.write(voice,.06*np.sin(2*np.pi*300*t),48000,subtype='FLOAT')
    t=np.arange(12*48000)/48000;sf.write(record,.04*np.sin(2*np.pi*750*t),48000,subtype='FLOAT');sf.write(music,.05*np.sin(2*np.pi*100*t),48000,subtype='FLOAT')
    p.update(audio_mode='narration',narration=str(voice),mix_path='',voice_duration=5,scenes=[],music=str(music),auto_sfx=True)
    p['assets'].append(dict(id='rec',name='试听',kind='audio',path=str(record),duration=12))
    p['source_transcript']=narration.source_record(voice,[dict(start=.1,end=.9,text='录错的第一遍'),dict(start=1.1,end=2.9,text='保留完整正确的一遍'),dict(start=3.1,end=4.9,text='接下来继续讲解')]);core.save_project(p)
    assert not build.preflight(p)['can_prepare']
    r=narration.save_plan(dict(project_id=p['id'],expected_revision=0,takes=[dict(take_id='good',sentence_id='one',source_start=1,source_end=3,gap_after=.1),dict(take_id='next',sentence_id='two',source_start=3,source_end=5,gap_after=.1)],inserts=[dict(after_take_id='good',asset_id='rec',source_in=1,product='测试产品',group='音质对比')]))
    narration.compile_voice(p['id'],Task(),r['revision']);q=core.get_project(p['id'])
    rows=storyboard.units(q);assign=[];offset=0
    for u in rows:assign.append(dict(unit_id=u['id'],asset_id='v',source_in=offset,reason='验证时间线连接'));offset+=u['frames']/30
    storyboard.save_plan(dict(project_id=p['id'],expected_revision=q['revision'],assignments=assign));q=core.get_project(p['id'])
    storyboard.apply_plan(dict(project_id=p['id'],expected_revision=q['revision']));q=core.get_project(p['id'])
    assert build.preflight(q)['can_prepare'];r=prepare(q);q=core.get_project(p['id']);folder=Path(r['source'])
    checks=json.loads((folder/'audio_checks.json').read_text('utf8'));assert checks['other_stems_silent'] and checks['listening_windows']==1
    for role in ('voice','music','sfx'):
        wave,_=sf.read(folder/f'stem_{role}.wav');lo,hi=round(2.1*48000),round(12.1*48000)
        assert not np.any(wave[lo:hi])
    m=q['production']['plan'];assert sum(s['kind']=='listening' for s in m['scenes'])==1
    assert len(q['voice_takes'])==2 and all('录错' not in c['text'] for c in m['captions'])
    out=render.render_project(p['id'],Task());assert out['checks']['frames']==426 and out['checks']['audio_bitstream_identical']
    from backend import editor_interchange
    q=core.get_project(p['id']);unchanged=copy.deepcopy(q)
    handoff=editor_interchange.export_project(q['id'],Task(),q['revision'],'resolve','finished','stems')
    assert handoff['audio_tracks']==3 and handoff['captions_baked'] and not handoff['mastering_applied_to_tracks']
    assert Path(handoff['reference_mix']).is_file()
    for role in ('voice','music','sfx','listening'):
        original,_=sf.read(folder/f'stem_{role}.wav')
        exported,_=sf.read(Path(handoff['folder'])/'stems'/f'stem_{role}.wav')
        assert np.array_equal(original,exported)
    assert core.get_project(p['id'])==unchanged
