import copy,json
import pytest
from backend import core,narration,agent_api,agent_history
from backend import narration_focus as focus
from test_narration import voice,args
from test_narration_local_review import make_review
from test_agent_history import run


def prepared(p):
    narration.save_plan(args(p))
    return core.get_project(p['id'])


def test_packet_contains_neighbors_and_exact_review_words_without_mutation(voice,monkeypatch):
    p,_=voice;r=make_review(p,monkeypatch);p=prepared(p);before=copy.deepcopy(p)
    result=agent_api.execute('narration_read',{'project_id':p['id'],'section':'take_context',
        'take_id':'correct','review_id':r['id'],'start':1,'seconds':2},None)
    assert result['take']['sentence_id']=='group1' and result['take_index']==0
    assert result['previous_take'] is None and result['next_take']['take_id']=='next'
    assert result['review_bounds']==[1,3]
    assert result['segments'][0]['words']==[[1.2,1.5,'完整'],[1.6,1.9,'句尾']]
    assert result['available_reviews'][0]['review_id']==r['id']
    assert len(core.dump(result))<4500 and core.get_project(p['id'])==before


def test_focus_patch_preserves_order_and_uses_bound_evidence(voice,monkeypatch):
    p,_=voice;r=make_review(p,monkeypatch);p=prepared(p)
    packet=focus.read({'project_id':p['id'],'take_id':'correct','review_id':r['id'],'start':1,'seconds':2})
    take=packet['take'];take.update(source_start=1.2,source_end=1.9,source_review_id=r['id'],reason='使用局部证据的完整字音')
    result=agent_api.execute('narration_patch',{'project_id':p['id'],'expected_revision':p['revision'],
        'operations':[{'op':'upsert_take','take':take}]},None)
    q=core.get_project(p['id'])
    assert [t['take_id'] for t in q['narration_draft']['takes']]==['correct','next']
    assert q['narration_draft']['takes'][0]['sentence_id']=='group1'
    assert r['id'] in q['narration_draft']['source_reviews']
    assert q['source_transcript']==p['source_transcript']


def test_stale_or_wrong_window_review_is_not_offered(voice,monkeypatch):
    p,_=voice;r=make_review(p,monkeypatch);p=prepared(p)
    with pytest.raises(ValueError,match='没有交集'):
        focus.read({'project_id':p['id'],'take_id':'next','review_id':r['id'],'start':3.1,'seconds':1})
    q=copy.deepcopy(p);q['source_transcript']['captions'][0]['text']='来源变化'
    assert focus.review_index(q)==[]
    core.save_project(q)
    with pytest.raises(ValueError,match='当前来源'):
        focus.read({'project_id':p['id'],'take_id':'correct'})


@pytest.mark.parametrize('changes',[{'take_id':'missing'},{'start':float('nan')},{'seconds':31}])
def test_focus_rejects_invalid_target_or_range(voice,changes):
    p,_=voice;prepared(p)
    with pytest.raises(ValueError):focus.read({'project_id':p['id'],'take_id':'correct',**changes})


def test_checkpoint_keeps_verified_reports_even_when_recent_calls_dropped(voice,monkeypatch):
    p,_=voice;report=make_review(p,monkeypatch);p=prepared(p)
    monkeypatch.setattr(core,'api_key',lambda:'')
    r=run(p);r['messages'].append({'role':'assistant','content':'x'*100000})
    assert agent_history.checkpoint(r)
    fact=json.loads(r['messages'][1]['content'])
    assert fact['actual_state']['available_source_reviews'][0]['review_id']==report['id']
    assert 'take_context' in fact['actual_state']['source_review_note']
    assert not r['history_steps'] if 'history_steps' in r else True
