from backend.revision_review import evaluate,bind,read
from backend.revision_media import attach
from copy import deepcopy
import pytest
def fixture():
    return (dict(fps=25,min_frames=5,assets={'video':dict(start=0,end=15)},units=[dict(id=1,frames=100,
            cues=[[0,30,'开头'],[30,70,'K1'],[70,100,'K2']],events=[['video',4,30,'K1'],['video',9,70,'K2']])]),
            dict(segments=[dict(id=1,shots=[['video',4,30,2,'still','cut'],['video',9,70,1,'still','cut']],
                                 labels=[[0,30,'TL','number','K1'],[30,70,'TL','number','K2']])]))
def test_correct_without_modifying():
    schema,original=fixture();old=deepcopy(original)
    raw,audit=evaluate(schema,original)
    assert audit['sections'][0]['conflict_frames']==40
    new,report=evaluate(schema,original,correct=True)
    assert new!=original==old==raw and report['summary']['errors']==0
    assert [q['delta'] for q in report['sections'][0]['events']]==[0,0]
    assert new['segments'][0]['shots'][0][1]==1.6
    assert new==evaluate(schema,new,correct=True)[0]
    assert new['segments'][0]['labels'][1][:2]==[70,100]
def test_regression():
    schema,old=fixture();prior,_=evaluate(schema,old,correct=True)
    bad=deepcopy(old);bad['segments'][0]['shots']=[['video',10,100,1,'in','cut']]
    chosen,r=evaluate(schema,bad,previous=prior,correct=True)
    assert chosen==prior and r['sections'][0]['decision'].startswith('上一稿')
    assert evaluate(schema,bad)[1]['summary']['errors']>=2
def test_stale():
    s,p=fixture();r=evaluate(s,p)[1]
    proj=dict(revision=1,scenes=[],assets=[],fps=25,captions=[])
    bind(proj,r);assert read(proj)==r
    proj['revision']=2;assert not read(proj)['verified'] and '失效' in read(proj)['scope']
    with pytest.raises(ValueError):attach(r,dict(plan='old'))
def test_timing():
    s,p=fixture();p['segments'][0]['shots'][1][2]=68
    with pytest.raises(ValueError):evaluate(s,p)
def test_density_and_captions():
    s,p=fixture();p['segments'][0]['labels']=[[0,30,'TR','tag','开头'],[30,100,'TL','note','详细内容']]
    assert evaluate(s,p)[1]['sections'][0]['coverage']==100
    assert evaluate(s,p,correct=True)[1]['sections'][0]['labels']==1

def test_enum_recovery():
    from backend.revision_review import parse_response
    p,f=parse_response('{"segments":[{"id":1,"focus":["A","B","C","D"],"labels":[[0,15,TR,"tag","X,TR"]]}]}')
    assert p['segments'][0]['labels'][0][2]=='TR' and p['segments'][0]['labels'][0][-1]=='X,TR'
    assert len(f)==2
    with pytest.raises(ValueError):parse_response('{"segments":[[0,wrong]]}')

def test_constrain_speed():
    schema,p=fixture();p['segments'][0]['shots']=[['video',0,100,1,'in','cut']]
    schema['assets']['video']['end']=3.35
    del schema['units'][0]['events']
    new,rep=evaluate(schema,p,correct=True)
    assert .6<=new['segments'][0]['shots'][0][3]<=.8375 and not rep['summary']['errors']
