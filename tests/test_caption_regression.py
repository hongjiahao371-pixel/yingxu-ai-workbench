import copy
import pytest
from backend import caption_regression as guard,caption_refine as refine,core


def words(text,start=0):return [{'text':c,'start':start+i*.2,'end':start+(i+1)*.2} for i,c in enumerate(text)]


@pytest.mark.parametrize('before,after,source',[
    ('那Ultra的液态硅胶结构','时Ultra的液态硅胶结构','那Ultra的液态硅胶结构'),
    ('这款额定功率42瓦','这款额定功率80瓦','这款额定功率42瓦'),
    ('实际上它没有主动降噪','实际上它具有主动降噪','实际上它没有主动降噪'),
])
def test_locally_supported_nonhomophone_replacement_is_a_conflict(before,after,source):
    assert guard.check({'start':0,'end':99,'text':before},after,words(source))


@pytest.mark.parametrize('before,after,source',[
    ('在静态办公室完全够用','在静态办公时完全够用','在静态办公室完全够用'),
    ('如果你更看中运动功能','如果你更看重运动功能','如果你更看中运动功能'),
    ('这款五感悬浮结构','这款无感悬浮结构','这款五感悬浮结构'),
    ('这款LolliCilp SE耳机','这款LolliClip SE耳机','这款LolliCilp SE耳机'),
    ('这款耳机很好用','这款耳机，很好用！','这款耳机很好用'),
    ('那Ultra的液态硅胶结构','时Ultra的液态硅胶结构','时Ultra的液态硅胶结构'),
    ('那Ultra的液态硅胶结构','时Ultra的液态硅胶结构',''),
])
def test_homophones_spelling_punctuation_or_unsupported_asr_are_not_declared_wrong(before,after,source):
    assert not guard.check({'start':0,'end':99,'text':before},after,words(source))


def test_previous_word_cannot_be_borrowed_to_replace_current_caption():
    source=words('有更高要求时那Ultra的液态硅胶结构')
    c={'start':1.25,'end':8,'text':'那Ultra的液态硅胶结构'}
    result=guard.check(c,'时Ultra的液态硅胶结构',source)
    assert result and result[0]['recognized_context'].startswith('那')


def test_batch_is_atomic_on_dry_run_and_commit(monkeypatch):
    p=core.create_project('字幕保护')
    p['captions']=[{'start':0,'end':5,'text':'那Ultra的液态硅胶结构'},{'start':6,'end':9,'text':'办公室完全够用'}]
    core.save_project(p);before=copy.deepcopy(p)
    monkeypatch.setattr(guard,'words',lambda p:(words(before['captions'][0]['text']),'实际字音'))
    a={'project_id':p['id'],'expected_revision':p['revision'],'reflow':False,'replacements':[
        {'index':1,'expected_text':'办公室完全够用','text':'办公时完全够用'},
        {'index':0,'expected_text':p['captions'][0]['text'],'text':'时Ultra的液态硅胶结构'}]}
    report=refine.refine(a)
    assert not report['can_apply'] and core.get_project(p['id'])==before
    with pytest.raises(ValueError,match='caption_spoken_token_conflict'):refine.refine({**a,'dry_run':False})
    assert core.get_project(p['id'])==before


def test_audio_bound_evidence_reused_after_display_edit_but_never_changed_audio(monkeypatch,tmp_path):
    p={'voice_compilation':{'id':'a'}};path=tmp_path/'evidence.json'
    binding={'version':'v','model':'m','compiled_id':'a','audio_fingerprint':'fp','mapping_signature':'map','captions_signature':'old'}
    core.write_json(path,{'binding':binding,'transcript':[{'words':words('实际语音')}]})
    monkeypatch.setattr(guard.verify,'destination',lambda p:path)
    monkeypatch.setattr(guard.verify,'binding',lambda p:dict(binding,captions_signature='new'))
    assert guard.words(p)[0]
    monkeypatch.setattr(guard.verify,'binding',lambda p:dict(binding,audio_fingerprint='changed'))
    assert not guard.words(p)[0]


def test_rebuild_cannot_bypass_word_guard(project):
    from test_narration_repair import packet,args
    from backend import caption_rebuild as rebuild,narration_verification as verify
    from test_narration_repair import Task
    p=project;p['captions'][0]={'start':0,'end':3,'text':'周围轰鸣声依然进耳朵'};core.save_project(p)
    verify.verify(p['id'],Task());a=args(p)
    a['groups'][0]['text']='周围轰鸣声';a['groups'][1]['text']='突然进耳朵'
    with pytest.raises(ValueError,match='改写已识别的口语'):rebuild.rebuild(a)


def test_general_project_edit_cannot_bypass_word_guard(project):
    from backend import agent_api,narration_verification as verify
    from test_narration_repair import Task
    p=project;p['captions'][0]={'start':0,'end':3,'text':'周围轰鸣声依然进耳朵'};core.save_project(p)
    verify.verify(p['id'],Task());captions=copy.deepcopy(p['captions']);captions[0]['text']='周围轰鸣声突然进耳朵'
    a={'project_id':p['id'],'expected_revision':p['revision'],'scope':'full','operations':[{'op':'set_project','patch':{'captions':captions}}]}
    report=agent_api.execute('project_edit',{**a,'dry_run':True},None)
    assert not report['can_apply'] and core.get_project(p['id'])==p
    with pytest.raises(ValueError):agent_api.execute('project_edit',{**a,'dry_run':False},None)
    assert core.get_project(p['id'])==p


from test_narration_repair import project
