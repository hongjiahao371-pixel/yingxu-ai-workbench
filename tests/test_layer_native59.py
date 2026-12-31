"""Native playback must preserve 0.58 transforms and the private-source boundary."""
import json
from copy import deepcopy

import av
import cv2
import numpy as np
import pytest

from backend import core, layer_camera as cam, layer_native as native, layer_rebuild, layer_store


def recipe(n=12):
    return dict(version=1,width=96,height=64,fps=[30,1],source_fps=60.,
                ids=list(range(1,2*n,2)),matrices=[[1.15,.13,-3.,.02,1.33,4.]]*n,
                curves=[[max(0,i-j)for i in range(256)]for j in [20,10,4]],
                color_matrix=[[.8,.1,.1,-9],[.2,.7,.1,2],[.05,.1,.85,12]])


def media(n=12):
    return dict(kind='video',width=96,height=64,frames=n,fps=30)


@pytest.fixture
def project(tmp_path,monkeypatch):
    monkeypatch.setattr(core,'DATA',tmp_path)
    monkeypatch.setattr(cam,'_registry',cam.CameraRegistry())
    core.init()
    pid=core.create_project('时间线原片')['id']
    path=tmp_path/'capture.mp4'
    with av.open(str(path),'w')as out:
        v=out.add_stream('libx264',rate=60)
        v.width=96
        v.height=64
        v.pix_fmt='yuv420p'
        v.codec_context.color_range=1
        v.codec_context.colorspace=v.codec_context.color_primaries=v.codec_context.color_trc=1
        v.options={'x264-params':'keyint=10:bframes=2:b-adapt=0:scenecut=0'}
        for i in range(24):
            im=av.VideoFrame.from_ndarray(np.full((64,96,3),9*i,dtype='uint8'),format='rgb24')
            for packet in v.encode(im):
                out.mux(packet)
        for packet in v.encode():
            out.mux(packet)
    direct=dict(**media(),originFrames=24)
    direct['fps']=60
    doc=dict(version=7,schema=59,fps=30,
             items=[dict(kind='video',source=k)for k in ['one','two']],
             media=dict(one=direct,two=media()))
    ref=native.reference(path)
    single=dict(mode='recipe',master=ref,rebuilt=True,recipe=layer_rebuild.pack(recipe()))
    row=dict(base=0,doc=doc,directory='test',files=dict(one=ref),
             origins=dict(one=dict(mode='direct'),two=single))
    with core.connect()as db:layer_store._write(db,pid,row)
    try:yield pid,path,row
    finally:
        cam._registry.close()
        cam._index.cache_clear()


def test_lazy_per_source_plan_and_dts_order(project,monkeypatch):
    pid,path,row=project
    with monkeypatch.context()as m:
        m.setattr(cam,'_index',lambda *args:pytest.fail('opening the plan demuxed a file'))
        data=native.timeline_sources(pid)
    assert data['version']==7 and str(path.parent)not in json.dumps(data)
    a,b=data['clips']['one'],data['clips']['two']
    assert a['id']==b['id']=='one:0'
    assert a['indexUrl']==f'/api/projects/{pid}/layers/native/one:0/index'
    assert a['ids']==list(range(0,24,2)) and b['ids']==list(range(1,24,2))
    idx=native.timeline_index(pid,a['id'])
    assert idx['supported'] and idx['bFrames'] and idx['packets']==cam.index(pid,a['id'])['packets']
    assert idx['maps']['two']['ids']==b['ids']
    assert any(x[2]>y[2]for x,y in zip(idx['packets'],idx['packets'][1:]))
    with pytest.raises(ValueError):native.timeline_index(pid,str(path))
    with pytest.raises(ValueError):native.timeline_sources('../test')
    with path.open('ab')as f:f.write(b'changed')
    assert not native.timeline_sources(pid)['clips']
    with pytest.raises(ValueError):native.timeline_index(pid,a['id'])


def test_private_cousin_and_stale_revision(project):
    pid,path,row=project
    row['doc']['items'][1]['protected']=[1]
    with core.connect()as db:layer_store._write(db,pid,row)
    assert not native.timeline_sources(pid)['clips']
    with pytest.raises(ValueError):native.timeline_index(pid,'one:0')
    row['base']=11
    with core.connect()as db:layer_store._write(db,pid,row)
    with pytest.raises(ValueError):native.timeline_sources(pid)


def test_v1_matches_opencv_bgr_order_and_pixel_centers():
    rec=recipe()
    spec=dict(mode='recipe',recipe=rec,rebuilt=True,color={'skin':78,'masks':[{'opacity':51}]})
    c=native._source_plan(spec,media(),30)
    inverse=cv2.invertAffineTransform(np.float64(rec['matrices'][0]).reshape(2,3))
    assert np.allclose(np.float64(c['matrices'][0]).reshape(2,3),inverse)
    assert c['color']['skin']==78 and c['color']['masks'][0]['opacity']==51
    rgb=np.array([151,117,79])
    bgr=rgb[::-1]
    before=np.array([curve[v]for curve,v in zip(rec['curves'],bgr)])
    expected=np.array(rec['color_matrix'])@np.r_[before,1]
    lut=np.array([curve[v]for curve,v in zip(c['curves'],rgb)])
    got=(np.array(c['color_matrix'])@np.r_[lut/255,1])*255
    assert np.allclose(got,expected[::-1])


def test_v2_grade_only_and_reject_unsupported_work():
    r=recipe()
    l=dict(src=0,ids=r['ids'],curves=r['curves'],matrices=r['matrices'][0])
    v2=dict(version=2,frames=12,width=96,height=64,fps=[30,1],layers=[l],grade=r['color_matrix'])
    spec=dict(mode='recipe',recipe=v2,rebuilt=True,fps=60)
    single=native._source_plan(dict(spec,recipe=r),media(),30)
    assert native._source_plan(spec,media(),30)==single
    for delta in [{'screen':{}},{'crop':[1,2,3,4]},{'color_matrix':r['color_matrix']},{'edit':{}}]:
        assert native._source_plan(dict(spec,recipe=dict(v2,layers=[dict(l,**delta)])),media(),30)is None
    for delta in [{'rays':[[2,0,1,2,3]]},{'blend':[[2,4,.5]]}]:
        assert native._source_plan(dict(spec,recipe=dict(r,**delta)),media(),30)is None
    assert native._source_plan(dict(spec,rebuilt=False),media(),30)is None
    assert native._source_plan(dict(spec,recipe=r),media(11),30)is None


def test_subject_vfr_and_payload_budget(project,monkeypatch):
    pid,path,row=project
    with monkeypatch.context()as m:
        from backend import layer_color
        m.setattr(layer_color,'normalize',lambda cfg:{'masks':[{'subject':{'url':'excluded'}}]})
        spec=dict(row['origins']['two'],color={'skin':21})
        assert native._source_plan(spec,media(),30)is None
    with monkeypatch.context()as m:
        m.setattr(native,'_PLAN_BYTES',150)
        assert native.timeline_sources(pid)['clips']=={}
    with monkeypatch.context()as m:
        raw=deepcopy(cam.index(pid,'one:0'))
        raw['packets'][5][2]+=6200
        attrs={k:raw[k]for k in ['fps','packets','frames']}
        m.setattr(cam,'_index',lambda *args:attrs)
        assert native.timeline_index(pid,'one:0')['supported']is False
