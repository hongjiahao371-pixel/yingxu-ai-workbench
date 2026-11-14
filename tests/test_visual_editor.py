import copy
import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image
from fastapi.testclient import TestClient

from backend import core, editorial, agent_api, agent_runner, production_build, production_graphics, render
from backend import media
from backend import visual_editor as visual
from backend.intelligence import make_scene
from backend.server import app


class Task:
    process=None
    def check(self): pass
    def update(self,*a): pass


@pytest.fixture
def project(tmp_path):
    path=tmp_path/'product.png'
    Image.new('RGB',(640,360),(80,100,120)).save(path)
    mix=tmp_path/'mix.m4a'
    media.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=330:duration=2','-c:a','aac',mix])
    p=core.create_project('Visual editor test',width=640,height=360,voice_duration=2,editing_profile=editorial.PROFILE['id'],auto_sfx=False,audio_mode='mixed',mix_path=str(mix))
    p['assets']=[dict(id='a',kind='image',path=str(path),duration=0,width=640,height=360,name='Product',tags=[])]
    p['scenes']=[make_scene({'frames':60,'text':'Product detail'},'a',0)]
    p['scenes'][0].update(title='',labels=[dict(primary='Product A',secondary='12 mm',x=.5,y=.12)])
    core.save_project(p)
    return p


def args(p,**kw):
    return dict(project_id=p['id'],scene_id=p['scenes'][0]['id'],expected_revision=p['revision'],**kw)


def test_manual_edits_survive_unrelated_changes_and_guard_every_writer(project):
    p=project
    labels=[dict(primary='MR4BT',secondary='80 W',x=.65,y=.2,size=1.1,animation='reveal',primary_color='#FFFFFF')]
    result=visual.edit(args(p,labels=labels),manual=True)
    q=core.get_project(p['id'])
    assert result['revision']==1 and visual.read(args(q))['protected']
    assert q['assets']==p['assets'] and q['captions']==p['captions'] and q['music_db']==p['music_db']
    original=copy.deepcopy(q)
    for change in ('labels','delete','protection'):
        bad=copy.deepcopy(q)
        if change=='labels':bad['scenes'][0]['labels']=[]
        elif change=='delete':bad['scenes']=[]
        else:bad['visual_protection']={}
        with pytest.raises(ValueError,match='确认保护'):core.save_project(bad)
        with pytest.raises(ValueError,match='确认保护'):core.commit_change(q,bad,'bad write')
    assert core.get_project(p['id'])==original
    q['scenes'][0]['exposure']=.1
    core.commit_change(original,q,'grade only')
    assert core.get_project(p['id'])['scenes'][0]['labels']==labels
    with pytest.raises(ValueError,match='保护'):visual.edit(args(q,labels=[]))
    visual.unlock(p['id'],q['scenes'][0]['id'],q['revision'])
    q=core.get_project(p['id'])
    assert visual.edit(args(q,labels=[]))['revision']==4


def test_dry_run_conflict_invalid_style_and_locked_scene_are_atomic(project):
    p=project;labels=copy.deepcopy(p['scenes'][0]['labels'])
    assert visual.edit(args(p,labels=labels,dry_run=True))['can_apply']
    assert core.get_project(p['id'])==p
    with pytest.raises(ValueError,match='版本'):visual.edit({**args(p,labels=labels),'expected_revision':True})
    for patch in ({'x':-.5},{'size':5},{'secondary_color':'url(evil)'},{'animation':'random'},{'on_light':'yes'},{'end':30}):
        bad=[{**labels[0],**patch}]
        with pytest.raises(ValueError):visual.edit(args(p,labels=bad),manual=True)
    assert core.get_project(p['id'])==p
    p['scenes'][0]['locked']=True;core.save_project(p)
    with pytest.raises(ValueError,match='锁定'):visual.edit(args(p,labels=[]),manual=True)


@pytest.mark.parametrize('mode',['fade','reveal','none'])
def test_repeatable_random_seek_and_stationary_glyphs(project,mode):
    labels=[{**project['scenes'][0]['labels'][0],'animation':mode}]
    report=visual.check(args(project,labels=labels))
    assert report['passed'] and report['labels'][0]['hold_pixels_stable']
    assert len(report['labels'][0]['frames_checked'])>=5
    assert '全片' in report['scope']
    read=visual.read(args(project,labels=labels),pictures=True)
    assert read['elements'][0]['layers'][0]['image'].startswith('data:image/png;base64,')


def test_overlap_is_a_review_warning_not_false_determinism_failure(project):
    labels=project['scenes'][0]['labels']*2
    report=visual.check(args(project,labels=labels))
    assert report['passed'] and len(report['warnings'])==1
    labels[0]={**labels[0],'end':1};labels[1]={**labels[1],'start':1}
    assert not visual.check(args(project,labels=labels))['warnings']


def test_frontend_and_agent_routes_share_validation_and_scope(project):
    client=TestClient(app,headers={'X-Workbench':'1'});p=project;sid=p['scenes'][0]['id']
    data={'scene_id':sid,'expected_revision':0,'labels':p['scenes'][0]['labels']}
    url=f'/api/projects/{p["id"]}/visual/'
    assert TestClient(app).post(url+'save',json=data).status_code==403
    assert client.post(url+'layout',json=data).json()['elements'][0]['layers']
    assert client.post(url+'save',json=data).status_code==200
    assert client.post(url+'save',json=data).status_code==400
    q=core.get_project(p['id'])
    assert agent_api.execute('visual_read',{'project_id':p['id'],'scene_id':sid},None)['protected']
    with pytest.raises(ValueError,match='保护'):agent_api.execute('visual_edit',args(q,labels=[]),None)
    with pytest.raises(ValueError):agent_api.execute('visual_edit',{**args(q,labels=[]),'manual':True},None)
    for scope in ('audio','color','inspect'):
        assert 'visual_edit' not in {x['function']['name'] for x in agent_runner.tool_defs(scope)}
    assert 'visual_edit' in {x['function']['name'] for x in agent_runner.tool_defs('labels')}
    assert client.post(url+'unlock',json={'scene_id':sid,'expected_revision':1}).status_code==200


def test_actual_background_uses_processing_and_has_no_baked_labels(project):
    p=project;p['scenes'][0]['exposure']=.5;core.save_project(p)
    result=visual.frame_job(p['id'],p['scenes'][0]['id'],0,20,Task())
    key=result['url'].split('/')[-1]
    image=np.array(Image.open(core.project_dir(p['id'])/'visual_frames'/(key+'.png')))
    assert image.shape==(360,640,3)
    assert image.mean(axis=(0,1))[0]>95  # original red 80: grade really applied
    assert image.std(axis=(0,1)).max()<3  # no product text baked into editable background
    client=TestClient(app)
    assert client.get(result['url']).status_code==200
    assert client.get(f'/api/projects/{p["id"]}/visual/frames/not-a-frame').status_code==404
    p['scenes'][0]['mosaic']={'x':.1};core.save_project(p)
    with pytest.raises(ValueError,match='遮挡'):visual.frame_job(p['id'],p['scenes'][0]['id'],0,0,Task())


def test_native_finishing_pixels_equal_editor_and_audio_is_preserved(project):
    p=project;p.update(width=1920,height=1080)
    core.save_project(p)
    production_build.prepare(p['id'],Task(),0)
    q=core.get_project(p['id']);audio=q['production']['plan']['audio']
    before_audio=Path(audio).read_bytes()
    labels=[dict(primary='MR4BT',secondary='80 W',x=.5,y=.12,size=1.1,animation='reveal')]
    visual.edit(args(q,labels=labels),manual=True)
    q=core.get_project(p['id']);m=q['production']['plan'];s=m['scenes'][0]
    assert Path(m['audio']).read_bytes()==before_audio
    layout=production_graphics.prepare(s,[],label_style=m['label_style'])
    class Capture:
        def read(self):return True,np.full((1080,1920,3),80,np.uint8)
    # Exact full resolution pixels, away from project entrance/exit fades.
    for fi in (20,25,30):
        real=production_graphics.frame(s,layout,Capture(),fi,1)
        layers=editorial.label_layers(q,q['scenes'][0])
        editor=editorial.paint_labels(Image.new('RGB',(1920,1080),(80,80,80)),layers,fi/30,m['label_style'])
        assert np.array_equal(real,np.array(editor))
    # Round trip through prepare/release preserves protected content.
    production_build.release({'project_id':p['id'],'expected_revision':q['revision']})
    q=core.get_project(p['id']);assert visual.read(args(q))['protected']
    production_build.prepare(p['id'],Task(),q['revision'])
    q=core.get_project(p['id'])
    exported=render.render_project(p['id'],Task())
    assert exported['checks']['audio_bitstream_identical'] and exported['checks']['frames']==60


def test_legacy_finishing_labels_convert_without_losing_sound(project):
    p=project;p.update(width=1920,height=1080);core.save_project(p)
    production_build.prepare(p['id'],Task(),0)
    q=core.get_project(p['id']);m=q['production']['plan'];s=m['scenes'][0]
    q['production']['origin']='imported';s.pop('editorial_labels');s.pop('editorial_title')
    s['label']={'primary':'Old','secondary':'12 mm','x':960,'y':100,'on_light':False,'style':'fade'}
    from backend import production as pr
    q['production']['plan_digest']=pr.digest(m);core.save_project(q)
    assert visual.read(args(q))['labels'][0]['primary']=='Old'
    audio=m['audio'];labels=[dict(primary='New',secondary='12 mm',x=.5,y=.1)]
    visual.edit(args(q,labels=labels),manual=True)
    q=core.get_project(p['id'])
    assert pr.status(q,True)['ready'] and q['production']['plan']['audio']==audio
    assert 'label' not in q['production']['plan']['scenes'][0]
