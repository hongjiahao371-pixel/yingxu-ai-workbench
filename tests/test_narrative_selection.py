from copy import deepcopy
import pytest
from backend import narrative_selection as ns, auto_director as ad, revision_review as rr


def fixture(left=60):
    u=dict(id=1,frames=140,cues=[[0,60,'交代环境'],[60,140,'说明']],needs=[],
           intent=[dict(cue=0,direct=['a'],support=['b']),dict(cue=1,support=['b'])])
    cfg=dict(edition=35,assets={k:dict(start=0,end=0,still=True,roles=[k]) for k in 'abc'},
             units=[u],fps=30,min_frames=15,max_shots=6)
    s=dict(id=1,shots=[['a',0,left,1,'still','cut'],['b',0,140-left,1,'still','cut']],
           labels=[],fx=[],focus=[],music=[1,0,-18])
    return cfg,dict(segments=[s])


def test_illustration_is_not_direct():
    cfg,p=fixture()
    u=cfg['units'][0]
    d=ns.relevance(cfg,u,p['segments'][0])
    assert d['score']<100 and d['cues'][1]['direct']==0 and d['cues'][1]['support']==80
    cfg['assets']['a'].update(still=False,end=2,role_bounds={'a':[1,2]})
    assert ns.relevance(cfg,u,p['segments'][0])['cues'][0]['direct']==30
    u['intent']=[]
    assert ns.relevance(cfg,u,p['segments'][0])['score'] is None


def test_respect_evidence_and_locks():
    cfg,p=fixture()
    a=p['segments'][0];b=deepcopy(a);b['shots'][0][0]='b'
    assert not ns.acceptable(cfg,cfg['units'][0],a,b)
    cfg['units'][0]['locked']=True
    assert not ns.acceptable(cfg,cfg['units'][0],a,fixture(62)[1]['segments'][0])


def test_audition(monkeypatch):
    cfg,p=fixture();o=deepcopy(p)
    f,r=ad.decide(cfg,p)
    v,z=ad.decide(cfg,fixture(62)[1],f)
    assert p==o and r['sections'][0]['screening']['stage']=='待渲染'
    assert v!=f and v['segments'][0]['shots']==fixture(62)[1]['segments'][0]['shots']
    a=(f,r,'A');b=(v,z,'B')
    def proof(k):
        return dict(sha256=k*64,size=[640,360],sections=[dict(penalty=0,blocked=False,flags=[])])
    proofs={k:proof(k) for k in 'ABC'}
    monkeypatch.setattr(ns,'_verify',lambda cfg,pair:proofs[pair[-1]])
    result,report=ns.choose(cfg,a,b)
    assert result==v
    proofs['B']['sections'][0]['penalty']=7
    result,report=ns.choose(cfg,a,b)
    assert result==f and report['result']==rr.digest(f)
    ns.finish(cfg,result,report,'C')
    assert report['sections'][0]['screening']['final']['hash']=='C'*64
    proofs['C']['sections'][0]['penalty']=4
    with pytest.raises(ValueError):ns.finish(cfg,result,report,'C')
    proofs['A']['sections'][0]['blocked']=True
    assert ns.choose(cfg,a,b)[0]==v
    proofs['B']['sections'][0]['blocked']=True
    with pytest.raises(ValueError):ns.choose(cfg,a,b)
    z['previous']='stale'
    with pytest.raises(ValueError):ns.choose(cfg,a,b)
