import pytest
from copy import deepcopy
from backend.revision_review import digest
from yingxu_objects import rect,build
from yingxu_action_review import inspect


def pair():
    schema=dict(edition=37, fps=30, units=[dict(sight=[dict(sequence=True,roles=['drink'],text='饮水',range=[0,60])])],
                content_bank=dict(rows=[dict(name='喝',roles=['drink'])]))
    content=dict(missed=[],cue_hits=[0],flags=[],samples=8,conflicts=0,temporal=dict(runs=[]))
    candidate=dict(name='复审',hash='revision',content=deepcopy(content),blocked=False,penalty=0)
    candidate['content']['temporal']['runs'].append(dict(subject='喝',active=True,confirmed=True,clear=2,start=2,end=30))
    content['flags'].append(dict(frame=0,text='动作时长或置信不足，请人工核对饮水'))
    record=dict(engine='0.37',verified=True,schema=digest(schema),video='abc',
                sections=[dict(screening=dict(guard=[],winner='初剪',candidates=[dict(name='初剪'),candidate],
                              final=dict(content=content,hash='abc',blocked=False,penalty=0)))])
    return schema,record


def test_only_recommend_with_independent_evidence():
    schema,report=pair()
    previous=deepcopy(report)
    result=inspect(schema,report)
    assert result['pending'][0]['compare']['sha256']=='revision'
    assert not result['modified'] and previous==report
    final=report['sections'][0]['screening']['final']
    final['content']['flags']=[]
    assert inspect(schema,report)['pending']==[]


@pytest.mark.parametrize('reason',['guard','blocked','other','short','static','wrong_class','lost_cue'])
def test_never_endorse_unsafe_alternative(reason):
    cfg,record=pair()
    review=record['sections'][0]['screening']
    alternative=review['candidates'][1]
    evidence=alternative['content']
    run=evidence['temporal']['runs'][0]
    if reason=='guard':review['guard']=['锁定']
    if reason=='blocked':alternative['blocked']=True
    if reason=='other':evidence['conflicts']=2
    if reason=='short':run['end']=8
    if reason=='static':run['active']=False
    if reason=='wrong_class':run['subject']='离开'
    if reason=='lost_cue':evidence['cue_hits']=[]
    assert inspect(cfg,record)['pending'][0]['compare'] is None


def test_disallow_stale_inputs():
    cfg,doc=pair()
    doc['video']='wrong'
    with pytest.raises(ValueError):
        inspect(cfg,doc)
    doc['video']='abc'
    cfg['fps']=31
    with pytest.raises(ValueError):
        inspect(cfg,doc)


def test_boundaries(tmp_path):
    assert rect([0,0,640,360])==[0,0,640,360]
    for item in ([],[0,4,2,4],[-1,0,500,200],[0,0,640,361],[False,0,1,1]):
        with pytest.raises(ValueError):
            rect(item)
    with pytest.raises(ValueError):
        build([],tmp_path)
