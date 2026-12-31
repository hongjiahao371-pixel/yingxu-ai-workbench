import pytest
from copy import deepcopy
from yingxu_caption_trace import trace,rr
def case(title='静坐',key='b',shown=True):
    c=dict(edition=40,fps=30,units=[{}])
    x={'segments':[dict(shots=[['a',0,30,1,'still','cut']],labels=[[0,30,'TL','tag',title]])]}
    y=deepcopy(x);y['segments'][0]['shots'][0][0]=key
    acts=[dict(frame=t,subject='正在吃饭',text=('已检出「'+title+'」') if shown else '',status='match')for t in (6,10,14)]
    cand=dict(hash='sha',plan=rr.digest(y['segments'][0]),content=dict(observations=acts))
    a=dict(engine='0.40',verified=True,video='sha',source=rr.digest(x),result=rr.digest(y),schema=rr.digest(c),
           sections=[dict(screening=dict(candidates=[cand]))])
    return c,x,y,a

def test_label_review_only():
    args=case();before=deepcopy(args)
    assert trace(*args)['items'][0]['continuousEvidence']
    assert args==before
    assert not trace(*case(shown=False))['items'][0]['continuousEvidence']
    assert not trace(*case('静坐还是吃饭？'))['items']
    assert not trace(*case(key='a'))['items']

@pytest.mark.parametrize('field',['video','result','source','schema','verified','engine'])
def test_no_stale_input(field):
    args=case();args[3][field]=None
    with pytest.raises(ValueError):trace(*args)
