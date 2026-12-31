from copy import deepcopy
from backend import local_assembly as la
from backend import revision_review as rr
from backend import tutorial_clarity as tc


def case():
    u=dict(tutorial_hints=[{'text':'提示'}],sound_intent=[dict(type='cue',sounds=['water'],range=[0,45])],frames=90)
    cfg=dict(assets={'a':{},'b':{}},fps=30)
    s=dict(shots=[['a',1,90,1,'still','cut']],labels=[],fx=[[2,'tap'],[45,'tap']],music=[1,0,-16])
    d=dict(s,fx=[[7,'water']],labels=[[3,40,'TL','tag','示意']])
    c=dict(candidates=[dict(name=n,blocked=False,content=dict(label_hits=1,label_tests=1))for n in ('初剪','复审')])
    return cfg,u,[s,d],[{},{}],c,0,None


def test_layers(monkeypatch):
    args=case()
    original=deepcopy(args)
    monkeypatch.setattr(la,'_verify',lambda *x:True)
    monkeypatch.setattr(tc,'utility',lambda cfg,u,s:len(s['labels']))
    new,r=la.assemble(*args)
    assert args==original and new['shots']==args[2][0]['shots']
    assert r['labels']==r['sound']=='复审' and r['picture']=='初剪'
    assert rr.digest(new)==r['after'] and r['changed']


def test_constraints(monkeypatch):
    monkeypatch.setattr(la,'_verify',lambda *x:True)
    monkeypatch.setattr(tc,'utility',lambda cfg,u,s:len(s['labels']))
    for key in ('locked','events','preserve_shots','preserve_audio','blocked','different','confirmed'):
        args=case()
        if key=='blocked':args[4]['candidates'][1]['blocked']=True
        elif key=='different':args[2][1]['shots']=[['b',0,90,1,'still','cut']]
        elif key=='confirmed':args[1].update(confirmed_fx=True,confirmed_labels=True)
        else:args[1][key]=True
        new,r=la.assemble(*args)
        assert new==args[2][0] and not r['changed'],key


def test_reject_bad_matching():
    args=case()
    result,r=la.assemble(*args[:-1],lambda *args:False)
    assert result==args[2][0]
