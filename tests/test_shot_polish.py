import copy
import json
from pathlib import Path
import pytest
from backend import core, cut_safety, media, render, shot_polish as sp
from test_workbench import client, project, Dummy


def req(p, mode='both', **args):
    return sp.apply(p['id'], dict(scene_id=p['scenes'][0]['id'],expected_revision=p['revision'],mode=mode,**args))


@pytest.fixture
def silent(project, monkeypatch):
    monkeypatch.setattr(sp,'_source',lambda path:(60,20,True))
    return project


def test_preflight_save_and_history_while_dialogue_protected(silent):
    pid=silent['id']
    cut_safety.configure(pid,{'expected_revision':0,'locks':{'dialogue':True,'captions':True,'format':True}})
    before=core.get_project(pid)
    trial=req(before)
    assert trial['dry_run'] and trial['speed']==.5 and trial['duration']==5
    assert trial['source_in']==2 and trial['source_out']==4.5 and trial['old_out']==7
    assert before==core.get_project(pid)
    with pytest.raises(ValueError,match='先预检'):
        req(before,mode='slow',dry_run=False,check_id=trial['check_id'])
    saved=req(before,dry_run=False,check_id=trial['check_id'])
    after=core.get_project(pid)
    assert saved['revision']==after['revision']==2
    expected=copy.deepcopy(before)
    expected['scenes'][0].update(stabilize=True,speed=.5)
    assert all(after[k]==v for k,v in expected.items() if k not in ('revision','versions','updated'))
    with pytest.raises(ValueError,match='版本'):
        req(before,dry_run=False,check_id=trial['check_id'])
    r=client.post('/api/projects/'+pid+'/restore/'+saved['version_id'])
    assert r.status_code==200 and core.get_project(pid)['scenes']==before['scenes']


@pytest.mark.parametrize('fields,pattern',[
    ({'locked':True},'受保护'),({'mosaic':{'x':1}},'遮挡'),({'audio_enabled':True},'原声'),
    ({'overlays':[{'audio_enabled':True}]},'原声'),({'stabilize':True},'重复保存')])
def test_protected_shot(silent,fields,pattern):
    silent['scenes'][0].update(fields)
    core.save_project(silent)
    with pytest.raises(ValueError,match=pattern):req(silent,'stabilize')
    assert core.get_project(silent['id'])==silent


@pytest.mark.parametrize('key,value,text',[
    ('production',{'origin':'x'},'精剪'),
    ('suspended_sound_design',{'origin':'x'},'暂存'),
    ('sound_design',{'timeline_signature':'invalid'},'声音方案')])
def test_project_blocks(silent,key,value,text):
    silent[key]=value
    core.save_project(silent)
    with pytest.raises(ValueError,match=text):req(silent)


def test_actual_source_rates_and_recheck(project,monkeypatch):
    for rate,regular in [(30,True),(60,False),(24,True)]:
        monkeypatch.setattr(sp,'_source',lambda path:(rate,20,regular))
        with pytest.raises(ValueError,match='仅增稳'):req(project,'slow')
        assert req(project,'stabilize')['speed']==1
    monkeypatch.setattr(sp,'_source',lambda path:(60000/1001,20,True))
    trial=req(project)
    assert trial['speed']==.5005
    monkeypatch.setattr(sp,'_source',lambda path:(59.94,20,True))
    assert req(project)['speed']==.5006
    monkeypatch.setattr(sp,'_source',lambda path:(60000/1001,20,True))
    Path(project['assets'][0]['path']).write_bytes(b'changed source')
    with pytest.raises(ValueError,match='预检'):req(project,dry_run=False,check_id=trial['check_id'])
    assert core.get_project(project['id'])==project


def test_real_slow_stabilized_render(project,tmp_path):
    path=tmp_path/'real.mp4'
    media.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=640x360:rate=60:duration=1.5','-c:v','libx264','-pix_fmt','yuv420p',path])
    p=project
    p.update(width=640,height=360,voice_duration=1,audio_ranges=[[0,1]],captions=[],scenes=p['scenes'][:1])
    p['scenes'][0].update(frames=30,source_in=.1)
    p['assets'][0].update(path=str(path),fps=60,duration=1.5,fingerprint=core.fingerprint(path))
    core.save_project(p)
    trial=req(p)
    assert trial['source_fps']==60 and trial['speed']==.5
    req(p,dry_run=False,check_id=trial['check_id'])
    p=core.get_project(p['id'])
    clip=render.render_project(p['id'],Dummy(),start=0,seconds=1)['path']
    meta=json.loads(media.run(['ffprobe','-v','error','-select_streams','v:0','-count_frames','-show_entries','stream=nb_read_frames,avg_frame_rate','-of','json',clip]))['streams'][0]
    assert int(meta['nb_read_frames'])==30 and meta['avg_frame_rate']=='30/1'
