import copy,json,base64
from pathlib import Path
import numpy as np
import pytest,soundfile as sf
from PIL import Image
from fastapi.testclient import TestClient
from backend import core,media,narration,render,agent_api
from backend.server import app
from backend.intelligence import make_scene

client=TestClient(app,headers={'X-Workbench':'1'})
class Task:
    id='narration-test';process=None
    def check(self):pass
    def update(self,*args):pass

@pytest.fixture
def voice(tmp_path):
    t=np.arange(5*48000)/48000
    wave=(.1*np.sin(2*np.pi*np.where(t<1,220,np.where(t<3,440,880))*t)).astype('float32')
    source=tmp_path/'original.wav';sf.write(source,wave,48000,subtype='FLOAT')
    rt=np.arange(12*48000)/48000;recording=tmp_path/'recording.wav';sf.write(recording,.05*np.sin(2*np.pi*1100*rt),48000,subtype='FLOAT')
    image=tmp_path/'product.png';Image.new('RGB',(640,360),(120,130,140)).save(image)
    p=core.create_project('精剪测试',width=640,height=360,narration=str(source),audio_ranges=[[0,5]],voice_duration=5,auto_sfx=False)
    p['assets']=[{'id':'recording','kind':'audio','path':str(recording),'duration':12},
                 {'id':'photo','kind':'image','path':str(image),'duration':0,'name':'product'}]
    caps=[{'start':.05,'end':.9,'text':'第一组看到MR4BT，重录'},
          {'start':1.1,'end':2.9,'text':'第一组先看到MR4和MR4BT','words':[{'start':1.1,'end':2.4,'text':'第一组先看到MR4和MR4'}, {'start':2.4,'end':2.9,'text':'BT'}]},
          {'start':3.1,'end':4.9,'text':'接下来是连接方式的升级'}]
    p['captions']=copy.deepcopy(caps);p['source_transcript']=narration.source_record(source,caps);core.save_project(p)
    return p,wave

def args(p,**extra):
    return {'project_id':p['id'],'expected_revision':p['revision'],
            'takes':[{'take_id':'correct','sentence_id':'group1','source_start':1,'source_end':3,'gap_after':.1},
                     {'take_id':'next','sentence_id':'connect','source_start':3,'source_end':5,'gap_after':.1}],
            'inserts':[{'after_take_id':'correct','asset_id':'recording','source_in':1,'product':'MR4BT'}],**extra}

def test_dry_run_maps_all_clocks_without_mutation(voice):
    p,_=voice;result=narration.save_plan(args(p,dry_run=True));plan=result['plan']
    assert core.get_project(p['id'])['revision']==0
    assert plan['mapping'][1]['start']==pytest.approx(12.1)
    assert plan['listening'][0]['end']-plan['listening'][0]['start']==10
    assert plan['captions'][1]['start']==pytest.approx(12.2)
    assert plan['captions'][0]['words'][-1]['end']==pytest.approx(1.9)
    assert plan['total_frames']==426

def test_listening_at_end_aligns_to_frames_without_cutting_voice(voice):
    from backend import storyboard
    p,_=voice;a=args(p);a['takes']=a['takes'][:1];a['takes'][0]['gap_after']=.117
    plan=narration.build_plan(p,a);test=plan['listening'][0]
    assert plan['mapping'][0]['end']==2 and test['start']>=2.117
    assert test['start']*30==pytest.approx(round(test['start']*30))
    assert test['end']-test['start']==10 and plan['total_frames']==round(test['end']*30)
    p.update(captions=plan['captions'],listening=plan['listening'],voice_duration=plan['duration'])
    rows=storyboard.units(p);assert rows[-1]['kind']=='listening' and rows[-1]['frames']==300

def test_repeat_overlap_and_bt_tail_are_blocked(voice):
    p,_=voice
    for mutate,match in [
      (lambda a:a['takes'][1].update(sentence_id='group1'),'多遍'),
      (lambda a:a['takes'][1].update(source_start=2.95),'重叠'),
      (lambda a:a['takes'][0].update(source_end=2.7),'字音'),
      (lambda a:a['inserts'][0].update(source_in=3),'不足'),
      (lambda a:a['inserts'][0].update(after_take_id='missing'),'位置')]:
        a=args(p);mutate(a)
        with pytest.raises(ValueError,match=match):narration.save_plan(a)
    assert core.get_project(p['id'])['revision']==0

def test_missing_alignment_requires_explicit_caption(voice):
    p,_=voice;p['source_transcript']['captions']=[];core.save_project(p)
    with pytest.raises(ValueError,match='字幕'):narration.save_plan(args(p))
    a=args(p);a['takes'][0]['text']='已核对的第一句';a['takes'][1]['text']='第二句'
    result=narration.save_plan(a);assert len(result['plan']['warnings'])==4

def test_source_change_and_revision_conflict_stop_compile(voice):
    p,_=voice;r=narration.save_plan(args(p));q=core.get_project(p['id'])
    with pytest.raises(ValueError,match='版本'):narration.compile_voice(p['id'],Task(),0)
    q['source_transcript']['captions'][0]['text']='改过的识别结果';core.save_project(q)
    with pytest.raises(ValueError,match='发生变化'):narration.compile_voice(p['id'],Task(),r['revision'])
    assert not core.get_project(p['id']).get('voice_compilation')

def test_existing_timeline_requires_scope_and_preserves_version(voice):
    p,_=voice;p['scenes']=[make_scene({'frames':150,'text':''},'photo')];core.save_project(p)
    with pytest.raises(ValueError,match='reset_timeline'):narration.save_plan(args(p))
    r=narration.save_plan(args(p,reset_timeline=True));narration.compile_voice(p['id'],Task(),r['revision'])
    q=core.get_project(p['id']);assert q['scenes']==[]
    agent_api.execute('project_restore',{'project_id':p['id'],'expected_revision':q['revision'],'version_id':q['versions'][-1]['id']},None)
    restored=core.get_project(p['id']);assert restored['scenes']==p['scenes'] and not restored.get('voice_compilation')

def test_actual_audio_retains_selected_samples_and_inserts_silence(voice,tmp_path):
    p,raw=voice;r=narration.save_plan(args(p));result=narration.compile_voice(p['id'],Task(),r['revision']);q=core.get_project(p['id'])
    x,sr=sf.read(q['voice_compilation']['path'],dtype='float32',always_2d=True)
    assert sr==48000 and len(x)==14.2*48000
    np.testing.assert_array_equal(x[:96000,0],raw[48000:144000])
    np.testing.assert_array_equal(x[round(12.1*sr):round(14.1*sr),0],raw[144000:])
    assert not np.any(x[round(2.1*sr):round(12.1*sr)])
    assert np.array_equal(x[:,0],x[:,1])
    assert not narration.compilation_issues(q)
    q['scenes']=[make_scene({'frames':426,'text':''},'photo')];core.save_project(q)
    folder=tmp_path/'mix';folder.mkdir();render.audio_mix(q,Task(),folder)
    stem,_=sf.read(folder/'stem_voice.wav');assert not np.any(stem[round(2.1*sr):round(12.1*sr)])
    full,_=sf.read(folder/'mix.wav');record,_=sf.read(p['assets'][0]['path'])
    np.testing.assert_allclose(full[round(2.1*sr)+144:round(12.1*sr)-144,0],record[sr+144:11*sr-144],atol=2e-7)
    assert result['retained_takes']==2 and q['narration']==p['narration']
    # Edits to labels do not invalidate the audio; edits to its placement do.
    q['scenes'][0]['title']='图形修改';assert not narration.compilation_issues(q)
    q['listening'][0]['start']+=.1;assert narration.compilation_issues(q)

def test_real_export_and_agent_audio_tool(voice,monkeypatch):
    p,_=voice;a=args(p);a['inserts']=[];r=narration.save_plan(a);narration.compile_voice(p['id'],Task(),r['revision'])
    q=core.get_project(p['id']);q['scenes']=[make_scene({'frames':q['voice_compilation']['total_frames'],'text':''},'photo')];core.save_project(q)
    monkeypatch.setattr(render,'ENCODERS','libx264');entry=render.render_project(p['id'],Task())
    assert media.probe(entry['path'])['duration']==pytest.approx(4.2,abs=.04)
    response=client.post('/api/agent/call',json={'name':'narration_audition','arguments':{'project_id':p['id'],'source':'compiled','start':1.8,'seconds':.6}})
    assert response.status_code==200
    audio=response.json()['audio'];assert audio['mimeType']=='audio/mpeg' and len(base64.b64decode(audio['data']))>1000
    stale=client.get(f'/api/projects/{p["id"]}/narration/compiled?build=wrong');assert stale.status_code==400

def test_source_transcript_via_agent_and_schema(voice):
    p,_=voice
    a={'project_id':p['id'],'expected_revision':0,'scope':'full','operations':[{'op':'set_project','patch':{'source_captions':[{'start':0,'end':1,'text':'正确的原始字幕'}]}}]}
    r=client.post('/api/agent/call',json={'name':'project_edit','arguments':a});assert r.status_code==200,r.text
    assert narration.read({'project_id':p['id'],'section':'transcript'})['items'][0]['text']=='正确的原始字幕'
    r=client.post('/api/agent/call',json={'name':'narration_plan','arguments':{'project_id':p['id'],'expected_revision':1,'takes':[]}})
    assert r.status_code==400
