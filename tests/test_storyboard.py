import copy,json,time
from pathlib import Path
import numpy as np
import pytest,soundfile as sf
from PIL import Image
from fastapi.testclient import TestClient
from backend import core,storyboard as sb,agent_api,agent_runner as ar,narration,render,media
from backend.server import app,start_job
from backend.intelligence import make_scene

client=TestClient(app,headers={'X-Workbench':'1'})
class Task:
    process=None;id='storyboard-test'
    def check(self):pass
    def update(self,*args):pass

@pytest.fixture
def project(tmp_path):
    assets=[]
    for key,label in [('a','MR4 接口特写'),('b','MR4BT 桌面实拍')]:
        f=tmp_path/(key+'.png');Image.new('RGB',(640,360),(120,140,160)).save(f)
        assets.append({'id':key,'name':label,'description':label,'kind':'image','path':str(f),
            'duration':0,'tags':[label.split()[0]],'fingerprint':core.fingerprint(f)})
    p=core.create_project('镜头编排测试',width=640,height=360,voice_duration=6,auto_sfx=False,
        assets=assets,captions=[{'start':0,'end':3,'text':'先看 MR4 的连接接口'},{'start':3,'end':6,'text':'然后对比 MR4BT 桌面摆放'}])
    return p

def assignment(ident,asset='a',start=0):
    return {'unit_id':ident,'asset_id':asset,'source_in':start,'reason':'画面对应这句口播的设备与接口'}

def assign(p,rows=None,**extra):
    return sb.save_plan({'project_id':p['id'],'expected_revision':p['revision'],
        'assignments':rows if rows is not None else [assignment(u['id']) for u in sb.units(p)],**extra})

def apply(p,**extra):return sb.apply_plan({'project_id':p['id'],'expected_revision':p['revision'],**extra})

def test_units_and_candidate_ranking_are_readonly_and_honest(project):
    p=project;rows=sb.units(p);assert [u['frames'] for u in rows]==[90,90]
    before=copy.deepcopy(p);c=sb.read({'project_id':p['id'],'section':'candidates','unit_id':'u0002'})
    assert c['items'][0]['id']=='b' and c['items'][0]['visual_status']=='尚无视觉解读记录'
    assert c['items'][0]['match_basis']=='文字匹配候选'
    assert core.get_project(p['id'])==before
    p['captions']=[];core.save_project(p)
    assert sb.read({'project_id':p['id']})['total']==0
    with pytest.raises(ValueError,match='口播'):assign(p,[])

def test_partial_draft_dry_run_atomicity_and_resume(project):
    p=project
    result=assign(p,[assignment('u0001')],dry_run=True)
    assert result['assigned']==1 and not result['can_apply'] and 'storyboard' not in core.get_project(p['id'])
    assign(p,[assignment('u0001')]);q=core.get_project(p['id'])
    with pytest.raises(ValueError,match='版本冲突'):assign(p)
    with pytest.raises(ValueError):assign(q,[assignment('u0002'),assignment('bad')])
    assert core.get_project(p['id'])==q
    with pytest.raises(ValueError,match='未选择'):apply(q)
    result=assign(q,[assignment('u0002','b')]);assert result['can_apply']
    final=core.get_project(p['id']);assert len(final['storyboard']['assignments'])==2 and not final['scenes']

def test_exact_assembly_preserves_all_audio_and_restorable_old_timeline(project):
    p=project;p['scenes']=[make_scene({'frames':180,'text':'old'},'b')];p['audio_ranges']=[[10,16]];p['music_db']=-23;core.save_project(p)
    assign(p);q=core.get_project(p['id'])
    with pytest.raises(ValueError,match='replace_existing'):apply(q)
    result=apply(q,replace_existing=True,dry_run=True);assert result['frames']==180 and core.get_project(p['id'])==q
    result=apply(q,replace_existing=True);after=core.get_project(p['id'])
    assert sum(s['frames'] for s in after['scenes'])==180 and len(after['scenes'])==2
    for k in ('captions','narration','audio_ranges','music','music_db','auto_sfx'):assert after[k]==p[k]
    with pytest.raises(ValueError,match='已写入'):apply(after,replace_existing=True)
    agent_api.execute('project_restore',{'project_id':p['id'],'expected_revision':after['revision'],'version_id':after['versions'][-1]['id']},None)
    assert core.get_project(p['id'])['scenes']==p['scenes']

def test_source_caption_and_timeline_changes_invalidate_plan(project):
    p=project;assign(p);q=core.get_project(p['id']);q['captions'][0]['end']=2.9;core.save_project(q)
    assert sb.read({'project_id':p['id']})['stale']
    with pytest.raises(ValueError,match='过期'):assign(q)
    assign(q,[],reset=True);q=core.get_project(p['id']);q['scenes']=[make_scene({'frames':180,'text':''},'a')];core.save_project(q)
    assert sb.read({'project_id':p['id']})['timeline_changed']
    with pytest.raises(ValueError,match='时间线'):apply(q,replace_existing=True)

def test_changed_source_and_excluded_assets_cannot_silently_export(project):
    p=project;assign(p);q=core.get_project(p['id'])
    Image.new('RGB',(700,400),'red').save(q['assets'][0]['path'])
    assert not sb.read({'project_id':p['id']})['can_apply']
    with pytest.raises(ValueError,match='素材已变化'):apply(q)
    assert all(c['id']!='a' for c in sb.candidates(q,sb.units(q)[0]))
    q['assets'][1]['excluded']=True;core.save_project(q)
    with pytest.raises(ValueError,match='未排除'):assign(q,[assignment('u0001','b')])

def test_short_source_bad_inpoint_and_locked_scene_blocked(project):
    p=project;a=p['assets'][0];a.update(kind='video',duration=4,motion_start=2)
    core.save_project(p);u=sb.units(p)[0]
    assert sb.candidates(p,u)[0]['source_in']==1
    for start in (2,-1,float('nan'),True):
        with pytest.raises(ValueError):assign(p,[assignment('u0001',start=start)])
    with pytest.raises(ValueError) as failed:
        assign(p,[assignment('u0001','b'),assignment('u0002','a',start=2)])
    assert '镜头 u0002，素材 a' in str(failed.value)
    assert '需要 90 帧，剩余 60 帧' in str(failed.value)
    assert '本批分镜未保存' in str(failed.value)
    assert core.get_project(p['id'])==p
    assign(p,[assignment('u0001',start=1),assignment('u0002','b')]);q=core.get_project(p['id'])
    q['scenes']=[make_scene({'frames':180,'text':''},'b',locked=True)];core.save_project(q)
    with pytest.raises(ValueError):apply(q,replace_existing=True)

def test_actual_listening_window_is_not_split_and_video_sync_is_checked(project):
    p=project;p['voice_duration']=16;p['captions'][1].update(start=13,end=16)
    p['assets'][0].update(kind='video',duration=20)
    p['listening']=[{'start':3,'end':13,'asset_id':'a','source_in':2,'product':'MR4'}];core.save_project(p)
    rows=sb.units(p);listen=[u for u in rows if u['kind']=='listening']
    assert len(listen)==1 and listen[0]['frames']==300 and sum(u['frames'] for u in rows)==480
    assert sb.candidates(p,listen[0])[0]['source_in']==2
    with pytest.raises(ValueError,match='同步'):assign(p,[assignment(listen[0]['id'],start=3)])
    assign(p,[assignment(u['id'],start=2 if u['kind']=='listening' else 0) for u in rows])
    apply(core.get_project(p['id']));assert core.get_project(p['id'])['listening']==p['listening']

def test_model_observations_reused_only_for_identical_file(project):
    p=project;sb.record_observation(p['id'],'a',0,'看见 MR4 的背部接口','test-vision','test-run')
    info=sb.candidates(p,sb.units(p)[0])[0]
    assert info['observations'][0]['seconds']==0 and '抽帧' in info['visual_status']
    Image.new('RGB',(680,380),'blue').save(p['assets'][0]['path'])
    p['assets'][0]['fingerprint']=core.fingerprint(p['assets'][0]['path']);core.save_project(p)
    info=sb.asset_info(p,p['assets'][0],sb.observations(p));assert not info['observations']

def test_schema_and_agent_scope(project):
    p=project
    for scope in ('inspect','labels','color','audio'):
        names={x['function']['name'] for x in ar.tool_defs(scope)}
        assert 'storyboard_read' in names and 'storyboard_assign' not in names and 'storyboard_apply' not in names
    r=client.post('/api/agent/call',json={'name':'storyboard_assign','arguments':{'project_id':p['id'],'expected_revision':0,'assignments':[assignment('u0001')|{'path':'bad'}]}})
    assert r.status_code==400 and core.get_project(p['id'])['revision']==0

def test_continuous_agent_can_save_partial_then_apply_without_extra_paid_tasks(project,monkeypatch):
    p=project;counter=0
    monkeypatch.setattr(core,'provider_config',lambda:{'base_url':'https://example.invalid/v1','model':'test-model'})
    monkeypatch.setattr(core,'api_key',lambda:'')
    def model(*args):
        nonlocal counter
        counter+=1
        if counter<3:name='storyboard_assign';body={'expected_revision':counter-1,'assignments':[assignment(f'u{counter:04}') ]}
        elif counter==3:name='storyboard_apply';body={'expected_revision':2}
        else:return {'content':'已组装，待预览审核。'},{}
        return {'content':'','tool_calls':[{'id':str(counter),'type':'function','function':{'name':name,'arguments':json.dumps({'project_id':p['id'],**body})}}]},{}
    monkeypatch.setattr(ar,'request_model',model)
    r=ar.start(p['id'],{'instruction':'保存编排并组装','scope':'full','request_limit':4},start_job)
    end=time.time()+10
    while r['id'] in ar.ACTIVE and time.time()<end:time.sleep(.02)
    final=ar.read(r['id']);assert final['status']=='review' and final['requests']==4
    assert len(core.get_project(p['id'])['scenes'])==2

def test_real_voice_compile_to_shotlist_to_export(project,tmp_path,monkeypatch):
    p=project;t=np.arange(4*48000)/48000;voice=tmp_path/'voice.wav';sf.write(voice,.08*np.sin(2*np.pi*220*t),48000)
    recording=tmp_path/'recording.wav';sf.write(recording,.05*np.sin(2*np.pi*440*np.arange(12*48000)/48000),48000)
    p.update(narration=str(voice),voice_duration=4,audio_ranges=[[0,4]],captions=[{'start':.1,'end':1.9,'text':'第一句完整口播'},{'start':2.1,'end':3.9,'text':'第二句完整口播'}])
    p['assets'].append({'id':'rec','name':'试听实录','path':str(recording),'kind':'audio','duration':12})
    p['source_transcript']=narration.source_record(voice,p['captions']);core.save_project(p)
    r=narration.save_plan({'project_id':p['id'],'expected_revision':0,'takes':[{'take_id':'t1','sentence_id':'s1','source_start':0,'source_end':2},{'take_id':'t2','sentence_id':'s2','source_start':2,'source_end':4}],
        'inserts':[{'after_take_id':'t1','asset_id':'rec','source_in':1,'product':'MR4'}]})
    narration.compile_voice(p['id'],Task(),r['revision']);q=core.get_project(p['id']);voice_hash=core.fingerprint(q['voice_compilation']['path'])
    assign(q);q=core.get_project(p['id']);apply(q);after=core.get_project(p['id'])
    assert core.fingerprint(after['voice_compilation']['path'])==voice_hash
    assert after['listening']==q['listening'] and after['captions']==q['captions']
    monkeypatch.setattr(render,'ENCODERS','libx264');entry=render.render_project(p['id'],Task())
    assert Path(entry['path']).stat().st_size>1000
    assert media.probe(entry['path'])['duration']==pytest.approx(after['voice_duration'],abs=.04)
