from copy import deepcopy
import pytest
import numpy as np
from backend import quality46 as q


def sample():
    return dict(reading=40, opening=[0,1], errors=[0,1], actions=[0,1],
                missing=[], conflicts=0, black=1, stalls=0, lag=0, tests=3, hits=3)


@pytest.mark.parametrize('change', [
    dict(reading=39), dict(opening=[1]), dict(errors=[1,0]), dict(errors=[0,None]),
    dict(actions=[0]), dict(missing=['screen']),dict(black=2),dict(conflicts=1),
    dict(stalls=1),dict(lag=None),dict(lag=50),dict(hits=2)])
def test_cannot_trade_an_action_for_a_better_score(change):
    assert q.compare(sample(),dict(sample(),**change))


def test_safe_improvements():
    assert q.compare(sample(),dict(sample(),reading=52,black=0,lag=10,errors=[0,0]))==[]


def test_reference_refuses_changed_brief_or_edited_floor():
    cfg=dict(fps=24,units=[dict(id=2,frames=48,cues=[[0,48,'设备']])])
    body=dict(format=1,edges=[0],brief=q.brief(cfg),sections=[sample()])
    cfg['quality_reference']=dict(body=body,checksum=q.digest(body))
    assert q.get_reference(cfg)==body
    flip=deepcopy(cfg)
    flip['units'][0]['cues'][0][2]='动物'
    with pytest.raises(ValueError):q.get_reference(flip)
    body['sections'][0]['reading']=0
    with pytest.raises(ValueError):q.get_reference(cfg)


def test_outline_samples_decode_in_different_resolutions():
    image=np.zeros((540,960,3),dtype='uint8')
    pts=[(2,2),(4,6)]
    assert q._visible(image,pts)==0
    image[1,1]=(220,247,93)
    assert q._visible(image,pts)==.5


def test_delivery_requires_same_render_and_verified_rows():
    row=dict(quality46={'blocked':False},screening=dict(stage='已复核',final=dict(hash='A',blocked=False)))
    gate=dict(video='A',schema='S',result='R',blocked=False)
    report=dict(gate46=gate,sections=[row],verified=True,video='A',schema='S',result='R')
    assert q.delivery_issues(report,'A')==[]
    assert q.delivery_issues(report,'B')
    for k in ('schema','result','verified','sections'):
        assert q.delivery_issues(dict(report,**{k:None}),'A')
    gate.update(blocked=True,reasons=['动作缺失'])
    assert q.delivery_issues(report,'A')==['动作缺失']


def test_global_budget_also_checked_at_finish():
    cfg=dict(fps=30,units=[dict(id=1,frames=40)])
    ref=dict(format=1,brief=q.brief(cfg),title='初版',sections=[sample()],video='old',edges=[0],total=10)
    cfg['quality_reference']=dict(body=ref,checksum=q.digest(ref))
    result=dict(sections=[{}])
    proof=dict(sha256='movie',schedule46=dict(total=11,edges=[0]),
               sections=[dict(checks46=dict(binding=[],risks=[]))])
    assert q.conclude(cfg,{},result,proof)
    assert result['gate46']['blocked'] and result['sections'][0]['quality46']['blocked']

@pytest.mark.parametrize('change',['decision','revision','baseline','final','missing','unverified','truncated'])
def test_delivery_requires_current_project(change):
    cfg=dict(edition=46,fps=24,units=[dict(id=9,frames=36)])
    ref=dict(format=1,brief=q.brief(cfg),title='终稿',sections=[sample()],video='initial',edges=[0],total=10)
    cfg['quality_reference']=dict(body=ref,checksum=q.digest(ref))
    inputs=dict(schema=cfg,decision=dict(segments=[dict(id=9)]))
    row=dict(quality46=dict(blocked=False),screening=dict(stage='已复核',final=dict(hash='A',blocked=False)))
    gate=dict(video='A',schema=q.digest(cfg),result=q.digest(inputs['decision']),baseline='initial',blocked=False)
    report=dict(gate46=gate,sections=[row],verified=True,video='A',schema=gate['schema'],result=gate['result'])
    assert q.delivery_issues(report,'A',inputs)==[]
    if change=='decision': inputs['decision']['segments'][0]['shots']=[]
    if change=='revision': cfg['fps']=30
    if change=='baseline': gate['baseline']='substitute'
    if change=='final': row['screening']['final']['blocked']=True
    if change=='missing': inputs={}
    if change=='unverified': del row['screening']['final']['blocked']
    if change=='truncated': report['sections'].append(row)
    assert q.delivery_issues(report,'A',inputs)
