"""Numerical GPU composition checks, including P010 readback and software fallback."""
import av
from fractions import Fraction
import numpy as np
import pytest
from backend import layer_gpu as gpu, layer_render as render

@pytest.fixture
def gl():
    module=pytest.importorskip('moderngl')
    try:ctx=module.create_standalone_context(require=430)
    except Exception as e:pytest.skip(str(e))
    try:yield ctx
    finally:ctx.release()

def plate(w=256,h=160):
    p=av.VideoFrame(w,h,'yuv420p10le')
    for i,plane in enumerate(p.planes):
        a=np.frombuffer(plane,np.uint16).reshape(plane.height,-1)
        a[:]=512 if i else 64+np.arange(a.shape[1])%877
    return p

def yuv(frame,i=0):
    p=frame.planes[i]
    return (np.frombuffer(p,np.uint16).reshape(p.height,-1)[:,:frame.width]>>6).copy()

def test_exact_10bit_roundtrip(gl):
    stack=gpu.Stack(gl,(1792,96))
    stack.background(plate(1792,96),(),{},[])
    picture=stack.finish()
    assert np.array_equal(yuv(picture)[41,:877],np.arange(64,941))
    assert np.all(yuv(picture,1)==512)
    assert gl.error=='GL_NO_ERROR'

def test_range_and_cropping(gl):
    stack=gpu.Stack(gl,(256,160))
    stack.background(plate(),(64,40,128,80),{},[])
    y=yuv(stack.finish())
    assert y[0,0]==128 and y[-1,-1]==255

def test_opacity_after_two_overlays(gl):
    stack=gpu.Stack(gl,(256,160))
    stack.background(None,(),{},[])
    image=np.ones((80,120,4),'f4')
    for i in range(2):stack.put(str(i),lambda:(image,None),(128,80,120,80,0),.25)
    y=yuv(stack.finish())
    assert abs(y[80,128]-(64+876*(1-.75**2)))<=1
    assert y[0,0]==64 and y[-1,-1]==64
    stack.release_unused(set())
    assert not stack.bank

def test_ring_pose_and_transparency(gl):
    stack=gpu.Stack(gl,(256,160))
    row=dict(id='ring',kind='ring',start=0,end=2,color='#FFFFFF',size=6,
      x=120,y=70,w=80,h=70,rotation=0,arcs=[[0,0],[0,360]])
    for n in [0,1]:
        stack.background(None,(),{},[])
        stack.ring(row,n)
        y=yuv(stack.finish())
        assert y[70,120]==64
        assert y[70,157]==(940 if n else 64)

def test_moving_overlay_retains_codes(gl):
    stack=gpu.Stack(gl,(1024,80))
    stack.background(None,(),{},[])
    image=np.ones((80,1024,4),'f4')
    image[:,:,:3]=np.linspace(0,1,1024)[None,:,None]
    stack.put('ramp',lambda:(image,None),(512,40,1024,80,0),.91)
    assert len(np.unique(yuv(stack.finish())[40]))>=790

def test_rate_and_sliced_sample(tmp_path):
    path=tmp_path/'sequence.mkv'
    with av.open(str(path),'w')as c:
        v=c.add_stream('ffv1',rate=60)
        v.width=96;v.height=48;v.pix_fmt='yuv420p10le'
        for n in range(16):
            f=plate(96,48);f.pts=n
            np.frombuffer(f.planes[0],np.uint16)[:]=100+n
            for pkt in v.encode(f):c.mux(pkt)
        for pkt in v.encode():c.mux(pkt)
    def read(j,n):return [int(np.frombuffer(f.planes[0],np.uint16)[0]) for f in gpu._frames(path,j,n,Fraction(30))]
    assert read(2,4)==read(0,6)[2:]==[104,106,108,110]

def test_rejects_bad_gpu_flag(tmp_path):
    with pytest.raises(ValueError):render.render({}, {},tmp_path/'bad.mp4',gpu='yes')


def test_16bit_still_on_main_track(tmp_path):
    import cv2
    f=tmp_path/'ramp.png'
    ramp=np.linspace(0,65535,1536,dtype=np.uint16)
    f.write_bytes(cv2.imencode('.png',np.tile(ramp,(32,1)))[1].tobytes())
    frame=next(gpu._source([('sample',0,0,1,())],{'sample':f},{'sample':{'kind':'image'}},Fraction(30)))[1]
    assert frame.format.name=='yuv420p10le'
    assert len(np.unique(np.frombuffer(frame.planes[0],np.uint16)[:1536]))>=840

def test_no_missing_end_frame_or_sticker_reseek(tmp_path):
    path=tmp_path/'short.mkv'
    rate=Fraction(30)
    with av.open(str(path),'w')as c:
        v=c.add_stream('ffv1',rate=rate)
        v.width=96;v.height=48;v.pix_fmt='yuv420p10le'
        for n in range(2):
            f=plate(96,48);f.pts=n
            np.frombuffer(f.planes[0],np.uint16)[:]=140+500*n
            for pkt in v.encode(f):c.mux(pkt)
        for pkt in v.encode():c.mux(pkt)
    with pytest.raises(ValueError):list(gpu._frames(path,0,3,rate))
    from types import SimpleNamespace
    s=SimpleNamespace(rate=rate,streams={})
    row=dict(start=3,end=5,id='pip')
    a=gpu._video_sticker(s,path,3,row)[0]
    assert 'pip' in s.streams
    b=gpu._video_sticker(s,path,4,row)[0]
    assert not s.streams and b[0,0,0]-a[0,0,0]>.45
