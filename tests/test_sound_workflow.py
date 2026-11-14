import copy,json
from pathlib import Path
import numpy as np
import soundfile as sf
import pytest
from backend import core,audio_semantics as sem,sound_design as design,intelligence as ai
from test_workbench import Dummy,client

def test_clap_slaney_preprocessing_and_repeatpad():
    # Analytic filter reference points: Slaney scale is linear below 1k, log above.
    assert sem.MEL.shape==(64,513)
    assert np.all(sem.features(np.zeros(480000))==-100)
    x=np.sin(np.arange(48000)*2*np.pi*1000/48000)*.1
    a=sem.features(x);b=sem.features(np.tile(x,10))
    assert a.shape==(1,1,1001,64) and np.allclose(a,b)
    # Golden values from Transformers' independent Clap Slaney frontend.
    assert np.allclose(a[0,0,500,[0,10,16,17,18,32,63]],[-82.7912369,-52.4749146,8.8292198,9.2910357,-.11246418,-86.7691269,-100],atol=1e-4)
    with pytest.raises(ValueError):sem.features(np.array([np.nan]))

@pytest.fixture
def semantic_project(tmp_path,monkeypatch):
    path=tmp_path/'ref.mp4';path.write_bytes(b'ref')
    p=core.create_project('声音验证',reference=str(path));fp=core.fingerprint(path)
    folder=core.project_dir(p['id'])/'reference_semantics'/fp;folder.mkdir(parents=True)
    sf.write(folder/'stereo_mix.wav',np.ones((48000*23,2),np.float32)*.02,48000,subtype='FLOAT')
    monkeypatch.setattr(sem,'engine_signature',lambda:'fixture-engine')
    monkeypatch.setattr(sem,'engine_status',lambda:{'ready':True})
    monkeypatch.setattr(sem,'probe',lambda *a:{'has_audio':True})
    calls=[]
    class Engine:
        def classify(self,samples):
            calls.append(len(samples));return {'genres':[{'id':'jazz','label':'爵士','score':.3}],'events':[{'id':'music-only','label':'音乐','score':.4}]}
    monkeypatch.setattr(sem,'ClapEngine',Engine)
    return p,calls

def test_local_resume_preserves_seconds_and_full_tail(semantic_project):
    p,calls=semantic_project
    for i in range(3):
        r=sem.analyse_semantics(p['id'],Dummy(),1);assert r['analysed']==1
        q=core.get_project(p['id'])['reference_sound'];assert q['analysed_segments']==i+1 and q['total_segments']==3
    assert q['complete'] and [(s['start'],s['end']) for s in q['segments']]==[(0,10),(10,20),(20,23)]
    assert calls==[480000,480000,144000]
    assert sem.analyse_semantics(p['id'],Dummy(),1)['cached'] and len(calls)==3
    assert sem.current_semantics(core.get_project(p['id']))
    Path(p['reference']).write_bytes(b'changed');assert sem.current_semantics(core.get_project(p['id'])) is None

def test_local_cancellation_and_no_audio(semantic_project,monkeypatch):
    p,calls=semantic_project;sem.analyse_semantics(p['id'],Dummy(),1)
    old=copy.deepcopy(core.get_project(p['id'])['reference_sound'])
    class Stop(Dummy):
        def check(self):raise core.Cancelled()
    with pytest.raises(core.Cancelled):sem.analyse_semantics(p['id'],Stop(),1)
    assert core.get_project(p['id'])['reference_sound']==old
    monkeypatch.setattr(sem,'probe',lambda *a:{'has_audio':False})
    monkeypatch.setattr(sem,'engine_status',lambda:{'ready':False})
    sem.analyse_semantics(p['id'],Dummy(),1)
    assert sem.current_semantics(core.get_project(p['id']))['status']=='no_audio'

@pytest.fixture
def sound_project(tmp_path,monkeypatch):
    path=tmp_path/'voice.wav';sf.write(path,np.zeros(48000*6),48000)
    p=core.create_project('音效验证',narration=str(path),voice_duration=6)
    p['scenes']=[{'id':'a','frames':90,'title':'接口','text':'这里','asset_id':'x','source_in':0},{'id':'b','frames':90,'title':'','text':'那里','asset_id':'x','source_in':3}]
    p['reference_sound']={'complete':True,'status':'ready','fingerprint':'ref','engine_signature':'engine','version':'1','segments':[{'id':0,'start':0,'end':10,'rms_db':-20,'mix':{'genres':[],'events':[]}}]}
    monkeypatch.setattr(design,'current_semantics',lambda p:p.get('reference_sound'))
    core.save_project(p);return p

def cue(**kw):return {'scene_id':'a','offset':0.,'type':'click','gain_db':-18.,'reason':'动作','evidence_segments':[0],**kw}

@pytest.mark.parametrize('bad',[cue(offset=float('nan')),cue(offset=3.),cue(gain_db=0),cue(type='unknown'),cue(evidence_segments=[99])])
def test_invalid_sound_cues_rejected(sound_project,bad):
    with pytest.raises(ValueError):design.validate_cues([bad],sound_project)

def test_zero_start_sort_and_collision(sound_project):
    result=design.validate_cues([cue(scene_id='b'),cue()],sound_project)
    assert [c['scene_id'] for c in result]==['a','b']
    with pytest.raises(ValueError):design.validate_cues([cue(),cue(offset=.1)],sound_project)
    with pytest.raises(ValueError):design.validate_cues([cue()]*65,sound_project)

def test_draft_apply_cache_stale_and_no_original_track_change(sound_project,monkeypatch):
    p=sound_project;calls=[]
    def answer(*a,**k):
        context=json.loads(a[0][1]['content'])
        assert context['music_selected'] is False
        assert context['scenes'][1]['start_seconds']==3
        assert context['scenes'][1]['duration_seconds']==3
        assert context['scenes'][1]['max_offset_seconds']<3
        calls.append(1);return {'summary':'建议','music_direction':'轻配乐','search_terms':['light'],'mix_notes':['小声'],'cues':[cue()]}
    monkeypatch.setattr(ai,'ask',answer)
    design.generate_design(p['id'],Dummy());q=core.get_project(p['id'])
    assert q['revision']==0 and 'sound_design' not in q and q['narration']==p['narration'] and q['music']==''
    assert design.generate_design(p['id'],Dummy())['cached'] and len(calls)==1
    design.apply_design(p['id']);q=core.get_project(p['id'])
    assert q['revision']==1 and not q['auto_sfx'] and design.current_design(q)
    mix=design.add_cues(np.zeros((48000*6,2),np.float32),q)
    assert np.max(abs(mix[:4000]))>0 and not np.any(mix[4800:]) and np.array_equal(mix[:,0],mix[:,1])
    q['scenes'][0]['text']='新的口播';assert design.current_design(q) is None and design.current_draft(q) is None
    q=core.get_project(p['id']);q['reference_sound']['fingerprint']='new';assert design.current_design(q) is None
    q=core.get_project(p['id']);q['audio_mode']='mixed';core.save_project(q)
    with pytest.raises(ValueError):design.apply_design(p['id'])

def test_bad_model_output_does_not_replace_draft(sound_project,monkeypatch):
    p=sound_project;p['sound_design_draft']={'old':True};core.save_project(p)
    monkeypatch.setattr(ai,'ask',lambda *a,**k:{'summary':'missing-fields'})
    with pytest.raises(ValueError):design.generate_design(p['id'],Dummy())
    assert core.get_project(p['id'])['sound_design_draft']=={'old':True}

def test_synthetic_library_is_bounded_repeatable_and_playable():
    for kind in design.KINDS:
        x=design.synth_effect(kind)
        assert x.dtype==np.float32 and np.isfinite(x).all() and np.max(abs(x))<=.700001
        assert x[0]==0 and abs(x[-1])<1e-6 and .08<=len(x)/48000<=.55
        assert np.array_equal(x,design.synth_effect(kind))
        r=client.get(f'/api/sound-effects/{kind}.wav');assert r.status_code==200 and r.content[:4]==b'RIFF'
    assert client.get('/api/sound-effects/unknown.wav').status_code==404
