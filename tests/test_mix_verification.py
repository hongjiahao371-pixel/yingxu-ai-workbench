import copy,json
import numpy as np
import pytest,soundfile as sf
from backend import core,mix_verification as mv,voice_ducking as vd,render,agent_finish_checks as fc,production
from test_sound_tools import p,plan,call
from test_workbench import Dummy


def render_pair(p,tmp_path):
    call('sound_plan',plan(p));q=core.get_project(p['id'])
    before=tmp_path/'before';before.mkdir();render.audio_mix(q,Dummy(),before)
    old=copy.deepcopy(q['sound_design'])
    args={'project_id':q['id'],'expected_revision':q['revision'],'action':'set_ducking','cues':[],'ducking':'voice_priority'}
    assert call('sound_plan',{**args,'dry_run':True})['can_apply']
    assert core.get_project(q['id'])==q
    call('sound_plan',args);q=core.get_project(p['id'])
    assert q['sound_design']['music']==old['music'] and q['sound_design']['cues']==old['cues']
    after=tmp_path/'after';after.mkdir();render.audio_mix(q,Dummy(),after)
    return q,before,after


def test_actual_mix_ducking_preserves_other_stems_and_listening(p,tmp_path):
    q,before,after=render_pair(p,tmp_path)
    a=mv.measure(q,before,Dummy());b=mv.measure(q,after,Dummy())
    assert any(x['kind']=='music_masking_candidate' for x in a['issues'])
    assert not any(x['kind']=='music_masking_candidate' for x in b['issues'])
    for role in ('voice','sfx','listening'):
        a_samples,a_sr=sf.read(before/f'stem_{role}.wav',dtype='float32')
        b_samples,b_sr=sf.read(after/f'stem_{role}.wav',dtype='float32')
        assert a_sr==b_sr and np.array_equal(a_samples,b_samples)
    x,sr=sf.read(before/'mix.wav');y,_=sf.read(after/'mix.wav')
    assert np.array_equal(x[3*sr:13*sr],y[3*sr:13*sr])
    assert b['listening'][0]['other_stems_silent']
    assert not b['quality_accepted'] and not b['full_audio_review']
    # A real single-sample spill inside a test must be caught, even off-bin.
    s,_=sf.read(after/'stem_sfx.wav');s[3*sr+17]=.01;sf.write(after/'stem_sfx.wav',s,sr,subtype='FLOAT')
    assert any(x['kind']=='listening_contamination' for x in mv.measure(q,after,Dummy())['issues'])


def test_ducking_restore_legacy_and_invalid_edit_atomic(p,tmp_path):
    q,before,after=render_pair(p,tmp_path)
    args={'project_id':q['id'],'expected_revision':q['revision'],'action':'set_ducking','cues':[],'ducking':'legacy'}
    with pytest.raises(ValueError):call('sound_plan',{**args,'music':{'mode':'none'}})
    assert core.get_project(q['id'])==q
    call('sound_plan',{k:v for k,v in args.items() if k not in ('ducking','action')}|{'action':'suspend'})
    q=core.get_project(q['id']);call('sound_plan',{'project_id':q['id'],'expected_revision':q['revision'],'action':'restore','cues':[]})
    q=core.get_project(q['id']);assert q['sound_design']['ducking']=='voice_priority'
    call('sound_plan',{**args,'expected_revision':q['revision']});q=core.get_project(q['id'])
    restored=tmp_path/'restored';restored.mkdir();render.audio_mix(q,Dummy(),restored)
    assert (restored/'mix.wav').read_bytes()==(before/'mix.wav').read_bytes()


def test_measure_stereo_energy_and_format_rejection(p,tmp_path):
    folder=tmp_path/'stems';folder.mkdir();n=16*8000
    x=np.full((n,2),.1);x[:,1]=-.1
    for role in mv.ROLES+('mix',):sf.write(folder/('mix.wav' if role=='mix' else f'stem_{role}.wav'),x,8000,subtype='FLOAT')
    _,info=mv.bins(folder/'stem_voice.wav');assert info['rms_dbfs']==-20
    assert any(x['kind']=='music_masking_candidate' for x in mv.measure(p,folder,Dummy())['issues'])
    sf.write(folder/'stem_voice.wav',x[:-1],8000,subtype='FLOAT')
    with pytest.raises(ValueError,match='长度不一致'):mv.measure(p,folder,Dummy())
    (folder/'stem_voice.wav').unlink()
    with pytest.raises(ValueError,match='缺少'):mv.measure(p,folder,Dummy())


def test_binding_cache_paging_and_changed_files(p,tmp_path,monkeypatch):
    q,before,after=render_pair(p,tmp_path)
    q['production']={'origin':'workbench','source':str(after),'plan_digest':'test','plan':{'audio':str(after/'mix.wav')}}
    core.save_project(q);monkeypatch.setattr(production,'status',lambda *a,**k:{'ready':True})
    assert not mv.read({'project_id':q['id']})['available']
    result=mv.verify(q['id'],Dummy());assert result['current'] and not result['cached']
    assert mv.verify(q['id'],Dummy())['cached']
    r=mv.read({'project_id':q['id'],'limit':1});run={}
    fc.remember(run,'sound_read',{'section':'mix_checks'},r,q)
    assert 'mix' in run['diagnostic_reads']
    groups=fc.catalog(q,{});g=next(x for x in groups if x['key']=='mix')
    assert g['ready'] and g['binding']==run['diagnostic_reads']['mix']['binding']
    # Content change at the actual output invalidates evidence without a project edit.
    x,sr=sf.read(after/'mix.wav');x[:100]=.5;sf.write(after/'mix.wav',x,sr,subtype='PCM_24')
    assert not mv.read({'project_id':q['id']})['current']
    q['audio_mode']='mixed';core.save_project(q)
    assert not mv.read({'project_id':q['id']})['available']


def test_envelope_has_no_boost_or_sample_steps_and_rejects_nan():
    sr=8000;t=np.arange(sr*4)/sr
    voice=np.column_stack([.01*np.sin(700*t)]*2);music=np.ones_like(voice)*.2
    voice[sr:2*sr]=0
    gain=vd.envelope(voice,music,sr)
    assert gain.min()>0 and gain.max()<=1 and np.max(abs(np.diff(gain[:,0])))<.001
    voice[0,0]=np.nan
    with pytest.raises(ValueError):vd.envelope(voice,music,sr)


def test_full_export_postflight_checks_actual_stems_and_propagates_failure(p,monkeypatch):
    import threading
    from backend import agent_runner as ar
    p['production']={'origin':'workbench'};core.save_project(p)
    r={'project_id':p['id']};called=[]
    monkeypatch.setattr(ar,'log',lambda *a,**kw:None)
    def job(r,name,args,runner,stop):
        called.append(args['kind'])
        return {'status':'done','result':{'kind':args['kind']}}
    monkeypatch.setattr(ar,'wait_local_job',job)
    monkeypatch.setattr(ar.agent_api,'execute',lambda *a,**k:{'file_verified':True,'blockers':[]})
    out=ar.check_full_export(r,{'id':'export'},None,threading.Event())
    assert called==['export_scan','mix_check'] and out['mix']['kind']=='mix_check'
    def failed(r,name,args,runner,stop):
        return {'status':'error','message':'missing actual stems'} if args['kind']=='mix_check' else {'status':'done','result':{}}
    monkeypatch.setattr(ar,'wait_local_job',failed)
    assert ar.check_full_export(r,{'id':'export'},None,threading.Event())['status']=='error'
    p['audio_mode']='mixed';core.save_project(p)
    assert ar.check_full_export(r,{'id':'export'},None,threading.Event())['mix'] is None


def test_current_mix_cannot_be_recorded_as_hearing_acceptance(p):
    from backend import diagnostic_review as dr
    assert dr.requires_original_audio('mix',{'kind':'music_masking_candidate'})
    r={};fc.remember(r,'sound_read',{'section':'mix_checks'},
        {'current':False,'binding':'old','created':'old','items':[]},p)
    assert not r
