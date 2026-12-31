import pytest
import numpy as np
from backend import cut_guard as cg, screen_hold as sh

def record(p=0, overlap=0, ok=True,score=94,signal=None):
    out=dict(blocked=False,score=score,craft40=dict(opening=dict(penalty=p),
        responses=[dict(ok=ok)],sync=dict(overlap_frames=overlap,events=[dict(complete=True,delta=0)])))
    if signal is not None:out['content']=dict(screen_samples=[dict(asset='a',start=5,median=signal)])
    return out

def test_no_retrogression():
    assert cg.guard(record(),record(p=6))
    assert cg.guard(record(),record(overlap=6))
    assert cg.guard(record(),record(ok=False))
    assert not cg.guard(record(),record(ok=False,score=97))
    assert not cg.guard(record(p=6,overlap=9),record())
    assert not cg.guard(dict(blocked=True),record(p=6))
    assert not cg.guard(record(),dict(blocked=True))

def test_screen_veto():
    assert cg.guard(record(signal=15),record(signal=6))
    assert not cg.guard(record(signal=15),record(signal=13))
    assert not cg.guard(record(signal=15),record())
    assert not cg.guard(record(signal=15),dict(record(signal=6),content=dict(screen_samples=[dict(asset='b',start=5,median=6)])))

def test_no_credit_for_blank_pixels():
    image=np.zeros((100,100,3),dtype='uint8')
    with pytest.raises(ValueError):sh.detail(image,[-1,.3,.7,.8])
    assert sh.detail(image,[0,0,1,1]) is None
    image[::4,::2,:]=255
    assert sh.detail(image,[0,0,1,1])>0

def test_screen_select():
    record=dict(step=.1,samples=[[f/10,1 if f<12 else 5]for f in range(30)])
    assert sh.quality(record,0,1)<sh.quality(record,1.2,1)
    assert sh.quality(record,0,.2) is None
    assert sh.quality(record,2.9,1) is None
    cfg=dict(fps=30,assets={'a':dict(start=0,end=3,screen=True,settle_ok=True,screen_detail=record)})
    seg=dict(shots=[['a',0,30,1,'still','cut']])
    for u in [dict(locked=True),dict(preserve_shots=True),dict(events=[1])]:
        assert sh.refine(cfg,u,seg)==(seg,[])
    cfg['assets']['a']['settle_ok']=False
    assert sh.refine(cfg,{},seg)==(seg,[])

def test_blank_is_unknown():
    assert sh.quality(dict(step=.1,samples=[[i/10,None] for i in range(25)]),0,2) is None

def test_score_bounds():
    assert cg.rate(record()['craft40'])==0
    assert 0<cg.rate(record(p=120,overlap=800,ok=False)['craft40'])<=15
