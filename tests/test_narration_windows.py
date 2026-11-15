import copy,json
from types import SimpleNamespace
import numpy as np,pytest,soundfile as sf
from backend import core,media,narration,narration_verification as verify,narration_windows as windows


class Task:
    id='window-verification-test'
    def update(self,*args):pass
    def check(self):pass


@pytest.fixture
def compiled(tmp_path,monkeypatch):
    core.init();path=tmp_path/'source.wav'
    # Three distinct sample payloads: recognizing one is not evidence for another.
    sf.write(path,np.concatenate([np.full(22*16000,x,np.float32) for x in (.1,.2,.3)]),16000,subtype='FLOAT')
    p=core.create_project('长口播复核',narration=str(path),voice_duration=66,script='甲内容\n乙内容\n丙内容')
    p['source_transcript']=narration.source_record(path,[{'start':i*22+.1,'end':(i+1)*22-.1,'text':f'{i}内容'} for i in range(3)])
    core.save_project(p)
    takes=[dict(take_id=x,sentence_id=x,source_start=i*22,source_end=(i+1)*22) for i,x in enumerate('abc')]
    narration.save_plan(dict(project_id=p['id'],expected_revision=p['revision'],takes=takes))
    p=core.get_project(p['id']);narration.compile_voice(p['id'],Task(),p['revision'])
    monkeypatch.setattr(media,'speech_backend',lambda:dict(model='large-v3',device='test',compute_type='test'))
    return core.get_project(p['id'])


def recognizer(monkeypatch):
    calls=[]
    def recognize(path,task):
        pcm,sr=sf.read(path,always_2d=True)
        calls.append((path,pcm.copy(),sr))
        text=str(round(float(pcm.mean()),2))
        return [dict(start=np.float64(.1),end=np.float64(.5),text=text,
                     words=[dict(start=np.float64(.1),end=np.float64(.5),text=text)])],SimpleNamespace(duration=len(pcm)/sr)
    monkeypatch.setattr(media,'recognize_file',recognize)
    return calls


def recompile(p,takes):
    narration.save_plan(dict(project_id=p['id'],expected_revision=p['revision'],takes=takes))
    p=core.get_project(p['id']);narration.compile_voice(p['id'],Task(),p['revision'])
    return core.get_project(p['id'])


def test_reads_actual_compiled_samples_and_maps_clocks(compiled,monkeypatch):
    calls=recognizer(monkeypatch);before=copy.deepcopy(compiled)
    result=verify.verify(compiled['id'],Task())
    assert result['recognition']['mode']=='take_windows'
    assert result['recognition']['window_count']==3 and result['recognition']['reused_window_count']==0
    assert len(calls)==3
    with sf.SoundFile(compiled['voice_compilation']['path']) as actual:
        for take,(_,samples,sr) in zip(compiled['voice_compilation']['mapping'],calls):
            actual.seek(round(take['start']*sr))
            assert np.array_equal(samples,actual.read(len(samples),dtype='float32',always_2d=True))
    rows=verify.read(dict(project_id=compiled['id'],section='verification_transcript'))['items']
    assert rows[1]['words'][0]['start']==round(compiled['voice_compilation']['mapping'][1]['start']+.1,6)
    assert core.get_project(compiled['id'])==before


def test_reordering_and_one_changed_cut_only_rechecks_changed_pcm(compiled,monkeypatch):
    calls=recognizer(monkeypatch);verify.verify(compiled['id'],Task())
    takes=copy.deepcopy(compiled['narration_draft']['takes'])
    p=recompile(compiled,[takes[0],takes[2],takes[1]])
    r=verify.verify(p['id'],Task())
    assert not r['recognition_reused']  # Full-report identity changed; individual PCM did not.
    assert r['recognition']['reused_window_count']==3 and len(calls)==3
    rows=verify.read(dict(project_id=p['id'],section='verification_transcript'))['items']
    assert [c['text'] for c in rows]==['0.1','0.3','0.2']
    assert rows[1]['start']==round(p['voice_compilation']['mapping'][1]['start']+.1,6)
    takes=copy.deepcopy(p['narration_draft']['takes']);takes[0]['source_start']=.02
    p=recompile(p,takes);r=verify.verify(p['id'],Task())
    assert r['recognition']['reused_window_count']==2 and len(calls)==4


def test_engine_or_actual_audio_change_cannot_reuse_stale_result(compiled,monkeypatch):
    calls=recognizer(monkeypatch);windows.recognize(compiled,Task())
    monkeypatch.setattr(media,'speech_backend',lambda:dict(model='new-model',device='test',compute_type='test'))
    windows.recognize(compiled,Task());assert len(calls)==6
    path=compiled['voice_compilation']['path'];x,sr=sf.read(path,always_2d=True)
    x[100:200]+=.01;sf.write(path,x,sr,subtype='FLOAT')
    compiled['voice_compilation']['output_fingerprint']=core.fingerprint(path)
    _,_,_,r=windows.recognize(compiled,Task())
    assert r['reused_window_count']==2 and len(calls)==7


def test_corrupt_cached_timing_is_recomputed(compiled,monkeypatch):
    calls=recognizer(monkeypatch);_,_,_,r=windows.recognize(compiled,Task())
    f=core.project_dir(compiled['id'])/'verification_windows'/(r['windows'][0]['cache_key']+'.json')
    bad=json.loads(f.read_text('utf8'));bad['captions'][0]['end']=10000;core.write_json(f,bad)
    _,_,_,r=windows.recognize(compiled,Task())
    assert r['reused_window_count']==2 and len(calls)==4


def test_repeat_across_takes_remains_a_candidate(compiled,monkeypatch):
    monkeypatch.setattr(media,'recognize_file',lambda path,task:([dict(start=.1,end=.5,text='这句话重复')],SimpleNamespace(duration=22)))
    r=verify.verify(compiled['id'],Task())
    assert r['repeat_candidate_count']>0 and 'approved' not in r
    issues=verify.read(dict(project_id=compiled['id'],section='verification_issues'))['items']
    repeat=next(x for x in issues if x['kind']=='asr_repeat_candidate')
    assert len(repeat['source_segments'])>=2


def test_window_split_and_invalid_mapping():
    p={'voice_compilation':{'mapping':[dict(take_id='a',start=0,end=130)]}}
    rows=windows.windows(p,10,1300)
    assert [(r['first_sample'],r['last_sample']) for r in rows]==[(0,600),(600,1200),(1200,1300)]
    assert all(r['split_take'] for r in rows)
    p['voice_compilation']['mapping'].append(dict(take_id='b',start=120,end=140))
    with pytest.raises(ValueError,match='重叠'):windows.windows(p,10,1400)


@pytest.mark.parametrize('start,end',[(True,.5),(float('nan'),.5),(0,float('inf')),(-1,.5),(0,2),('0',.5)])
def test_invalid_recognized_times_are_not_accepted(start,end):
    assert not windows.valid_captions([dict(start=start,end=end,text='字')],1)


def test_cancellation_never_publishes_partial_report(compiled,monkeypatch):
    calls=recognizer(monkeypatch)
    class Cancelled(Task):
        def check(self):
            if calls:raise RuntimeError('cancelled')
    with pytest.raises(RuntimeError,match='cancelled'):verify.verify(compiled['id'],Cancelled())
    assert not verify.destination(compiled).exists()
