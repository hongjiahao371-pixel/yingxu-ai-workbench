from copy import deepcopy
import pytest
from backend import story_arc as arc, opening_trials as trials


@pytest.fixture
def story():
    camera=dict(start=0,end=10,roles=['monitor'])
    cat=dict(start=0,end=10,roles=['monitor','pet'],moments=[[2.,3.,'回头']],role_bounds={'pet':[2,3]})
    cfg=dict(fps=30,assets={'C':camera,'P':cat})
    u=dict(frames=90,cues=[[0,60,'甲'],[60,90,'乙']],intent=[{'cue':0,'direct':['monitor']},{'cue':1,'direct':[],'support':['pet']}],
          response_windows=[dict(range=[60,90],roles=['monitor'],subject_roles=['pet'],text='回应',pool=['P'])],alternates=['C','P'])
    s=dict(shots=[['C',0,60,1,'still','cut'],['P',2,30,1,'still','cut']])
    return cfg,u,s


def test_response_cannot_be_inferred_from_whole_clip(story):
    cfg,u,s=story
    old=arc.profile(*story)
    assert old['responses'][0]['moment']==30 and old['cues'][1]['illustrative']
    s['shots'][1][1]=3
    new=arc.profile(*story)
    assert not new['responses'][0]['ok'] and new['penalty']>old['penalty']
    assert arc.protect(dict(arc41=old,blocked=False),dict(arc41=new,blocked=False))
    assert not arc.protect(dict(arc41=old,blocked=True),dict(arc41=new,blocked=False))


def test_ignore_moment_without_sustained_overlap(story):
    cfg,u,s=story
    s['shots'][1][1]=2.9
    assert arc.profile(*story)['responses'][0]['moment']==3
    assert not arc.profile(*story)['responses'][0]['ok']


def test_never_change_protected_segment(story):
    cfg,u,s=story
    s['shots'][1][0]='C'
    for lock in ['locked','preserve_shots','confirmed_fx']:
        v=dict(u,**{lock:True})
        assert arc.tune(cfg,v,s,dict(segments=[s]))==(s,[])


def test_proxy_must_match_duration(story,monkeypatch):
    cfg,u,s=story
    monkeypatch.setattr(trials.opening_options,'options',lambda *a:[dict(name='主剪',segment=s,reason='原稿')])
    with pytest.raises(ValueError,match='不完整'):
        trials.choose(cfg,u,s,lambda *a:dict(frames=89))


def test_real_measurement_tiebreak(story,monkeypatch):
    cfg,u,s=story
    other=deepcopy(s)
    other['shots'][0][1]=.6
    monkeypatch.setattr(trials.opening_options,'options',lambda *a:[dict(name='主剪',segment=s,reason='原稿'),dict(name='候选',segment=other,reason='备选')])
    u['opening']={}
    monkeypatch.setattr(trials.opening_review,'inspect',lambda *a:dict(first={'active_frames':8},penalty=0))
    for delta,chosen in ((.1,0),(4,1)):
        result,trace,note=trials.choose(cfg,u,s,lambda c,v,q,i:dict(frames=90,motion=delta*i,detail=20,brightness=100))
        assert trace['selected']==chosen
        assert result==[s,other][chosen]
