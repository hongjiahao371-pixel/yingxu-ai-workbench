"""High-depth multi-source reconstruction, including source curves and privacy."""
from pathlib import Path
import subprocess

import av
import cv2 as cv
import numpy as np
import pytest
from backend import layer_depth as depth, layer_compound as mix, layer_compound16 as precision
from backend import layer_screen as screen, layer_print as paper, layer_diagram as diagram


def png(path,img):
    path.write_bytes(cv.imencode('.png',img)[1].tobytes())
    return path


@pytest.fixture
def base(tmp_path):
    grad=np.arange(16384,dtype=np.uint16).reshape(128,128)*3+6001
    a=np.repeat(grad[...,None],3,axis=2)
    b=np.full((48,88,4),[21234,30231,51234,11904],np.uint16)
    b[:,:15,3]=0
    paths=[png(tmp_path/'原片.png',a),png(tmp_path/'覆盖.png',b)]
    cfg=dict(version=2,width=128,height=128,frames=3,fps=[30,1],layers=[
        dict(src=0,curves=[list(range(256))]*3),dict(src=1,box=[0,40,88,48],opacity=.67)])
    return paths,cfg,a,b


def test_16bit_camera_alpha_and_hold(base):
    paths,cfg,a,b=base
    for layer in cfg['layers']:layer['end']=2
    cfg['layers'].append(dict(hold=1,start=2))
    cfg['grade']=[[1,0,0,3],[0,1,0,0],[0,0,1,0]]
    one,two,three=depth.frames(paths,cfg)
    assert one.dtype==np.uint16
    assert np.array_equal(two,three)
    assert len(np.unique(one[...,1]))>=10000
    assert one[42,10,0]==a[42,10,0]+3*257
    gain=.67*b[1,35,3]/65535.
    rgb=a[42,35]*(1-gain)+b[1,35,:3]*gain
    assert np.allclose(one[42,35],rgb+[771,0,0],atol=1)
    assert np.array_equal(next(mix.frames(paths,cfg,[2],high=True)),three)


def test_no_fringe_on_translucent_graphic(tmp_path):
    bg=np.zeros((80,128,3),np.uint16)
    fg=np.full((8,8,4),[0,65535,0,65535],np.uint16)
    fg[:,:4]=[65535,0,0,0]
    cfg=dict(version=2,width=128,height=80,frames=1,fps=[30,1],layers=[
        dict(src=0),dict(src=1,fit='stretch',blur=1,opacity=.6)])
    raw=next(depth.frames([png(tmp_path/'a.png',bg),png(tmp_path/'b.png',fg)],cfg))
    assert raw[:,:,0].max()==0
    assert 1<raw[40,63,1]<40000
    assert len(np.unique(raw[:,:,1]))>10


def test_matte_and_gradient_precision(base):
    paths,cfg,a,b=base
    cfg['layers'][1]=dict(mask='pixelate',box=[5,30,91,72],strength=9)
    result=next(depth.frames(paths,cfg))
    assert np.array_equal(result[:25],a[:25])
    assert len(np.unique(result[30:102,5:96,0]))<=80
    assert np.any(result[30:102,5:96,0]%257)
    cfg['layers'][1]['mask']='blur'
    blurred=next(depth.frames(paths,cfg))
    assert np.array_equal(blurred[:30],a[:30])
    assert len(np.unique(blurred[30:102,5:96,0]))>1000


def test_mixed_exports_and_delivery(base,tmp_path,monkeypatch):
    monkeypatch.setenv('AICUT_VIDEO_ENCODER','cpu')
    paths,cfg,a,b=base
    dst,neutral,preview=[tmp_path/f'{name}.mp4'for name in ('master','neutral','preview')]
    progress=[]
    depth.rebuild(paths,cfg,dst,lambda i,n:progress.append((i,n)),cfg={'exposure':.1},
                  preview=preview,neutral=neutral)
    assert progress==[(1,3),(2,3),(3,3)]
    for f in [dst,neutral,preview]:
        with av.open(str(f))as reader:
            s=reader.streams.video[0]
            assert s.frames==3 and s.average_rate==30
            assert s.format.name==('yuv420p10le' if f==dst else 'yuv420p')
            assert s.codec_context.colorspace==s.codec_context.color_range==1
    with pytest.raises(ValueError):
        depth.rebuild(paths,cfg,dst)
    with pytest.raises(ValueError):
        depth.rebuild(paths,dict(cfg,layers=[dict(src=9)]),tmp_path/'failed.mp4')
    assert not (tmp_path/'failed.mp4').exists()


def test_nested_10bit_video_random_access(tmp_path):
    path=tmp_path/'nested.mkv'
    subprocess.run(['ffmpeg','-v','error','-nostdin','-f','lavfi','-i',
                    'testsrc2=size=128x128:rate=30:duration=0.1,format=yuv420p10le',
                    '-threads','1','-color_primaries','bt709','-color_trc','bt709','-colorspace','bt709',
                    '-c:v','ffv1',str(path)],check=True)
    v1=dict(version=1,width=128,height=128,source_fps=30,ids=[0,1,2],fps=[30,1],
            matrices=[[1,0,0,0,1,0]]*3,curves=[list(range(256))]*3)
    v2=dict(version=2,width=128,height=128,frames=3,fps=[30,1],
            layers=[dict(src=0,ids=[0,1,2],subrecipe=v1)])
    ref=list(depth.frames(path,v1))
    seq=list(mix.frames([path],v2,[2,1,2,0],high=True))
    for f,z in zip(seq,[2,1,2,0]):assert np.array_equal(f,ref[z])


def test_vector_overlay_coverage(base):
    _,_,a,_=base
    r=a.copy()
    precision.vector(r,'line',((10,20),(50,64)),(10,80,212),3)
    assert np.array_equal(a[:10],r[:10])
    assert r[20,10,1]>15000
    paper.decorate(r,{'items':[dict(kind='line',bgr=[15,15,45],width=7,**{'from':[11,32],'to':[56,63]})]})
    diagram.bracket(r,[8,15,73,88])
    assert r.max()>60000
    curve=precision.curves(a,[list(range(256))]*3)
    assert np.array_equal(a,curve)


def test_screen_redaction_never_quantizes_outside_coverage(base):
    _,_,a,_=base
    r=a.copy()
    for kind in ('fill','blur','pixelate'):
        screen._cover(r,[[12,15],[84,15],[84,93],[12,93]],21,kind)
        assert r.dtype==np.uint16
        assert r[40:70,30:60].mean()>10000
    spr=np.full((48,48,4),[224,193,40,129],np.uint8)
    screen._stamp(r,spr,14,16,.6)
    assert r[34,20,2]>20000
    assert np.array_equal(r[-1],a[-1])
