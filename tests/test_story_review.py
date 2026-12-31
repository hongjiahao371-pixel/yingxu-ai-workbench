import pytest
from copy import deepcopy
from backend import auto_director as ad,story_review as sr

def pair():
    lib={'gear':dict(start=0,end=9,roles=['gear'],subject_range=[3,9]),
         'life':dict(start=0,end=9,roles=['pet']),
         'read':dict(still=True,start=0,end=0,reading=True,roles=['reading'])}
    u=dict(id=8,frames=120,cues=[[0,40,'安装'],[40,80,'出镜'],[80,120,'查看']],
        recall=True,alternates=['life','read'],
        story=[dict(cue=i,roles=[k])for i,k in enumerate(['gear','pet','reading'])])
    p=dict(segments=[dict(id=8,shots=[['gear',0,80,1,'still','cut'],['read',0,40,1,'tight','cut']],
           labels=[],fx=[[80,'chime'],[110,'chime']])])
    return dict(edition=32,fps=30,min_frames=15,units=[u],assets=lib),p

def test_story():
    cfg,p=pair();before=deepcopy(p)
    new,r=ad.decide(cfg,p)
    a=r['sections'][0]['narrative']
    assert p==before and new['segments'][0]['fx']==[[80,'chime']]
    assert len(a['choices'])>=3 and sum(q['selected'] for q in a['choices'])==1
    assert all(z['covered']==40 for z in a['cues'])
    assert [x[0]for x in new['segments'][0]['shots']]==['gear','life','read']
    assert new['segments'][0]['shots'][0][1]>=3
    assert new['segments'][0]['shots'][-1][4]=='still'
    assert ad.decide(cfg,p)==(new,r)

@pytest.mark.parametrize('restriction',[dict(forbid=['life']),dict(recall=False)])
def test_unavailable(restriction):
    cfg,p=pair();cfg['units'][0].update(restriction)
    out,r=ad.decide(cfg,p)
    assert not any(x[0]=='life' for x in out['segments'][0]['shots'])
    assert any(z['kind']=='叙事脱节' for z in r['sections'][0]['narrative']['flags'])

def test_lock():
    cfg,p=pair();cfg['units'][0]['locked']=True
    out,r=ad.decide(cfg,p)
    assert out==p
    assert len(r['sections'][0]['narrative']['choices'])==1

def test_previous_is_not_a_donor():
    cfg,p=pair();q=deepcopy(p)
    q['segments'][0]['shots'][1][0]='life'
    cfg['units'][0]['recall']=False
    new,r=ad.decide(cfg,p,q)
    assert all(z[0]!='life'for z in new['segments'][0]['shots'])

def test_evidence():
    cfg,p=pair();_,r=ad.decide(cfg,p)
    with pytest.raises(ValueError):sr.attach(r,dict(sections=[{}]))
    r.update(verified=True,video='h')
    with pytest.raises(ValueError):sr.attach(r,dict(sha256='v',sections=[{}]))
    sr.attach(r,dict(sha256='h',sections=[{'summary':'复听'}]))
    assert r['sections'][0]['joint']['summary']=='复听'

def test_no_regression_for_unmarked_projects():
    cfg,p=pair();del cfg['edition']
    q,r=ad.decide(cfg,p)
    assert 'narrative' not in r['sections'][0]
