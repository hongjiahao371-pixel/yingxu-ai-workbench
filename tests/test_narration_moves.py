import copy
import numpy as np
import pytest,soundfile as sf
from backend import core,narration,agent_api
from test_narration import voice,args,Task
from test_narration_local_review import make_review


def patch(p,operations,**extra):
    return agent_api.execute('narration_patch',{'project_id':p['id'],'expected_revision':p['revision'],'operations':operations,**extra},None)


def test_move_preserves_every_field_and_listening_anchor(voice,monkeypatch):
    p,_=voice;r=make_review(p,monkeypatch);a=args(p)
    a['takes'][0].update(source_start=1.2,source_end=1.9,source_review_id=r['id'],reason='局部取证')
    narration.save_plan(a);p=core.get_project(p['id']);old=copy.deepcopy(p['narration_draft'])
    result=patch(p,[{'op':'move_take','take_id':'correct','after_take_id':'next'}],finalize=True)
    q=core.get_project(p['id']);d=q['narration_draft']
    assert d['takes']==list(reversed(old['takes']))
    assert d['inserts']==old['inserts'] and d['source_reviews']==old['source_reviews']
    narration.compile_voice(q['id'],Task(),result['revision'])


def test_caption_only_keeps_exact_audio_samples_and_evidence(voice,monkeypatch):
    p,raw=voice;r=make_review(p,monkeypatch);a=args(p);a['inserts']=[]
    a['takes'][0].update(source_start=1.2,source_end=1.9,source_review_id=r['id'],reason='局部取证')
    narration.save_plan(a);p=core.get_project(p['id']);old=copy.deepcopy(p['narration_draft']['takes'])
    out=patch(p,[{'op':'set_take_text','take_id':'correct','text':'已核对完整句尾','reason':'与文稿和保留字音核对'}],finalize=True)
    q=core.get_project(p['id'])
    assert q['narration_draft']['takes'][0]['source_review_id']==r['id']
    for before,after in zip(old,q['narration_draft']['takes']):
        assert all(before[k]==after[k] for k in ('take_id','sentence_id','source_start','source_end','gap_after'))
    narration.compile_voice(q['id'],Task(),out['revision'])
    q=core.get_project(p['id']);audio,_=sf.read(q['voice_compilation']['path'],dtype='float32',always_2d=True)
    np.testing.assert_array_equal(audio[:33600,0],raw[57600:91200])


@pytest.mark.parametrize('operation',[
 {'op':'move_take','take_id':'missing','after_take_id':'next'},
 {'op':'move_take','take_id':'correct','after_take_id':'missing'},
 {'op':'move_take','take_id':'correct','after_take_id':'correct'},
 {'op':'set_take_text','take_id':'missing','text':'字幕','reason':'文稿'},
 {'op':'set_take_text','take_id':'correct','text':'','reason':'文稿'},
 {'op':'set_take_text','take_id':'correct','text':'字幕','reason':''}])
def test_invalid_operation_cannot_mutate(voice,operation):
    p,_=voice;narration.save_plan(args(p));p=core.get_project(p['id'])
    with pytest.raises(ValueError):patch(p,[operation])
    assert core.get_project(p['id'])==p


def test_dry_run_and_schema_prevent_implicit_cut_changes(voice):
    p,_=voice;narration.save_plan(args(p));p=core.get_project(p['id'])
    op={'op':'move_take','take_id':'next','after_take_id':''}
    patch(p,[op],dry_run=True);assert core.get_project(p['id'])==p
    with pytest.raises(ValueError):
        agent_api.validate_arguments('narration_patch',{'project_id':p['id'],'expected_revision':p['revision'],
            'operations':[dict(op,source_start=0)]})


def test_move_and_caption_keep_source_selection_binding_through_compile(voice):
    from test_narration_source_selection import request,op,execute
    p,raw=voice
    execute(request(p,[op(),op(ids=('c00002',),take_id='second',sentence_id='connect',after_take_id='good')]))
    p=core.get_project(p['id']);old=copy.deepcopy(p['narration_draft']['source_selections'])
    result=patch(p,[{'op':'move_take','take_id':'second','after_take_id':''},
                   {'op':'set_take_text','take_id':'good','text':'第一组先看到 MR4 和 MR4BT','reason':'只校正型号空格'}],finalize=True)
    q=core.get_project(p['id']);assert q['narration_draft']['source_selections']==old
    narration.compile_voice(q['id'],Task(),result['revision'])
    q=core.get_project(p['id']);audio,_=sf.read(q['voice_compilation']['path'],dtype='float32',always_2d=True)
    np.testing.assert_array_equal(audio[:86400,0],raw[148800:235200])
    np.testing.assert_array_equal(audio[86400:,0],raw[52800:139200])
