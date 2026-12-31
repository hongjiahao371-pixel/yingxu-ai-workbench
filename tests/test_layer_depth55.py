"""Synthetic checks for BGR48 reconform, secondary grading and Main 10 export."""
import shutil
import subprocess

import av
import cv2 as cv
import numpy as np
import pytest
from PIL import Image

from backend import layer_color, layer_depth as dep, layer_doc, layer_render


def test_curves_preserve_sub_8bit_steps_and_16bit_shadow_detail():
    y=np.arange(65536,dtype=np.uint16).reshape(256,256,1)
    ramp=np.tile(y,3)
    assert dep.Processor({})(ramp) is ramp
    params=dict(shadows=9,highlights=-15,whites=-3,exposure=.1,curve=[7,6,-7])
    graded=dep.process(ramp,params)
    assert graded.dtype==np.uint16
    assert np.all(np.diff(graded[...,1].astype(int).ravel())>=0)
    assert len(np.unique(graded[...,1]))>50000
    assert np.array_equal(ramp[:,:,2],y[:,:,0])
    with pytest.raises(ValueError):
        dep.process(ramp.astype(np.uint8),params)
    with pytest.raises(ValueError):
        dep.process(ramp,params,-1)
    with pytest.raises(ValueError):
        dep.process(ramp,dict(gain=[0,0,float('nan')]))


def test_gamut_and_skin_match_the_preview_without_8bit_roundtrip():
    rng=np.random.default_rng(55)
    original=rng.integers(0,65536,(144,256,3),dtype=np.uint16)
    original[40:90,80:143]=(19001,26002,39003)
    cfg=dict(temp=12,sat=-8,tint=4,skin=80,lift=[2,-1,4],mid=[-3,2,1],gain=[1,2,7],
             curve=[4,5,-6],masks=[dict(exposure=.21,shadows=6,angle=33,
             keys=[dict(frame=0,cx=.2),dict(frame=2,cx=.7)],opacity=70)])
    target=original.copy()
    out=dep.process(original,cfg,1)
    preview=layer_color.process(cv.convertScaleAbs(original,alpha=1/257.),cfg,1)
    assert np.array_equal(target,original)
    assert np.abs(out/257.-preview).mean()<.6
    assert np.count_nonzero(out%257)>.85*out.size


def test_stencil_does_not_quantize_the_untouched_plate():
    img=np.full((144,288,3),41000,np.uint16)
    rays=[[2,20,20,100,85],[2,20,20,70,106]]
    assert dep._render_rays(img,rays,0) is img
    composed=dep._render_rays(img,rays,7)
    assert np.all(composed[:,140:]==41000)
    assert np.any(composed[:,:140]!=41000)
    assert np.all(img==41000)


def test_subject_matte_binding_inversion_feather_and_opacity_keyframes():
    token='7'*32
    subject=dict(token=token,url='/api/projects/p/layers/files/color55/subject-'+token,
                 offset=0,fps=30,width=2,height=2,frames=4,points=[[.25,.5]],negative=[],feather=0)
    mask=dict(subject=subject,keys=[dict(frame=0,opacity=0),dict(frame=2,opacity=100)],exposure=.5)
    cfg=dict(masks=[mask])
    img=np.full((36,120,3),30007,np.uint16)
    calls=[]
    def alpha(item,n):
        assert item==subject
        calls.append(n)
        return np.uint8([[255,0],[255,0]])
    processor=dep.Processor(cfg,alpha)
    assert np.array_equal(processor(img,0),img)
    half=processor(img,1)
    full=processor(img,2)
    assert calls==[1,2]
    assert full[2,1,0]>half[2,1,0]>30007
    assert np.all(full[:,100:]==img[:,100:])
    assert len(np.unique(full[2,:,0]))>40
    assert np.max(abs(half.astype(int)*2-img-full))<=1
    inverted=dep.process(img,dict(masks=[dict(mask,invert=True)]),2,alpha)
    assert np.all(inverted[:,:20]==img[:,:20])
    assert np.all(inverted[:,100:]>img[:,100:])
    for bad in (None,lambda s,n:None,lambda s,n:np.zeros((2,2,1),np.uint8)):
        with pytest.raises(ValueError):
            dep.process(img,cfg,1,bad)


def recipe():
    return dict(version=1,width=1792,height=128,fps=[30,1],source_fps=30,ids=[0,1,2,3],
                matrices=[[1,0,0,0,1,0]]*4,curves=[list(range(256))]*3)


@pytest.fixture
def plate(tmp_path,monkeypatch):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('requires ffmpeg and ffprobe')
    monkeypatch.setenv('AICUT_VIDEO_ENCODER','cpu')
    path=tmp_path/'原始 10.mp4'
    yuv=np.full((192,1792),512,'<u2')
    yuv[:128,:1754]=np.arange(64,941).repeat(2)
    yuv[:128,1754:]=940
    subprocess.run(['ffmpeg','-v','error','-f','rawvideo','-s','1792x128','-pix_fmt','yuv420p10le',
                    '-r','30','-i','pipe:0','-c:v','libx265','-preset','ultrafast',
                    '-x265-params','log-level=error:pools=2:lossless=1','-color_range','tv',
                    '-color_primaries','bt709','-colorspace','bt709','-color_trc','bt709',str(path)],
                   input=yuv.tobytes()*4,check=True)
    return path


def luma(frame):
    assert frame.format.name=='yuv420p10le'
    return np.ndarray((frame.height,frame.width),dtype='<u2',buffer=frame.planes[0],
                      strides=(frame.planes[0].line_size,2)).copy()


def test_native_ramp_curves_and_offset_preserve_actual_levels(plate):
    plain=next(dep.frames(plate,recipe()))
    instrumented=dict(recipe(),color_matrix=[[1,0,0,1],[0,1,0,0],[0,0,1,-1]],
                      blend=[[0,1,.5]])
    instrumented['curves'][1]=[max(0,i-2)for i in range(256)]
    out=next(dep.frames(plate,instrumented))
    assert len(np.unique(plain[0,:,0]))>=870
    assert len(np.unique(out[0,:,1]))>=850
    delta=out[0,300:1600].astype(int)-plain[0,300:1600]
    assert np.max(abs(delta-[257,-514,-257]))<=1
    with pytest.raises(ValueError):
        next(dep.frames(plate,dict(recipe(),version=2)))


def test_cache_with_compatible_previews_and_failed_export_cleanup(plate,tmp_path):
    cache,neutral,preview=[tmp_path/name for name in ('ten.mp4','base.mp4','watch.mp4')]
    cfg=dict(shadows=10,exposure=.15)
    params=dict(cfg=cfg,neutral=neutral,preview=preview)
    def abort(*_):raise ValueError('stop')
    with pytest.raises(ValueError,match='stop'):
        dep.rebuild(plate,recipe(),cache,abort,**params)
    assert not any(f.exists()for f in (cache,neutral,preview))
    with pytest.raises(ValueError):
        dep.rebuild(plate,recipe(),cache,preview=cache)
    marks=[]
    dep.rebuild(plate,recipe(),cache,lambda n,total:marks.append((n,total)),**params)
    assert marks==[(i,4)for i in range(1,5)]
    with pytest.raises(ValueError):
        dep.rebuild(plate,recipe(),cache)
    mid=[]
    for path in (cache,neutral,preview):
        with av.open(str(path))as media:
            stream=media.streams.video[0]
            assert stream.frames==4 and stream.average_rate==30
            assert (stream.width,stream.height)==(1792,128)
            assert stream.codec_context.colorspace==stream.codec_context.color_trc==1
            f=next(media.decode(video=0))
            mid.append(float(f.to_ndarray(format='bgr24')[0,800,1]))
            if path==cache:
                assert stream.codec_context.name=='hevc'
                assert len(np.unique(luma(f)[0]))>500
            else:
                assert stream.codec_context.name=='h264' and f.format.name=='yuv420p'
                assert not stream.codec_context.has_b_frames
    assert mid[2]>mid[1]+5 and abs(mid[0]-mid[2])<4


def test_mixed_cuts_direct_overlay_caption_and_join_stay_main10(plate,tmp_path):
    # Ten discontinuous cuts force a two-batch concat with two alternate inputs.
    preview=tmp_path/'preview.mp4'
    dep.rebuild(plate,recipe(),tmp_path/'master.mp4',preview=preview)
    sticker=tmp_path/'sticker.png'
    Image.new('RGBA',(50,50),(255,255,255,200)).save(sticker)
    sources={'ten':plate,'eight':preview,'image':sticker}
    media={k:dict(kind='video',fps=30,frames=4,width=1792,height=128) for k in ['ten','eight']}
    media['image']=dict(kind='image',frames=20,width=50,height=50)
    edits=[dict(kind='video',start=2*i,end=2*i+2,source='eight' if i%2 else 'ten') for i in range(10)]
    edits+=[dict(kind='caption',x=980,y=91,size=28,text='蓝猫 16',start=0,end=20),
            dict(kind='overlay',source='image',x=64,y=80,w=50,h=50,start=0,end=20),
            dict(kind='grade',brightness=.1,contrast=1,saturation=1,start=2,end=6)]
    doc=layer_doc.make(width=1792,height=128,fps=30,frames=20,media=media,items=edits)
    out=tmp_path/'timeline.mp4'
    for bad in ('10',12,True,10.0):
        with pytest.raises(ValueError):
            layer_render.render(doc,sources,out,depth=bad)
    result=layer_render.render(doc,sources,out,depth=10)
    assert result['depth']==10 and result['encoder']=='libx265'
    with av.open(str(out))as f:
        stream=f.streams.video[0]
        assert stream.profile=='Main 10' and stream.codec_context.codec_tag=='hvc1'
        assert stream.frames==20 and len(f.streams.audio)==1
        frames=[luma(v) for v in f.decode(video=0)]
    assert len(frames)==20
    for n in (0,4,16):
        assert len(np.unique(frames[n][8,:1754:2]))>500
        assert frames[n][80,64]>600
        assert frames[n][72:108,900:1060].std()>50
    assert 30<int(frames[4][10,800])-int(frames[0][10,800])<50


def test_static_rotated_video_overlay_keeps_sub_8bit_steps(plate,tmp_path):
    media={'v':dict(kind='video',fps=30,width=1792,height=128,frames=4)}
    rows=[dict(kind='overlay',start=0,end=4,source='v',x=896,y=64,w=1792,h=128,
               opacity=.8,rotation=.2,fadeIn=1)]
    doc=layer_doc.make(width=1792,height=128,frames=4,fps=30,media=media,items=rows)
    out=tmp_path/'placed.mp4'
    layer_render.render(doc,{'v':plate},out,depth=10)
    with av.open(str(out))as f:
        a,b,*rest=[luma(v) for v in f.decode(video=0)]
    assert abs(int(a[64,800])-64)<3
    assert abs(int(b[64,800])-384)<4
    assert len(np.unique(b[64,:1754:2]))>500


def test_decline_hdr_before_rec709_export_without_replacing_output(plate,tmp_path):
    hdr=tmp_path/'pq.mp4'
    subprocess.run(['ffmpeg','-v','error','-i',str(plate),'-c:v','copy','-bsf:v',
                    'hevc_metadata=colour_primaries=9:transfer_characteristics=16:matrix_coefficients=9',
                    '-color_primaries','bt2020','-color_trc','smpte2084','-colorspace','bt2020nc',
                    str(hdr)],check=True)
    with pytest.raises(ValueError,match='HDR'):
        next(dep.frames(hdr,recipe()))
    doc=dict(width=1792,height=128,frames=4,fps=30,items=[dict(kind='video',start=0,end=4,source='v')])
    out=tmp_path/'existing.mp4'
    out.write_bytes(b'intact')
    with pytest.raises(ValueError,match='HDR'):
        layer_render.render(doc,{'v':hdr},out,depth=10)
    assert out.read_bytes()==b'intact'
