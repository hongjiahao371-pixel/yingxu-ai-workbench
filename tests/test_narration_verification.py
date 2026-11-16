import copy,time
from pathlib import Path
from types import SimpleNamespace
import numpy as np,pytest,soundfile as sf
from backend import core,narration,media,agent_api,agent_runner
from backend import narration_verification as verify

@pytest.fixture(scope='module',autouse=True)
def database():core.init()

class Task:
    id='verification-test'
    def update(self,*a):pass
    def check(self):pass

@pytest.fixture
def compiled(tmp_path):
    source=tmp_path/'original.wav';sf.write(source,np.zeros(48000*3),48000)
    p=core.create_project('剪后重新识别',narration=str(source),voice_duration=3,script='型号MR4BT\n后面这一句')
    p['source_transcript']=narration.source_record(source,[{'start':.1,'end':1.3,'text':'型号MR4BT'},{'start':1.5,'end':2.8,'text':'后面这一句'}]);core.save_project(p)
    narration.save_plan({'project_id':p['id'],'expected_revision':0,'takes':[{'take_id':'a','sentence_id':'s1','source_start':0,'source_end':1.4},{'take_id':'b','sentence_id':'s2','source_start':1.4,'source_end':3}]})
    p=core.get_project(p['id']);narration.compile_voice(p['id'],Task(),p['revision'])
    return core.get_project(p['id'])

def test_actual_compiled_path_used_no_caption_or_source_mutation(compiled,monkeypatch):
    p=compiled;calls=[];recognized=[{'start':.1,'end':1.25,'text':'型号MR4'},{'start':1.62,'end':2.92,'text':'后面这一句后面这一句'}]
    def recognizer(path,task):
        calls.append(path);assert path==p['voice_compilation']['path'] and path!=p['narration']
        assert sf.info(path).frames>0
        return recognized,SimpleNamespace(duration=p['voice_duration'])
    monkeypatch.setattr(media,'recognize_file',recognizer)
    result=verify.verify(p['id'],Task())
    assert result['difference_count'] and result['repeat_candidate_count']==1 and len(calls)==1
    assert result['repeat_candidates'][0]['text']=='后面这一句'
    detail=verify.read({'project_id':p['id'],'section':'verification_issues',
                        'offset':result['repeat_candidates'][0]['issue_index'],'limit':1})
    assert detail['items'][0]['kind']=='asr_repeat_candidate'
    assert not result['repeat_candidates_more'] and result['next_repeat_page'] is None
    assert core.get_project(p['id'])==p
    page=agent_api.execute('narration_read',{'project_id':p['id'],'section':'verification_issues','limit':1},None)
    assert page['next_offset']==1 and page['items'][0]['expected_text']=='bt'
    assert page['items'][0]['source_segments'] and page['items'][0]['expected_window']['start']==.1
    assert verify.verify(p['id'],Task())['cached'] and len(calls)==1
    transcript=verify.read({'project_id':p['id'],'section':'verification_transcript'})
    assert transcript['items']==recognized
    script=verify.read({'project_id':p['id'],'section':'verification_script'})
    assert any(i['status']=='text_not_matched' for i in script['items'])


def test_repeat_summary_stays_visible_after_many_spelling_differences():
    rows=[{'kind':'asr_text_difference'} for _ in range(121)]
    rows += [dict(kind='asr_repeat_candidate',text=f'重复句{i}',start=i,end=i+1) for i in range(10)]
    report=dict(script_coverage=[],issues=rows,binding={},created='now',duration=20,transcript=[])
    original=copy.deepcopy(report)
    result=verify.summary({'id':'p','revision':8},report)
    assert result['difference_count']==121 and result['repeat_candidate_count']==10
    assert len(result['repeat_candidates'])==8 and result['repeat_candidates'][0]['issue_index']==121
    assert result['repeat_candidates_more']
    assert result['next_repeat_page']==dict(section='verification_issues',offset=129,limit=8)
    assert report==original  # Reporting cannot alter sound or suppress findings.


def test_no_repeat_summary_is_explicit_and_not_a_quality_claim():
    report=dict(script_coverage=[],issues=[],binding={},created='now',duration=20,transcript=[])
    result=verify.summary({'id':'p','revision':8},report)
    assert result['repeat_candidates']==[] and result['repeat_candidate_count']==0
    assert result['next_repeat_page'] is None
    assert 'approved' not in result and '不代表' in result['scope']

@pytest.mark.parametrize('text,expected',[('所以所以这次','所以'),('但但不是降噪','但'),('妈妈说的',''),('ababc',''),('好好听','')])
def test_short_chinese_restarts_are_candidates_without_matching_ordinary_reduplication(text,expected):
    p={'captions':[],'voice_compilation':{'mapping':[{'take_id':'t','start':0,'end':5,'source_start':20}]}}
    rows=verify.findings(p,[{'start':0,'end':2,'text':text}]);repeats=[r for r in rows if r['kind']=='asr_repeat_candidate']
    assert [r['text'] for r in repeats]==([expected] if expected else [])
    if repeats:assert len(repeats[0]['occurrences'])==2 and repeats[0]['source_segments'][0]['take_id']=='t'

def test_separate_short_phrases_with_long_pause_are_not_restart_candidates():
    p={'captions':[],'voice_compilation':{'mapping':[]}}
    rows=verify.findings(p,[{'start':0,'end':.5,'text':'所以'},{'start':3,'end':3.5,'text':'所以'}])
    assert not any(r['kind']=='asr_repeat_candidate' for r in rows)

def test_analysis_version_refresh_reuses_audio_recognition(compiled,monkeypatch):
    p=compiled;calls=[]
    monkeypatch.setattr(media,'recognize_file',lambda *a:(calls.append(a[0]) or copy.deepcopy(p['captions']),SimpleNamespace(duration=p['voice_duration'])))
    verify.verify(p['id'],Task())
    monkeypatch.setattr(verify,'ANALYSIS_VERSION','new-analysis')
    assert not verify.read({'project_id':p['id']})['current']
    assert verify.verify(p['id'],Task())['recognition_reused'] and len(calls)==1

def test_basis_change_and_change_during_job_invalidate(compiled,monkeypatch):
    p=compiled
    monkeypatch.setattr(media,'recognize_file',lambda *a:(copy.deepcopy(p['captions']),SimpleNamespace(duration=p['voice_duration'])))
    assert verify.verify(p['id'],Task())['difference_count']==0
    q=copy.deepcopy(p);q['captions'][0]['text']='型号改写';core.save_project(q)
    assert not verify.read({'project_id':p['id']})['current']
    original=verify.findings
    def changing(project,recognized):
        q=core.get_project(p['id']);q['script']='变更文稿';core.save_project(q)
        return original(project,recognized)
    monkeypatch.setattr(verify,'findings',changing)
    with pytest.raises(ValueError,match='改变'):verify.verify(p['id'],Task())
    assert not verify.read({'project_id':p['id']})['available']


def test_display_and_script_changes_reuse_real_audio_recognition(compiled,monkeypatch):
    p=compiled;calls=[]
    def recognize(*a):
        calls.append(a[0]);return copy.deepcopy(p['captions']),SimpleNamespace(duration=p['voice_duration'])
    monkeypatch.setattr(media,'recognize_file',recognize)
    verify.verify(p['id'],Task());q=core.get_project(p['id']);q['captions'][0]['text']='显示更正';q['script']='新文稿';core.save_project(q)
    assert not verify.read({'project_id':p['id']})['current']
    report=verify.verify(p['id'],Task())
    assert report['recognition_reused'] and report['difference_count']>0 and len(calls)==1
    assert verify.read({'project_id':p['id']})['current'] and core.get_project(p['id'])==q


def test_changed_compiled_audio_never_reuses_old_recognition(compiled,monkeypatch):
    p=compiled;calls=[]
    monkeypatch.setattr(media,'recognize_file',lambda *a:(calls.append(a[0]) or copy.deepcopy(p['captions']),SimpleNamespace(duration=p['voice_duration'])))
    verify.verify(p['id'],Task());q=core.get_project(p['id'])
    file=Path(q['voice_compilation']['path']);x,sr=sf.read(file);sf.write(file,x+.0001,sr,subtype='PCM_24')
    q['voice_compilation']['output_fingerprint']=core.fingerprint(file);core.save_project(q)
    assert not verify.verify(p['id'],Task())['recognition_reused'] and len(calls)==2

def test_missing_compile_and_word_localization():
    p=core.create_project('无编译');r=verify.read({'project_id':p['id']})
    assert not r['available'] and not r['items']
    with pytest.raises(ValueError,match='先生成'):verify.verify(p['id'],Task())
    p['voice_compilation']={'mapping':[{'take_id':'a','start':0,'end':5,'source_start':10}]}
    p['captions']=[{'start':0,'end':4,'text':'MR4BT','words':[{'start':1,'end':2,'text':'MR4'},{'start':3,'end':3.5,'text':'BT'}]}]
    rows=verify.findings(p,[{'start':1,'end':2,'text':'MR4'}])
    assert rows[0]['expected_window']=={'start':3,'end':3.5}
    assert rows[0]['source_segments'][0]['end']==13.5

def test_native_async_job_and_scope(compiled,monkeypatch):
    from backend.server import start_job
    p=compiled
    monkeypatch.setattr(media,'recognize_file',lambda *a:(copy.deepcopy(p['captions']),SimpleNamespace(duration=p['voice_duration'])))
    assert 'narration_verify' in agent_runner.LOCAL_JOBS
    assert 'narration_verify' not in agent_runner.local_jobs('labels')
    result=agent_api.execute('run_job',{'project_id':p['id'],'kind':'narration_verify'},start_job)
    deadline=time.monotonic()+5
    while time.monotonic()<deadline:
        job=agent_api.execute('job_status',result,start_job)
        if job['status'] not in ('queued','running'):break
        time.sleep(.03)
    assert job['status']=='done',job
    assert verify.read({'project_id':p['id']})['current']
    assert core.get_project(p['id'])==p

def test_speech_backend_selection_and_recognizer_metadata(tmp_path,monkeypatch):
    import ctranslate2,faster_whisper
    monkeypatch.setenv('AICUT_WHISPER_DEVICE','auto')
    monkeypatch.setattr(ctranslate2,'get_cuda_device_count',lambda:1)
    assert media.speech_backend()=={'model':'large-v3','device':'cuda','compute_type':'int8_float16'}
    monkeypatch.setenv('AICUT_WHISPER_DEVICE','cpu')
    assert media.speech_backend()['compute_type']=='int8'
    path=tmp_path/'voice.wav';sf.write(path,np.zeros(48000),48000)
    created=[]
    class Model:
        def __init__(self,*a,**kw):created.append((a,kw))
        def transcribe(self,source,**kw):
            assert source==str(path) and kw['word_timestamps'] and 'initial_prompt' not in kw
            return iter([SimpleNamespace(start=0.,end=.8,text='原始发音',words=[SimpleNamespace(start=.1,end=.7,word='原始发音')])]),SimpleNamespace(duration=1.)
    monkeypatch.setattr(faster_whisper,'WhisperModel',Model)
    monkeypatch.setattr(media,'WHISPER',None);monkeypatch.setattr(media,'WHISPER_ENGINE',{})
    caps,info=media.recognize_file(str(path),Task())
    assert created[0][0]==('large-v3',) and created[0][1]['device']=='cpu'
    assert caps[0]['words'][0]['end']==.7 and media.WHISPER_ENGINE['model']=='large-v3'
    media.recognize_file(str(path),Task());assert len(created)==1
    monkeypatch.setenv('AICUT_WHISPER_DEVICE','wrong')
    with pytest.raises(ValueError):media.speech_backend()
