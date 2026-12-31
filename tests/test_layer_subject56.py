"""No fixture footage or network is required for full-resolution mask tests."""
import zipfile

import av
import cv2 as cv
import numpy as np
import pytest

from backend import core,layer_live,layer_subject,layer_subject_native as native


def plate(x):
    truth = np.zeros((2160,3840),np.uint8)
    cv.rectangle(truth,(x,600),(x+430,1500),255,-1)
    cv.circle(truth,(x+380,840),220,255,-1)
    frame = np.empty((*truth.shape,3),np.uint8)
    frame[:] = (50,35,40)
    frame[truth>0] = (210,232,220)
    return frame,truth


def prior():
    mask=plate(1250)[1]
    return cv.GaussianBlur(cv.resize(mask,(1280,720),interpolation=cv.INTER_AREA),(0,0),1.7)


def test_same_prior_tracks_different_native_edges():
    guide=prior()
    enlarged=cv.resize(guide,(3840,2160))
    mattes=[]
    for x in [1247,1253]:
        image,target=plate(x)
        alpha=native.refine(image,guide,3)
        assert alpha.shape==target.shape and alpha.dtype==np.uint8
        error=lambda m:cv.mean(cv.absdiff(m,target))[0]
        assert error(alpha)<.7*error(enlarged)
        mattes.append(alpha)
    assert np.mean(mattes[0][700:950,1250])>180
    assert np.mean(mattes[1][700:950,1250])<75


def test_fade_and_hidden_endpoint_preserved():
    im,_=plate(1250)
    z=prior()
    assert not native.refine(im,np.zeros_like(z)).any()
    faded=native.refine(im,z//4)
    assert 0<int(faded.max())<=63


def test_4k_lossless_alpha_and_independent_browser_movie(tmp_path,monkeypatch):
    monkeypatch.setattr(core,'DATA',tmp_path)
    core.init()
    pid=core.create_project('主体',width=3840,height=2160,fps=30)['id']
    spec=dict(source='native',master={'bytes':1234})
    alpha=native.refine(plate(1247)[0],prior())
    new=layer_live.store(pid,spec,[alpha,alpha],7,30,[[.35,.4]],[],3)
    assert (new['width'],new['height'],new['frames'])==(3840,2160,2)
    preview=layer_live.serve(pid,'subject-'+new['token'])
    with av.open(str(preview)) as f:
        v=f.streams.video[0]
        assert (v.width,v.height,v.frames)==(1280,720,2)
    bound=layer_live.bind(pid,spec,dict(masks=[dict(subject=new)]))
    assert np.array_equal(bound(new,8),alpha)
    assert bound(new,6).shape==alpha.shape and not bound(new,6).any()
    with zipfile.ZipFile(preview.parent/(new['token']+'.zip'))as z:
        assert z.testzip() is None
    with pytest.raises(ValueError):
        layer_live.validate_subject(dict(new,height=8192))
    with pytest.raises(ValueError):
        layer_live.bind(pid,spec,dict(masks=[dict(subject=dict(new,width=1280))]))


def test_click_uses_full_image_for_object_roi(monkeypatch):
    im,truth=plate(1250)
    seen=[]
    def encode(image):
        seen.append(image.shape[:2])
        return cv.threshold(image[:,:,0],120,255,cv.THRESH_BINARY)[1]
    monkeypatch.setattr(layer_subject,'_encode',encode)
    monkeypatch.setattr(layer_subject,'_select',lambda x,*args:(x,.94))
    model=layer_subject.Tracker(im,[[.36,.42]],[[.9,.6]],3)
    assert model.local_seed
    assert seen[0]==(720,1280) and seen[1][0]>1000
    assert model.alpha.shape==truth.shape
    assert np.mean(model.alpha[truth>127])>240
    # The object must still use native pixels between semantic inferences.
    moved=plate(1251)[0]
    assert model.step(moved).shape==(2160,3840)


def test_native_mask_input_validation():
    img=np.zeros((80,120,3),np.uint8)
    alpha=np.zeros((40,60),np.uint8)
    for f in [-1,33,float('nan')]:
        with pytest.raises(ValueError):native.refine(img,alpha,f)
    with pytest.raises(ValueError):native.refine(img,alpha[:,:,None])
    with pytest.raises(ValueError):native.refine(img.astype(np.uint16),alpha)
