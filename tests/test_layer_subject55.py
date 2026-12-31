"""Run the local model on a synthetic product and exercise temporal propagation."""
import cv2 as cv
import numpy as np
import pytest

from backend import layer_subject as sub


def scene(dx=0):
    plate=np.full((180,320,3),(44,35,40),np.uint8)
    obj=np.zeros(plate.shape[:2],np.uint8)
    cv.rectangle(obj,(60+dx,30),(156+dx,147),255,-1)
    cv.rectangle(obj,(120+dx,103),(165+dx,156),0,-1)
    plate[obj!=0]=(220,234,244)
    cv.circle(plate,(97+dx,66),16,(66,79,111),-1)
    cv.circle(plate,(235,72),40,(225,237,245),-1)
    return plate,obj


def iou(alpha,binary):
    a=alpha>127
    b=binary>127
    return np.count_nonzero(a & b)/np.count_nonzero(a | b)


POS=[[.24,.26],[.42,.38],[.31,.73]]
NEG=[[.73,.42],[.44,.75]]


def test_bundled_slimsam_real_encoder_decoder_and_independent_passes():
    src,ref=scene()
    preserved=src.copy()
    tracker=sub.Tracker(src,POS,NEG)
    reverse=tracker.fork()
    assert 0<tracker.confidence<=1
    assert tracker.alpha.dtype==np.uint8 and tracker.alpha.shape==ref.shape
    assert iou(tracker.alpha,ref)>.85
    assert np.count_nonzero((tracker.alpha>0)&(tracker.alpha<255))>300
    assert tracker.alpha[75,235]==0 and tracker.alpha[126,135]==0
    keyframe=tracker.alpha.copy()
    for d in [3,6,9,12]:
        for obj,direction in [(tracker,1),(reverse,-1)]:
            frame,mask=scene(d*direction)
            assert iou(obj.step(frame),mask)>.75
    assert np.array_equal(src,preserved)
    assert iou(keyframe,ref)>.85
    assert not tracker.step(np.zeros_like(src)).any()
    assert tracker.confidence==0 and not tracker.step(src).any()
    assert iou(reverse.step(scene(-15)[0]),scene(-15)[1])>.75
    with pytest.raises(ValueError):
        reverse.step(src[1:])


def test_corrected_endpoints_and_bidirectional_propagation():
    imgs,masks=zip(*(scene(dx) for dx in range(-18,20,3)))
    result=list(sub.interpolate(imgs,masks[0],masks[-1]))
    assert len(result)==len(imgs)
    assert np.array_equal(result[0][1],masks[0])
    assert np.array_equal(result[-1][1],masks[-1])
    scores=[]
    for idx,(frame,alpha,q) in enumerate(result):
        assert frame==idx and 0<q<=1
        scores.append(iou(alpha,masks[idx]))
    assert min(scores)>.86
    with pytest.raises(ValueError):
        list(sub.interpolate(imgs,masks[0],np.zeros_like(masks[-1])))
    with pytest.raises(ValueError):
        list(sub.interpolate(imgs[:1],masks[0],masks[-1]))
    with pytest.raises(ValueError):
        list(sub.interpolate(imgs*3,masks[0],masks[-1]))
    with pytest.raises(ValueError):
        list(sub.interpolate(imgs,masks[0][1:],masks[-1]))


@pytest.mark.parametrize("args",[
    ([],),([[-.1,.5]],),([[.3,1.2]],),([[True,0]],),([[.2,.2]]*25,),
    ([[.3,float("nan")]],), (POS,POS), (POS,[[.2,.2,.3]]),
    (POS,NEG,-1),(POS,None,float("inf")),(POS,[],33),
])
def test_bad_clicks_rejected_before_model_loading(args,monkeypatch):
    monkeypatch.setattr(sub,"_models",lambda:pytest.fail("model executed"))
    with pytest.raises(ValueError):
        sub.segment(scene()[0],*args)


def test_input_format():
    src,mask=scene()
    for bad in [mask,src.astype(np.uint16),src[0:20],None]:
        with pytest.raises(ValueError):
            sub.segment(bad,POS,NEG)
