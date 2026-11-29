import copy,hashlib,json
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest
import soundfile as sf
from backend import core,narration,media,agent_api,agent_runner
from backend import narration_signal as signal,narration_verification as verify

class Task:
    id='actual-signal'
    def update(self,*args):pass
    def check(self):pass

@pytest.fixture
def project(tmp_path,monkeypatch,request):
    end=getattr(request,'param',3);duration=end+1
    core.init();sr=48000;clock=np.arange(duration*sr)/sr
    tone=.1*np.sin(2*np.pi*1000*clock);tone[round(1.5*sr):2*sr]=0
    source=tmp_path/'opposite-phase.wav'
    sf.write(source,np.column_stack([tone,-tone]),sr,subtype='FLOAT')
    caps=[{'start':a,'end':b,'text':text,'words':[{'start':a,'end':b,'text':text}]}
          for a,b,text in [(1,1.3,'第一句'),(2,2.3,'第二句'),(2.7,3,'第三句')]]
    p=core.create_project('实际波形测量',narration=str(source),voice_duration=duration,script='第一句\n第二句\n第三句')
    p['source_transcript']=narration.source_record(source,caps);core.save_project(p)
    narration.save_plan({'project_id':p['id'],'expected_revision':0,'takes':[{'take_id':'one','sentence_id':'s1','source_start':1,'source_end':end}]})
    p=core.get_project(p['id']);narration.compile_voice(p['id'],Task(),p['revision']);p=core.get_project(p['id'])
    recognized=copy.deepcopy(p['captions'])
    monkeypatch.setattr(media,'recognize_file',lambda *args:(recognized,SimpleNamespace(duration=end-1)))
    verify.verify(p['id'],Task());return p

def read(p,**args):
    return agent_api.execute('narration_read',{'project_id':p['id'],'section':'verification_signal','take_id':'one',**args},None)

def test_actual_compiled_samples_distinguish_transcript_gap_from_low_level(project):
    p=project;before=copy.deepcopy(p);audio=Path(narration.audio_path(p));digest=hashlib.sha256(audio.read_bytes()).hexdigest()
    out=read(p)
    assert out['basis']=='actual_compiled_pcm' and out['measured_samples']==96000 and out['channels']==2
    assert out['levels']['peak_dbfs']==pytest.approx(-20,abs=.01)  # No stereo cancellation.
    assert out['levels']['quiet_seconds']==pytest.approx(.5,abs=.011)
    assert out['total']==2 and out['untranscribed_basis']=='word'
    mixed,active=out['items']
    assert (mixed['start'],mixed['end'],mixed['source_start'],mixed['source_end'])==pytest.approx((.3,1,1.3,2))
    assert mixed['quiet_seconds']==pytest.approx(.5,abs=.011) and mixed['seconds']==pytest.approx(.7)
    assert not mixed['all_rms_blocks_below_threshold'] and mixed['rms_above_threshold_seconds']==pytest.approx(.2,abs=.011)
    assert mixed['assessment']['safe_to_delete']=='not_determined'
    assert active['quiet_seconds']==0 and active['peak_dbfs']>-21
    assert not active['all_rms_blocks_below_threshold'] and active['assessment']['word_identity']=='not_determined'
    assert active['source_start']==pytest.approx(2.3)
    assert core.get_project(p['id'])==before and hashlib.sha256(audio.read_bytes()).hexdigest()==digest
    assert not any(k in out for k in ('approved','safe_to_cut','quality_accepted'))

def test_partial_window_and_pagination_keep_absolute_clocks(project):
    out=read(project,start=.2,seconds=1.6,offset=1,limit=1)
    assert out['window']=={'start':.2,'end':1.8,'source_start':1.2,'source_end':2.8}
    assert out['total']==2 and len(out['items'])==1 and out['next_offset'] is None
    assert out['items'][0]['start']==pytest.approx(1.3)
    assert read(project,limit=1)['next_offset']==1

@pytest.mark.parametrize('args',[{'take_id':'missing'},{'start':-.1},{'start':True},{'start':float('nan')},
    {'start':1.8,'seconds':.3},{'seconds':31},{'seconds':0},{'offset':-1},{'limit':101}])
def test_invalid_or_cross_take_window_never_changes_project(project,args):
    before=copy.deepcopy(project)
    with pytest.raises((ValueError,TypeError)):read(project,**args)
    assert core.get_project(project['id'])==before

def test_old_verification_never_becomes_new_signal_evidence(project,monkeypatch):
    q=copy.deepcopy(project);q['captions'][0]['text']='changed';core.save_project(q)
    monkeypatch.setattr(signal.sf,'SoundFile',lambda *a,**k:pytest.fail('Stale analysis must not read audio'))
    assert not read(q)['current']

def test_audio_replacement_invalidates_measurement(project):
    audio=narration.audio_path(project);sf.write(audio,np.zeros((96000,2)),48000,subtype='FLOAT')
    out=read(project)
    assert not out['available'] and not out['current']

def test_concurrent_edit_discards_measured_result(project,monkeypatch):
    original=signal.measure;done=[]
    def measure(*args):
        if not done:
            q=core.get_project(project['id']);q['captions'][0]['text']='changed during read';core.save_project(q);done.append(True)
        return original(*args)
    monkeypatch.setattr(signal,'measure',measure)
    with pytest.raises(ValueError,match='测量期间'):read(project)

def test_measure_includes_loud_partial_block_and_preserves_weak_sound():
    x=np.zeros((485,2),np.float32);x[-5:]=.5
    out=signal.measure(x,48000,10)
    assert out['peak_dbfs']==pytest.approx(-6.02) and out['quiet_seconds']==0
    assert not out['all_rms_blocks_below_threshold'] and out['rms_below_threshold_seconds']==pytest.approx(.01)
    weak=np.full((2400,2),.001,np.float32)
    measured=signal.measure(weak,48000,3)
    assert measured['rms_dbfs']==pytest.approx(-60) and measured['quiet_seconds']==pytest.approx(.05)
    assert measured['all_rms_blocks_below_threshold'] and measured['rms_above_threshold_seconds']==0
    assert measured['peak_dbfs']>-180  # Below threshold still contains signal.

def test_transcript_clock_union_does_not_invent_overlapping_gaps():
    transcript=[{'start':0,'end':3,'words':[{'start':2,'end':3},{'start':.1,'end':1},{'start':.5,'end':2.2}]}]
    assert signal.gaps(transcript,0,3)==([(0,.1)],'word')
    assert signal.gaps([{'start':.1,'end':2.9}],0,3)[1]=='cue'
    assert signal.gaps([],0,3)==([(0,3)],'none')

@pytest.mark.parametrize('project',[35],indirect=True)
def test_long_take_returns_next_window_instead_of_claiming_full_coverage(project):
    out=read(project)
    assert out['window']['end']==30 and out['measured_samples']==30*48000
    assert not out['covers_whole_take'] and out['take_window']['end']==34
    tail=agent_api.execute('narration_read',{'project_id':project['id'],**out['next_window']},None)
    assert tail['window']=={'start':30,'end':34,'source_start':31,'source_end':35}
    assert tail['next_window'] is None and not tail['covers_whole_take']

def test_inspect_agent_can_request_measurements_without_mutating_scope(project):
    tools=agent_runner.tool_defs('inspect')
    schema=next(t['function']['parameters'] for t in tools if t['function']['name']=='narration_read')
    assert 'verification_signal' in schema['properties']['section']['enum']
    assert not any(t['function']['name']=='narration_patch' for t in tools)
    detail=agent_api.execute('narration_read',{'project_id':project['id'],'section':'verification_takes','take_id':'one'},None)
    out=agent_api.execute('narration_read',{'project_id':project['id'],**detail['signal_query']},None)
    assert out['current'] and out['take_id']=='one'
