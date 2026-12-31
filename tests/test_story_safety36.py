from copy import deepcopy
import numpy as np
import pytest
from backend import auto_director as ad, revision_review as rr, narrative_selection as ns
from backend import content_watch as cw


def fixture():
    cfg=dict(edition=36,fps=30,min_frames=15,max_shots=6,assets={
        'a':dict(start=0,end=5,roles=['drinking']),
        'b':dict(start=0,end=4,roles=['contrast'])},
        units=[dict(id=1,frames=150,cues=[[0,75,'看这里'],[75,150,'留意区别']],needs=[])])
    s=dict(id=1,shots=[['a',0,75,1,'still','cut'],['b',0,75,1,'still','cut']],
           labels=[[5,48,'TL','tag','没有饮水']],fx=[],focus=[],music=[1,0,-20])
    return cfg,dict(segments=[s])


def test_roundtrip():
    cfg,s=fixture()
    p,r=ad.decide(cfg,s)
    assert s['segments'][0]['labels'][0][0]==5
    assert r['result']==rr.digest(p) and r['engine']=='0.36'
    assert all(a>=75 for a,b,*_ in p['segments'][0]['labels'])
    assert r['sections'][0]['linkage']
    assert next(c['plan'] for c in r['sections'][0]['narrative']['choices'] if c['selected'])==p['segments'][0]


def test_evidence_veto(monkeypatch):
    cfg,s=fixture();s['segments'][0]['labels']=[]
    p,r=ad.decide(cfg,s);other=deepcopy(s)
    other['segments'][0]['music']=[2,0,-20]
    q,a=ad.decide(cfg,other,p)
    assert p!=q
    state=[False]
    def verify(cfg,pair):
        fail=pair[-1]=='B' or state[0]
        proof=dict(missed=['反例'] if fail else [],conflicts=0,uncertain=0,samples=9,cue_hits=[0])
        return dict(sha256=pair[-1]*64,size=[640,360],
                    sections=[dict(content=proof,penalty=0,flags=[],blocked=False)])
    monkeypatch.setattr(ns,'_verify',verify)
    out,audit=ns.choose(cfg,(p,r,'A'),(q,a,'B'))
    assert out==p
    assert audit['sections'][0]['screening']['guard']
    state[0]=True
    with pytest.raises(ValueError):ns.finish(cfg,p,audit,'C')


def test_uncertainty_and_conflict():
    cfg,p=fixture();u=cfg['units'][0];s=p['segments'][0]
    item=dict(name='喝水',roles=['drinking'],confidence=.9,margin=.04,certain=True)
    bad=cw.describe(cfg,u,s,{7:item,17:item},{})
    assert bad['blocked'] and bad['conflicts']==2
    item['certain']=False
    unclear=cw.describe(cfg,u,s,{7:item,17:item},{})
    assert unclear['uncertain']==2 and not unclear['blocked']
    assert not cw.describe(cfg,u,s,{},{})['matched']
    with pytest.raises(ValueError):cw.inspect(None,dict(cfg,require_content=True),p)


def test_template_is_not_just_the_background():
    frame=np.zeros((120,180,3),np.uint8)
    frame[25:45,20:45,:]=255
    rgba=np.dstack([frame, np.full((120,180),255,np.uint8)])
    ref=cw.plate(rgba,(0,0),(180,120))
    assert cw.present(frame,ref) is True
    assert cw.present(frame*0,ref) is False
