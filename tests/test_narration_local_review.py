import copy,json
from types import SimpleNamespace
import pytest
import numpy as np
from backend import core,narration,media,agent_api,agent_runner
from backend import narration_local_review as local
from test_narration import voice,args,Task


def recognize(path,task):
    return [{'start':np.float64(.2),'end':np.float64(.9),'text':'完整句尾','words':[
        {'start':np.float64(.2),'end':np.float64(.5),'text':'完整'}, {'start':np.float64(.6),'end':np.float64(.9),'text':'句尾'}]}],SimpleNamespace(duration=2)


def make_review(p,monkeypatch):
    monkeypatch.setattr(media,'recognize_file',recognize)
    return local.review(p['id'],Task(),1,2,p['revision'])


def test_review_extracts_real_audio_preserves_project_and_returns_absolute_clocks(voice,monkeypatch):
    p,_=voice;before=copy.deepcopy(core.get_project(p['id']))
    r=make_review(p,monkeypatch);report=local.load(p,r['id'])
    assert report['captions'][0]['words'][0]['start']==1.2
    assert report['captions'][0]['end']==1.9
    assert media.probe(local.folder(p['id'])/(r['id']+'.wav'))['duration']==pytest.approx(2,abs=.001)
    assert core.get_project(p['id'])==before
    rows=narration.read({'project_id':p['id'],'section':'source_reviews','review_id':r['id']})
    assert rows['items']==report['captions'] and rows['scope']==local.SCOPE


def test_identical_review_is_cached_without_another_recognition(voice,monkeypatch):
    p,_=voice;r=make_review(p,monkeypatch)
    monkeypatch.setattr(media,'recognize_file',lambda *a:pytest.fail('cache must not transcribe'))
    again=local.review(p['id'],Task(),1,2,p['revision'])
    assert again['cached'] and again['id']==r['id']


@pytest.mark.parametrize('start,seconds,revision',[(1,31,0),(-1,2,0),(4,2,0),(1,2,99),(float('nan'),2,0)])
def test_invalid_bounds_or_revision_do_not_decode(voice,monkeypatch,start,seconds,revision):
    p,_=voice;run=media.run
    def metadata_only(command,*a,**kw):
        assert command[0]=='ffprobe','invalid range must be rejected before decoding'
        return run(command,*a,**kw)
    monkeypatch.setattr(media,'run',metadata_only)
    with pytest.raises(ValueError):local.review(p['id'],Task(),start,seconds,revision)


def test_source_change_during_asr_does_not_commit_review(voice,monkeypatch):
    p,_=voice
    def changed(*a):
        q=core.get_project(p['id']);q['source_transcript']['captions'][0]['text']='changed';core.save_project(q)
        return recognize(*a)
    monkeypatch.setattr(media,'recognize_file',changed)
    with pytest.raises(ValueError,match='变化'):local.review(p['id'],Task(),1,2,p['revision'])
    assert not list(local.folder(p['id']).glob('*.json'))


def test_review_cannot_be_reused_after_original_transcript_changes(voice,monkeypatch):
    p,_=voice;r=make_review(p,monkeypatch)
    q=copy.deepcopy(p);q['source_transcript']['captions'][0]['text']='changed'
    with pytest.raises(ValueError,match='来源已变化'):local.load(q,r['id'])
    with pytest.raises(ValueError,match='编号无效'):local.load(p,'../outside')


def test_reviewed_take_uses_new_word_edges_and_real_compile_binds_review_digest(voice,monkeypatch):
    p,_=voice;r=make_review(p,monkeypatch)
    a=args(p);a['inserts']=[];a['takes']=[{'take_id':'refined','sentence_id':'one',
        'source_start':1.2,'source_end':1.5,'gap_after':.1}]
    with pytest.raises(ValueError,match='字音'):narration.save_plan(a)
    a['takes'][0].update(source_review_id=r['id'],reason='局部重新识别给出完整词的边界')
    saved=agent_api.execute('narration_plan',a,None)
    assert saved['plan']['captions'][0]['text']=='完整'
    assert r['id'] in saved['plan']['source_reviews']
    result=narration.compile_voice(p['id'],Task(),saved['revision'])
    current=core.get_project(p['id']);assert current['voice_compilation']
    # Editing the evidence after plan creation cannot silently authorize new cuts.
    path=local.folder(p['id'])/(r['id']+'.json');data=json.loads(path.read_text('utf8'));data['scope']+='changed'
    core.write_json(path,data)
    with pytest.raises(ValueError,match='发生变化'):narration.compile_voice(p['id'],Task(),current['revision'])


def test_reviewed_take_requires_reason_and_full_coverage(voice,monkeypatch):
    p,_=voice;r=make_review(p,monkeypatch)
    t={'source_review_id':r['id'],'source_start':1.2,'source_end':1.9}
    with pytest.raises(ValueError,match='reason'):local.for_take(p,t,[])
    t.update(reason='checked',source_start=.8,take_id='T75')
    with pytest.raises(ValueError,match='超出') as caught:local.for_take(p,t,[])
    assert 'T75' in str(caught.value) and r['id'] in str(caught.value)
    assert '[0.800000, 1.900000]' in str(caught.value) and '[1.000000, 3.000000]' in str(caught.value)
    assert '本批修改未保存' in str(caught.value)


def test_invalid_recognition_and_changed_review_audio_are_rejected(voice,monkeypatch):
    p,_=voice;r=make_review(p,monkeypatch)
    audio=local.folder(p['id'])/(r['id']+'.wav');audio.write_bytes(b'changed')
    with pytest.raises(ValueError,match='录音文件已变化'):local.load(p,r['id'])
    for caps in [[],[{'start':1,'end':4,'text':'bad','words':[]}],
                 [{'start':1,'end':2,'text':'bad','words':[{'start':.5,'end':1.5,'text':'bad'}]}]]:
        with pytest.raises(ValueError):local.validate_caps(caps,1,3)


def test_tool_schema_and_agent_allow_local_recheck(voice):
    p,_=voice;seen=[]
    a={'project_id':p['id'],'kind':'narration_source_verify','start':1,'seconds':2,'expected_revision':p['revision']}
    assert agent_api.execute('run_job',a,lambda pid,body:seen.append((pid,body)) or {'job_id':'local'})=={'job_id':'local'}
    assert seen[0][1]['kind']=='narration_source_verify'
    assert 'narration_source_verify' in agent_runner.local_jobs('full')
    r=agent_api.execute('narration_read',{'project_id':p['id'],'section':'source_reviews'},None)
    assert r['total']==0
