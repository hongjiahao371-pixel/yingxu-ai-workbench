import copy,json
from pathlib import Path
import numpy as np
import pytest
from backend import core,intelligence as ai,reference,reference_deep as deep,reference_audio as audio
from test_workbench import Dummy,client

@pytest.fixture
def deep_case(tmp_path,monkeypatch):
    ref=tmp_path/'ref.mp4';ref.write_bytes(b'reference')
    p=core.create_project('分批验证',reference=str(ref));p['reference_profile']={'old':True};core.save_project(p)
    measured={'fingerprint':core.fingerprint(ref),'path':str(ref),'duration':14,'fps':30,'decoded_frames':420,'shot_median_seconds':2,'metrics_path':'m.csv','shots':[{'start':2*i,'end':2*i+2} for i in range(7)]}
    monkeypatch.setattr(deep,'scan_video',lambda *a,**k:measured)
    monkeypatch.setattr(deep,'run_ffmpeg_frame',lambda *a:np.zeros((270,480,3),np.uint8))
    calls=[]
    def answer(messages,*a,**k):
        calls.append(k)
        if k.get('vision'):
            rows=json.loads(messages[1]['content'][0]['text'])['shots']
            return {'shots':[{'shot_id':s['shot_id'],'description':'画面观察','visual_type':'screen','evidence_times':s['times']} for s in rows]}
        return {'summary':'分镜总结','observations':[],'recommendations':{'target_shot_seconds':3,'title_density':.4,'title_animation':'wipe','accent':'#FFCC00'}}
    monkeypatch.setattr(ai,'ask',answer)
    return p,calls,answer

def test_resume_budget_and_complete_cache_without_paid_requests(deep_case):
    p,calls,_=deep_case
    first=deep.review_reference(p['id'],Dummy(),1)
    q=core.get_project(p['id']);assert first['partial'] and len(calls)==1
    assert q['reference_review']['reviewed_shots']==6 and q['reference_profile']=={'old':True}
    second=deep.review_reference(p['id'],Dummy(),1)
    assert second['pending_synthesis'] and len(calls)==2
    third=deep.review_reference(p['id'],Dummy(),1)
    assert not third['partial'] and len(calls)==3
    q=core.get_project(p['id']);assert q['reference_review']['complete'] and q['reference_profile']['visual_frames']==28
    assert deep.review_reference(p['id'],Dummy(),1)['cached'] and len(calls)==3
    q=reference.apply_reference(p['id']);assert reference.style_settings(q)
    q['reference_profile']['profile_id']='new-profile';assert reference.style_settings(q)=={}

def test_invalid_batch_preserves_prior_cache_and_profile(deep_case,monkeypatch):
    p,calls,good=deep_case;deep.review_reference(p['id'],Dummy(),1)
    monkeypatch.setattr(ai,'ask',lambda *a,**k:{'shots':[]})
    with pytest.raises(ValueError):deep.review_reference(p['id'],Dummy(),2)
    q=core.get_project(p['id']);assert q['reference_profile']=={'old':True} and q['reference_review']['reviewed_shots']==6
    monkeypatch.setattr(ai,'ask',good)
    deep.review_reference(p['id'],Dummy(),2);assert len(calls)==3

@pytest.mark.parametrize('rows',[
    [{'shot_id':1,'description':'x','evidence_times':[.1]},{'shot_id':1,'description':'x','evidence_times':[.1]}],
    [{'shot_id':1,'description':'x','evidence_times':[9]},{'shot_id':2,'description':'x','evidence_times':[1.1]}],
    [{'shot_id':1,'description':'x','evidence_times':[.1]}],
])
def test_invalid_evidence_rejected(rows):
    with pytest.raises(ValueError):deep.validate_batch({'shots':rows},[1,2],[{'shot_id':1,'times':[.1]},{'shot_id':2,'times':[1.1]}])

def test_review_media_and_changed_provider_or_source(deep_case,monkeypatch):
    p,_,_=deep_case;deep.review_reference(p['id'],Dummy(),1);q=core.get_project(p['id']);r=q['reference_review']
    assert deep.valid_review(q)
    url=f"/api/projects/{p['id']}/reference/review/sheet/0"
    assert client.get(url,params={'fp':r['fingerprint']}).status_code==200
    assert client.get(url,params={'fp':'wrong'}).status_code==404
    monkeypatch.setattr(deep,'_provider_sig',lambda:'changed');assert not deep.valid_review(q)
    assert client.get(url).status_code==404

def test_audio_silence_short_and_global_peak():
    for n in [0,10,audio.SR*2]:
        r=audio.audio_features(np.zeros(n));assert r['tempo']['bpm'] is None and not r['accents']
        assert all(np.isfinite(v) for v in r['metrics'].values())
    x=np.zeros(audio.SR*2);x[-2400:]=1
    r=audio.audio_features(x);assert r['metrics']['peak_db']==0
    assert r['metrics']['clipped_fraction']==.05 and abs(r['metrics']['rms_db']+13.01)<.02

def test_audio_known_beat_and_stream_matches_array():
    x=np.zeros(audio.SR*20)
    rng=np.random.default_rng(1);click=rng.normal(size=900)*np.exp(-np.arange(900)/150)*.3
    for i in range(0,len(x)-900,audio.SR//2):x[i:i+900]=click
    r=audio.audio_features(x);assert abs(r['tempo']['bpm']-120)<2 and len(r['accents'])>20
    streamed=audio._analyse_blocks((x[i:i+12000] for i in range(0,len(x),12000)))
    assert r==streamed

def test_audio_no_track_cache_staleness_and_cancellation(deep_case,monkeypatch):
    p,_,_=deep_case;calls=[]
    def probe(*a):calls.append(1);return {'has_audio':False}
    monkeypatch.setattr(audio,'probe',probe)
    r=audio.analyse_audio(p['id'],Dummy());assert r['profile']['status']=='no_audio'
    assert audio.current_audio(core.get_project(p['id']))
    assert audio.analyse_audio(p['id'],Dummy())['cached'] and len(calls)==1
    assert client.get(f"/api/projects/{p['id']}/reference/audio").status_code==404
    old=copy.deepcopy(core.get_project(p['id'])['reference_audio'])
    Path(p['reference']).write_bytes(b'changed-reference')
    assert audio.current_audio(core.get_project(p['id'])) is None
    class Stop(Dummy):
        def check(self):raise core.Cancelled()
    with pytest.raises(core.Cancelled):audio.analyse_audio(p['id'],Stop())
    assert core.get_project(p['id'])['reference_audio']==old
