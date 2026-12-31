from copy import deepcopy
import pytest
from backend import core, cut_safety, agent_v2, agent_api, narration
from test_workbench import project, client


def lock(p,**keys):
    cut_safety.configure(p['id'],{'expected_revision':p['revision'],'locks':keys})
    return core.get_project(p['id'])


def test_settings_and_stale_change(project):
    url='/api/projects/'+project['id']+'/cut-settings'
    req={'expected_revision':0,'locks':{'format':True,'captions':True},
         'subtitle':{'fixed_baseline':True,'font_size':66,'highlight_words':['NAS'],'y':.887}}
    result=client.post(url,json=req)
    assert result.status_code==200 and result.json()['revision']==1
    assert client.post(url,json=req).status_code==400
    for invalid in [{'locks':{'format':0}}, {'subtitle':{'font_size':0}},
                    {'locks':{'unknown':True}}, {'script':'other'}]:
        assert client.post(url,json={'expected_revision':1,**invalid}).status_code==400
    p=core.get_project(project['id'])
    assert p['revision']==1 and p['caption_style']==req['subtitle']
    assert agent_v2.execute('project_inspect',{'project_id':p['id']},None)['cut_locks']==req['locks']
    with pytest.raises(ValueError,match='已锁定'):
        agent_v2.execute('caption_edit',{'project_id':p['id'],'expected_revision':1,'action':'clear','dry_run':True},None)
    with pytest.raises(ValueError,match='已锁定'):
        core.save_project(dict(p,width=1080))
    with pytest.raises(ValueError,match='定稿保护'):
        core.save_project(dict(p,cut_locks={}))
    q=lock(p,format=False)
    core.commit_change(q,dict(q,width=1080,height=1920),'画幅已手动解锁')
    assert core.get_project(q['id'])['cut_locks']=={'captions':True}


def test_restore_cannot_remove_locks_or_overwrite_script(project):
    pid=project['id']
    p=core.commit_change(project,dict(project,script='这是不改动的正文'),'录入')
    p=lock(p,script=True)
    restore='/api/projects/'+pid+'/restore/'
    assert client.post(restore+p['versions'][0]['id']).status_code==400
    assert core.get_project(pid)==p
    assert client.post(restore+p['versions'][1]['id']).status_code==200
    assert core.get_project(pid)['cut_locks']=={'script':True}


@pytest.mark.parametrize('mode',['narration','mixed','timeline'])
def test_dialogue_lock_keeps_audible_source_but_allows_silent_cutaways(project,mode):
    project['audio_mode']=mode
    project['scenes'][0]['audio_enabled']=True
    core.save_project(project)
    p=lock(project,dialogue=True)
    q=deepcopy(p)
    q['scenes'][1]['source_in']=2
    core.commit_change(p,q,'等长画面')
    q=core.get_project(p['id'])
    for change in ('duration','voice'):
        r=deepcopy(q)
        if change=='duration':
            r['scenes'][1]['frames']+=1
        elif mode=='mixed':
            r['mix_path']='other'
        elif mode=='narration':
            r['audio_ranges']=[[1,11]]
        else:
            r['scenes'][0]['source_in']+=1
        with pytest.raises(ValueError,match='已锁定'):
            core.commit_change(q,r,'拒绝')
        assert core.get_project(p['id'])==q


def test_inspection_is_read_only_and_supports_paging(project):
    project['script']='先讲摄像头如何安装\n接着打开设备管理\n最后查看云端的报告'
    project['captions']=[{'text':x,'start':2*i,'end':2*i+1.9} for i,x in enumerate(
        ['最后查看云端的报告','先讲摄像头如何安装','接着打开设备管理'])]
    core.save_project(project)
    pid=project['id']
    info=client.get('/api/projects/'+pid+'/cut-review?limit=1').json()
    assert info['issues'][0]['kind']=='order' and not info['audio_verified']
    page=agent_v2.execute('project_inspect',{'project_id':pid,'section':'cut_review','offset':1,'limit':1},None)
    assert page['total']==1 and not page['issues'] and core.get_project(pid)==project
    legacy=agent_api.execute('project_read',{'project_id':pid,'section':'cut_review'},None)
    assert legacy['items']==info['issues'] and legacy['next_offset'] is None


def test_lock_blocks_drafts_and_upload_before_creating_artifacts(project):
    p=lock(project,dialogue=True,captions=True)
    pid=p['id']
    with pytest.raises(ValueError,match='口播选段与原声已锁定'):
        narration.patch_plan(dict(project_id=pid,expected_revision=p['revision'],operations=[],dry_run=True))
    assert client.post('/api/projects/'+pid+'/upload?kind=captions',
           files={'file':('x.srt',b'bad')}).status_code==400
    assert not (core.project_dir(pid)/'uploads').exists() and core.get_project(pid)==p


def test_bad_caption_layout_cannot_partially_lock(project):
    project['captions'][0]['text']='测试字幕文本太长'*80
    core.save_project(project)
    with pytest.raises(ValueError,match='字幕'):
        cut_safety.configure(project['id'],{'expected_revision':0,'locks':{'format':True},
                             'subtitle':{'fixed_baseline':True,'font_size':120}})
    assert core.get_project(project['id'])==project


def test_audio_preflight_and_invalid_plan_never_partially_commit(project):
    pid=project['id']
    args={'project_id':pid,'expected_revision':0,'music_db':-17,'cues':[],'ducking':'voice_priority'}
    dry=agent_v2.execute('audio_edit',dict(args,dry_run=True),None)
    assert dry['can_apply'] and dry['revision']==0 and core.get_project(pid)==project
    with pytest.raises(ValueError):
        agent_v2.execute('audio_edit',dict(args,music_segments=[{'asset_id':'missing','start':1,'end':3}]),None)
    assert core.get_project(pid)==project
    result=agent_v2.execute('audio_edit',args,None)
    p=core.get_project(pid)
    assert result['revision']==1 and len(p['versions'])==1 and p['music_db']==-17
    assert p['sound_design']['ducking']=='voice_priority'


def test_adjust_ducking_keeps_bgm_sections_and_action_cues(project,tmp_path):
    import numpy as np
    import soundfile
    audio=tmp_path/'silent.wav'
    soundfile.write(audio,np.zeros(6*48000),48000)
    project['assets'].append(dict(id='audio',path=str(audio),kind='audio',name='test',duration=6))
    core.save_project(project)
    pid=project['id']
    portions=[dict(start=t,end=t+5,asset_id='audio',source_in=0,fade_out=.5) for t in (0,5)]
    cue=dict(scene_id=project['scenes'][0]['id'],offset=2,type='pop',gain_db=-12,reason='动作点')
    def edit(rev,**kwargs):
        return agent_v2.execute('audio_edit',dict(project_id=pid,expected_revision=rev,**kwargs),None)
    edit(0,cues=[cue],music_segments=portions)
    initial=core.get_project(pid)['sound_design']
    edit(1,ducking='voice_priority',music_db=-22)
    q=core.get_project(pid)
    assert q['sound_design']['music']==initial['music'] and q['sound_design']['cues']==initial['cues']
    edit(2,cues=[])
    later=core.get_project(pid)['sound_design']
    assert later['music']==initial['music'] and not later['cues'] and later['ducking']=='voice_priority'
