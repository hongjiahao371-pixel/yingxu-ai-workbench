from yingxu_context import context
from copy import deepcopy


def setup_case():
    cfg={'fps':30,'assets':{'A':{'roles':['drink']},'B':{'roles':['idle']}},
         'units':[dict(id=1,frames=150)]}
    seg=dict(id=1,shots=[['A',0,110,1,'still','cut'],['B',0,40,1,'still','cut']],
             labels=[[60,110,'TL','tag','反例']],fx=[[60,'water'],[120,'water']])
    p={'segments':[seg]}
    rules=dict(labels=[dict(contains=['反例'],roles=['idle'],movable=True)],sounds={'water':{'roles':['drink'],'apply':True}})
    return cfg,p,rules


def test_context_shifts_labels_and_prunes_only_unbound_sounds():
    cfg,p,rules=setup_case()
    original=deepcopy(p)
    report=context(cfg,p,rules)
    s=report['plan']['segments'][0]
    assert s['fx']==[[60,'water']] and s['labels'][0][:2]==[110,150]
    assert p==original and report['verified'] is False
    assert context(cfg,report['plan'],rules)['changes']==[]


def test_protection_and_unknown_roles():
    cfg,p,rules=setup_case()
    assert context(cfg,p,{})['plan']==p
    cfg['units'][0]['locked']=True
    r=context(cfg,p,rules)
    assert r['plan']==p and not any(z['applied']for z in r['changes'])
    cfg['units'][0]['locked']=False
    cfg['assets']['B']['reading']=True
    assert context(cfg,p,rules)['plan']['segments'][0]['labels']==[]


def test_offscreen_sounds_are_advisory_by_default():
    cfg,p,rules=setup_case()
    rules={'sounds':{'water':{'roles':['drink']},'chime':{'exclude_units':[1]}}}
    p['segments'][0]['fx'].append([60,'chime'])
    r=context(cfg,p,rules)
    assert r['plan']==p and len(r['changes'])==2
    assert not any(item['applied'] for item in r['changes'])