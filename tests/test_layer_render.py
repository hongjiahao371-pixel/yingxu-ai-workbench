"""Native 0.50 rendering can be exercised without customer media or a server."""
import hashlib
import shutil
import subprocess as sp
from copy import deepcopy
from fractions import Fraction

import cv2
import numpy as np
import pytest
import soundfile as sf

from backend import layer_doc, layer_render as engine

pytestmark = pytest.mark.skipif(not shutil.which('ffmpeg') or not shutil.which('ffprobe'),
                                reason='requires local ffmpeg and ffprobe')
CLOCK = Fraction(30000, 1001)
TOTAL = 42


def sample(n):
    return round(n*48000/CLOCK)


def obj(kind, start, end, **kw):
    return dict(kind=kind, start=start, end=end, **kw)


def doc(*rows):
    return layer_doc.make(width=192, height=108, fps=float(CLOCK), frames=TOTAL,
                          media={k: dict(kind=kind, frames=TOTAL)
                                 for k, kind in [('picture', 'video'), ('audio', 'audio')]},
                          items=list(rows))


def frames(movie):
    cap = cv2.VideoCapture(str(movie))
    out = []
    try:
        assert abs(cap.get(cv2.CAP_PROP_FPS)-float(CLOCK)) < .003
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            out.append(frame)
    finally:
        cap.release()
    return np.array(out)


def samples(movie):
    raw = sp.check_output(['ffmpeg','-v','error','-i',str(movie),'-vn',
                           '-ar','48000','-ac','2','-f','f32le','-'])
    return np.frombuffer(raw,dtype='<f4').reshape(-1,2)


@pytest.fixture(autouse=True)
def cpu(monkeypatch):
    monkeypatch.setenv('AICUT_VIDEO_ENCODER', 'cpu')


@pytest.fixture
def plate(tmp_path):
    f = tmp_path/'含 原声.mp4'
    im = np.empty((TOTAL,108,192), np.uint8)
    for i in range(TOTAL):
        im[i] = 20 + 5*i
    sp.run(['ffmpeg','-v','error','-f','rawvideo','-s','192x108','-pix_fmt','gray',
            '-r','30000/1001','-i','pipe:0','-f','lavfi','-i','sine=f=500:d=1.5',
            '-c:a','aac','-c:v','libx264','-crf','8','-pix_fmt','yuv420p',str(f)],
           input=im.tobytes(),check=True)
    assert samples(f).max() > .02
    return f


def test_ntsc_plate_cuts_and_graphics_match_window(tmp_path,plate):
    p = doc(
        obj('video',0,13,source='picture'),
        obj('video',15,30,source='picture',offset=23),
        obj('video',30,42,source='picture',offset=3),
        obj('voice',0,42,source='audio',hidden=True),
        obj('caption',11,22,x=96,y=55,text='蓝猫 16',focus=['16'],size=27),
        obj('label',0,42,text='隐藏',hidden=True))
    original = deepcopy(p)
    marks = []
    src = {'picture':plate}
    out = tmp_path/'完整.mp4'
    result = engine.render(p,src,out,progress=marks.append)
    assert result['frames']==TOTAL and not result['clipped']
    assert result['sha256']==hashlib.sha256(out.read_bytes()).hexdigest()
    assert marks==sorted(marks) and marks[-1]==100
    video = frames(out)
    wanted = list(range(13))+[None,None]+list(range(23,38))+list(range(3,15))
    assert len(video)==len(wanted)
    for n,expected in enumerate(wanted):
        luma = float(video[n,:8].mean())
        assert abs(luma-(0 if expected is None else 20+expected*5)) < 4
        assert bool(video[n,22:85].std()>10) == (11<=n<22)
    assert np.max(np.abs(samples(out))) < 1e-6 # no embedded plate audio
    engine.render(p,src,tmp_path/'range.mp4',start=12,end=28)
    piece = frames(tmp_path/'range.mp4')
    assert len(piece)==16 and np.mean(cv2.absdiff(piece,video[12:28]))<1.0
    assert p==original


def test_sound_grid_gain_overlap_and_partial_split(tmp_path):
    seed = np.random.default_rng(5)
    src = tmp_path/'素材.wav'
    data = seed.uniform(-.1,.1,(sample(TOTAL),2)).astype('float32')
    sf.write(src,data,48000,subtype='FLOAT')
    rows = [obj('voice',2,31,source='audio',offset=3),
            obj('fx',11,16,source='audio',offset=7,gain=-6),
            obj('music',6,17,source='audio',offset=2,gain=-12)]
    engine._mix(rows,{'audio':src},0,TOTAL,CLOCK,tmp_path/'all.wav')
    full = sf.read(tmp_path/'all.wav')[0]
    assert len(full)==sample(TOTAL)
    assert np.all(full[:sample(2)]==0) and np.all(full[sample(31):]==0)
    y = sample(13)
    assert np.allclose(full[y], data[y+sample(1)] + data[y-sample(4)]*(10**(-6/20)+10**(-12/20)),atol=2e-7)
    cut = [dict(rows[0],end=8),dict(rows[0],start=8,offset=9),*rows[1:]]
    engine._mix(cut,{'audio':src},4,28,CLOCK,tmp_path/'range.wav')
    assert np.array_equal(full[sample(4):sample(28)], sf.read(tmp_path/'range.wav')[0])


def test_silent_gaps_ring_label_and_audio_trim(tmp_path):
    src = tmp_path/'tone.wav'
    t = np.arange(sample(TOTAL))/48000
    sf.write(src, .2*np.sin(2*np.pi*440*t),48000)
    p = doc(obj('ring',5,12,x=54,y=55,w=70,h=40,size=4,color='#00FF00'),
            obj('label',12,15,x=119,y=36,size=18,text='标识',color='#FF0000'),
            obj('music',6,17,source='audio',gain=-6))
    out = tmp_path/'layers.mp4'
    engine.render(p,{'audio':src},out,start=3,end=20)
    decoded = frames(out)
    assert len(decoded)==17
    assert decoded[:2].max()<20 and decoded[12:].max()<20
    assert decoded[2:9,30:45,40:64,1].mean()>33
    assert decoded[9:12,27:45,100:138,2].mean()>32
    audio = samples(out)
    rms = np.sqrt(np.mean(audio[sample(5):sample(10),0]**2))
    assert np.max(np.abs(audio[:sample(2)]))<.001
    assert abs(rms-.2*10**(-6/20)/np.sqrt(2)) < .01


def test_long_cut_list_preserves_all_boundaries(tmp_path,plate):
    indexes = list(range(36,0,-2))
    p = doc(*(obj('video',i,i+1,source='picture',offset=j) for i,j in enumerate(indexes)))
    movie = tmp_path/'many.mp4'
    engine.render(p,{'picture':plate},movie,end=len(indexes))
    video = frames(movie)
    assert len(video)==len(indexes)
    assert np.allclose(video.mean(axis=(1,2,3)),20+np.asarray(indexes)*5,atol=4)


def test_fails_before_overwrite_on_missing_short_or_invalid(tmp_path,plate):
    p = doc(obj('video',0,42,source='picture'))
    out = tmp_path/'keep.mp4'
    out.write_bytes(b'keep')
    for start,end in [(-1,2),(1,1),(2,43),(True,2)]:
        with pytest.raises(ValueError):
            engine.render(p,{},out,start,end)
    with pytest.raises(ValueError):
        engine.render(p,{},out)
    with pytest.raises(ValueError):
        engine.render(p,{'picture':plate},plate)
    p['items'][0]['offset']=8
    with pytest.raises(ValueError):
        engine.render(p,{'picture':plate},out)
    assert out.read_bytes()==b'keep'
    assert not list(tmp_path.glob('layer50-*'))
