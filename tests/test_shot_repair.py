import copy
import numpy as np
import pytest
import soundfile as sf
from PIL import Image
from backend import core,shot_repair as sr,sound_design as sd,agent_api,agent_runner,render
from test_narration import Task

@pytest.fixture
def project(tmp_path):
    core.init();voice=tmp_path/'voice.wav';sf.write(voice,np.sin(np.arange(6*48000)*.03)*.1,48000,subtype='FLOAT')
    p=core.create_project('局部产品画面更正',narration=str(voice),voice_duration=6,audio_ranges=[[0,6]],auto_sfx=False)
    for name,color in [('Q2','blue'),('SE','silver')]:
        path=tmp_path/(name+'.png');Image.new('RGB',(1920,1080),color).save(path)
        p['assets'].append(dict(id=name,kind='image',path=str(path),duration=0,width=1920,height=1080,name=name,fingerprint=core.fingerprint(path)))
    p['captions']=[{'start':0,'end':3,'text':'这是Q2'},{'start':3,'end':6,'text':'这是SE'}]
    p['scenes']=[{'id':'wrong','asset_id':'Q2','source_in':0,'frames':180,'labels':[{'primary':'Q2','x':.5,'y':.1,'start':.1,'end':3.1}]}]
    p['sound_design']={'origin':'agent_explicit','reference_required':False,'music_bindings':{},'music':{'mode':'none'},
        'cues':[{'scene_id':'wrong','offset':3.25,'type':'click','gain_db':-18,'reason':'提示','evidence_segments':[]}],
        'timeline_signature':sd.timeline_signature(p),'listening_signature':sd._h([])}
    core.save_project(p);return p

def arguments(p):return dict(project_id=p['id'],expected_revision=p['revision'],scene_id='wrong',start_frame=90,end_frame=180,asset_id='SE',source_in=0,labels=[{'primary':'SE','x':.5,'y':.1,'start':.1,'end':2.8}],reason='已确认后半句介绍SE')

def test_only_requested_picture_changes_and_audio_samples_are_identical(project,tmp_path):
    p=project;before=copy.deepcopy(p);q,r=sr.prepare(p,arguments(p))
    assert p==before and q['captions']==p['captions'] and q['audio_ranges']==p['audio_ranges']
    assert [(s['asset_id'],s['frames']) for s in q['scenes']]==[('Q2',90),('SE',90)]
    assert q['scenes'][0]['labels'][0]['end']==3 and q['scenes'][1]['labels'][0]['primary']=='SE'
    cue=q['sound_design']['cues'][0];assert cue['scene_id']==q['scenes'][1]['id'] and cue['offset']==.25
    assert sd.current_design(q) and not r['audio_changed']
    a=tmp_path/'before';b=tmp_path/'after';a.mkdir();b.mkdir()
    x,_=sf.read(render.audio_mix(p,Task(),a));y,_=sf.read(render.audio_mix(q,Task(),b))
    np.testing.assert_array_equal(x,y)

@pytest.mark.parametrize('change',['outside','flash','locked','protected','privacy','listening','stale_sound','log','missing_asset','source_time','bad_label','production'])
def test_invalid_repairs_do_not_modify_project(project,change):
    p=project;args=arguments(p)
    if change=='outside':args['end_frame']=181
    elif change=='flash':args['start_frame']=2
    elif change=='locked':p['scenes'][0]['locked']=True
    elif change=='protected':p['visual_protection']={'wrong':{}}
    elif change=='privacy':p['scenes'][0]['redactions']={'regions':[{}]}
    elif change=='listening':p['listening']=[{'start':3,'end':6}]
    elif change=='stale_sound':p['sound_design']['timeline_signature']='stale'
    elif change=='log':p['assets'][1]['log_profile']='dlog2'
    elif change=='missing_asset':args['asset_id']='absent'
    elif change=='source_time':args['source_in']=3
    elif change=='bad_label':args['labels'][0]['end']=99
    else:p['production']={'origin':'workbench'}
    before=copy.deepcopy(p)
    with pytest.raises((ValueError,KeyError)):sr.prepare(p,args)
    assert p==before

def test_api_dry_run_commit_stale_revision_and_scope(project):
    args=arguments(project);r=agent_api.execute('shot_replace_range',args,None)
    assert r['dry_run'] and core.get_project(project['id'])==project
    saved=agent_api.execute('shot_replace_range',dict(args,dry_run=False),None);assert saved['revision']==1
    with pytest.raises(ValueError,match='版本冲突'):sr.replace(args)
    assert 'shot_replace_range' in {t['function']['name'] for t in agent_runner.tool_defs('full')}
    for scope in ('inspect','labels','audio','color'):
        assert 'shot_replace_range' not in {t['function']['name'] for t in agent_runner.tool_defs(scope)}


def test_cross_profile_repair_requires_explicit_target_grade_and_preserves_sound(project,tmp_path):
    args=arguments(project);project['assets'][0]['log_profile']='unknown';project['assets'][1]['log_profile']='rec709'
    with pytest.raises(ValueError,match='grade'):sr.prepare(project,args)
    args['grade']={'profile':'neutral','rgb_gains':[1,1,1],'midtone_delta':0,'saturation':1,'brightness':.02,'stabilization':'none'}
    q,result=sr.prepare(project,args)
    assert result['color_handling']=='explicit_target_grade' and q['scenes'][1]['finishing_grade']==args['grade']
    assert q['scenes'][1]['exposure']==pytest.approx(.1) and not q['scenes'][1]['stabilize']
    assert sd.current_design(q) and q['captions']==project['captions']
    project['assets'][1]['log_profile']='dlog2';project['assets'][1]['lut']=''
    with pytest.raises(ValueError,match='LUT'):sr.prepare(project,args)


@pytest.mark.parametrize('lut',['','missing.cube'])
def test_same_log_profile_cannot_bypass_target_lut_by_omitting_grade(project,lut):
    for asset in project['assets']:asset['log_profile']='dlog2'
    project['assets'][1]['lut']=lut
    before=copy.deepcopy(project)
    with pytest.raises(ValueError,match='LUT'):sr.prepare(project,arguments(project))
    assert project==before
