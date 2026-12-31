"""Color recipes are evaluated independently of any project, GPU or camera."""
from copy import deepcopy
import json

import numpy as np
import pytest

from backend import layer_color as lc


def image(color=(85,117,161), w=320, h=180):
    return np.full((h,w,3),color,np.uint8)


def test_no_grade_is_exact_and_side_effect_free():
    img = np.random.default_rng(54).integers(0,256,(146,320,3),dtype=np.uint8)
    source = img.copy()
    for cfg in ({}, {'skin':100}, {'masks':[{'enabled':False,'temp':50}]},
                {'masks':[{'opacity':0,'tint':50}]}, {'masks':[{}]}):
        p = lc.Processor(cfg)
        assert not p.active and np.array_equal(p(img),img)
        assert np.array_equal(source,img)
    p = lc.Processor({'masks':[{'temp':50}]})
    assert p.active and not np.array_equal(p(img),img)
    assert np.array_equal(img,source)


def test_portable_recipe():
    cfg = {'mid':[0,0,3],'masks':[{'name':'脸部','keys':[{'frame':22,'cx':.6},{'frame':0,'cx':.1}]}]}
    old = deepcopy(cfg)
    complete = lc.normalize(cfg)
    assert complete['masks'][0]['keys'][0]['frame']==0
    assert lc.normalize(json.loads(json.dumps(complete))) == complete and old==cfg
    json.dumps(complete,allow_nan=False)


@pytest.mark.parametrize('bad', [
    {'blacks':float('nan')}, {'contrast':float('-inf')}, {'skin':True}, {'exposure':-2.1},
    {'skinRegions':[{'cx':2}]}, {'masks':[{}]*13}, {'masks':[{'shape':'polygon'}]},
    {'masks':[{'keys':[{'frame':0},{'frame':0}]}]}, {'masks':[{'keys':[{'frame':3.6}]}]},
    {'masks':[{'rx':0}]}, {'masks':[{'enabled':1}]}, {'lift':[0,1]}, {'gain':[3,4,101]},
    {'curve':[1,-70,True]}, {'masks':[{'opacity':-1}]}, {'path':'file.cmd'}, None,
])
def test_invalid_grade_rejected(bad):
    with pytest.raises(ValueError):
        lc.normalize(bad)


def test_tone_controls_monotone_even_at_extremes():
    ramp = np.broadcast_to(np.arange(256,dtype=np.uint8)[None,:,None],(9,256,3)).copy()
    for cfg in ({'blacks':99,'shadows':-100,'highlights':100,'whites':-80,'lift':[99,-99,0]},
                {'curve':[100,-100,100],'exposure':1.1,'gain':[-21,53,0]},
                {'exposure':-1.9,'contrast':68,'temp':32}):
        graded = lc.process(ramp,cfg)
        assert np.all(np.diff(graded.astype(int),axis=1)>=0)
    bright = lc.process(ramp,{'exposure':.45})
    assert bright[0,230,0] > 230 and bright[0,230,0] < bright[0,250,0] < 255
    assert 255 == bright[0,255,0]
    assert lc.process(ramp,{'shadows':38})[0,64,0]>78
    assert lc.process(ramp,{'highlights':-40})[0,190,0]<175
    assert lc.process(ramp,{'curve':[0,50,0]})[0,128,0]>140


def test_rgb_order_luma_and_temperature():
    grey = image(128)
    warm = lc.process(grey,{'temp':25})[0,0]
    assert warm[0] < warm[1] < warm[2]
    magenta = lc.process(grey,{'tint':25})[0,0]
    assert magenta[1] < min(magenta[0],magenta[2])
    red_mid = lc.process(grey,{'mid':[30,0,0]})[0,0]
    assert red_mid[2] > 128 and red_mid[0] == red_mid[1] == 128
    desat = lc.process(image(),{'sat':-100})
    assert np.all(desat==desat[0,0,0])


def test_skin_key_limits_chroma_without_undoing_exposure():
    src = image()
    cfg = dict(exposure=.5,temp=-75,tint=25,sat=-36)
    region = dict(cx=.32,cy=.5,rx=.22,ry=.45,feather=35)
    p = lc.Processor(dict(cfg,skin=100,skinRegions=[region]))
    a = p.matte(src)
    assert a[90,100]==255 and a[90,252]==0
    assert np.count_nonzero(p.matte(image((230,130,46))))==0
    assert np.count_nonzero(p.matte(image((160,160,160))))==0
    graded = lc.process(src,cfg)
    face = p(src)
    delta = face[90,100].astype(int)-src[90,100]
    assert np.ptp(delta)<=1 and np.mean(delta)>10
    assert abs((face[90,100].astype(int)-graded[90,100])@[.0722,.7152,.2126])<=1.2
    assert np.array_equal(face[:,206:],graded[:,206:])


def test_skin_qualification_and_geometry_union():
    cfg = {'skinRegions':[{'cx':.24,'rx':.17},{'cx':.77,'rx':.17}]}
    matte = lc.matte(image(),cfg)
    assert matte.shape==(180,320) and matte.dtype==np.uint8
    assert np.all(matte[90,[77,246]]==255) and matte[90,160]==0
    assert np.any((matte>0)&(matte<255))


def test_tracking_hold_frame_and_resolution_independence():
    m = dict(exposure=1,rx=.08,ry=.2,angle=0,keys=[
        dict(frame=5,cx=.2,angle=179),dict(frame=25,cx=.8,angle=-179)])
    p = lc.Processor({'masks':[m]})
    for w,h in ((320,180),(1280,720),(3840,2160)):
        src = image(80,w=w,h=h)
        for frame,location in ((15,.5),(1,.2),(33,.8),(5,.2)):
            out = p(src,frame)
            assert out[h//2,int(w*location),0]>100 and out[10,10,0]==80
            assert abs(np.where(out[h//2,:,0]>90)[0].mean()/w-location) < .006
        assert np.array_equal(p(src,5),p(src,1))


def test_rectangle_rotation_inverse_and_opacity():
    m = dict(shape='rect',cx=.5,cy=.5,rx=.15,ry=.09,feather=0,angle=90,exposure=1)
    src = image(80)
    out = lc.process(src,{'masks':[m]})
    assert out[130,160,0]>80 and out[90,200,0]==80
    inv = lc.process(src,{'masks':[dict(m,invert=True)]})
    assert np.all((inv==80) != (out==80))
    semi = lc.process(src,{'masks':[dict(m,opacity=50)]})
    assert abs(semi[90,160,0]-(80+int(out[90,160,0]))/2)<1


def test_invalid_image_and_timing_rejected():
    p = lc.Processor({})
    for img in (image().astype(float),image()[:,:,0],image()[:0]):
        with pytest.raises(ValueError):
            p(img)
    with pytest.raises(ValueError):
        p(image(),-1)
