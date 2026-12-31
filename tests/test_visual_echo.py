"""Known common patches and confounders for the local two-frame comparison."""
from pathlib import Path
import cv2
import numpy as np
import pytest

from backend import core, media, visual_echo as echo
from test_workbench import project


def texture(seed, shape=(360,640)):
    rng = np.random.default_rng(seed)
    image = rng.integers(10,240,shape,dtype=np.uint8)
    return cv2.resize(image[::4,::4],shape[::-1],interpolation=cv2.INTER_CUBIC)


def split_pair():
    a,b = texture(7),texture(4)
    patch = texture(6,(210,176))
    a[70:280,232:408] = patch
    b[95:263,80:221] = cv2.resize(patch,(141,168),interpolation=cv2.INTER_AREA)
    return a,b


def test_scaled_shared_panel_localizes_in_each_picture():
    a,b = split_pair()
    match = echo._match(a,b)
    assert match and match['points']>=14
    for box,x in ((match['region'],.5),(match['reference_region'],.23)):
        left,top,w,h=box
        assert 0<=left<x<left+w<=1 and 0<=top<.5<top+h<=1
        assert .16<w<.38


@pytest.mark.parametrize('case',['flat','caption','slide','title_bar','unrelated','one_logo'])
def test_unreliable_texture_is_not_a_match(case):
    a,b = texture(23),texture(5)
    if case=='flat':
        a[:]=b[:]=130
    if case=='caption':
        a[289:]=b[289:]
    if case=='slide':
        a[:]=b[:]=238
        for y in range(50,260,36):
            cv2.putText(a,'Slide heading',(80,y),cv2.FONT_HERSHEY_SIMPLEX,.58,10,1)
            cv2.putText(b,'Slide heading',(80,y),cv2.FONT_HERSHEY_SIMPLEX,.58,10,1)
        a[130:167,300:440]=20
        b[130:167,400:540]=20
    if case=='title_bar':
        a[50:69]=b[50:69]
    if case=='one_logo':
        a[100:145,230:280]=b[100:145,230:280]
    assert echo._match(a,b) is None


def request(**kw):
    return {**dict(source='asset',id='a',at=.1,reference=.9),**kw}


def test_unknown_targets_bounds_and_nonfinite_times(project,monkeypatch):
    monkeypatch.setattr(media,'probe',lambda p:dict(fps=30,duration=1.))
    pid=project['id']
    for bad in [None,{},request(id='not_registered'),request(source='audio'),
                request(path='any.mp4'),request(reference='0'),request(at=-1),
                request(at=float('nan')),request(reference=True),request(at=1)]:
        with pytest.raises(ValueError):
            echo.check(pid,bad)
    r=echo.check(pid,request(reference=.12))
    assert not r['matched'] and r['region'] is None and r['reference_region'] is None


def test_replacement_during_comparison_cannot_return_old_result(project,monkeypatch):
    monkeypatch.setattr(media,'probe',lambda p:dict(fps=30,duration=1.))
    def change(path,ts,fps):
        Path(path).write_bytes(b'changed video')
        return np.full((160,240),100,np.uint8)
    monkeypatch.setattr(echo,'_frame',change)
    with pytest.raises(ValueError,match='变化'):
        echo.check(project['id'],request())


def test_decode_failure_is_a_manual_review(project,monkeypatch):
    monkeypatch.setattr(media,'probe',lambda p:dict(fps=30,duration=1.))
    def fail(*args):
        raise ValueError('decode')
    monkeypatch.setattr(echo,'_frame',fail)
    r=echo.check(project['id'],request())
    assert not r['matched'] and r['points']==0 and '抽帧' in r['reason']


def test_actual_mute_video_export_offset_and_no_writes(project,tmp_path):
    path=tmp_path/'clip.mp4'
    for i,img in enumerate(split_pair()):
        (tmp_path/f'frame{i}.png').write_bytes(cv2.imencode('.png',img)[1].tobytes())
    media.run(['ffmpeg','-v','error','-y','-framerate','1','-i',tmp_path/'frame%d.png',
               '-vf','fps=30','-pix_fmt','yuv420p','-an','-c:v','libx264','-crf','12',path])
    project['exports']=[dict(id='export',path=str(path),start=91,revision=0)]
    core.save_project(project)
    before=core.fingerprint(path)
    r=echo.check(project['id'],request(source='export',id='export',reference=1.4))
    assert r['matched'] and r['at']==.1 and r['reference']==1.4
    assert core.fingerprint(path)==before and core.get_project(project['id'])==project
