"""Occlusion regressions with synthetic, deterministic video sources."""
import cv2 as cv
import numpy as np
import pytest

from backend.layer_track import track
from backend.layer_occlusion import keep_reveal, stabilize
from backend.layer_follow import follow


def movie(tmp_path, frames):
    p = tmp_path/'partial.avi'
    writer = cv.VideoWriter(str(p),cv.VideoWriter_fourcc(*'MJPG'),30,(336,192))
    if not writer.isOpened():
        pytest.skip("OpenCV 没有 MJPEG 输出")
    try:
        for frame in frames:
            writer.write(frame)
    finally:
        writer.release()
    return p


def target(dark=False, occlusion=None):
    img = np.full((192,336,3),40,np.uint8)
    cv.ellipse(img,(135,92),(55,30),0,0,360,(206,)*3,-1,cv.LINE_AA)
    if occlusion is not None:
        img[48:139,occlusion:215] = 22
    return 255-img if dark else img


@pytest.mark.parametrize('dark', [True, False])
@pytest.mark.parametrize('reverse', [True, False])
def test_recover_partial_and_full_in_either_polarity(tmp_path, dark, reverse):
    rng = [None]*4+[137]*5+[58]*4+[137]*4+[None]*4
    p = movie(tmp_path,[target(dark,x) for x in rng])
    arcs = []
    trace = track(p,0,len(rng),[135,92,110,60,0],reverse=reverse,visible_arcs=arcs)
    for box, (a,b), cover in zip(trace,arcs,rng[::-1] if reverse else rng):
        assert abs(box[0]-135)<2 and abs(box[1]-92)<2
        if cover is None:
            assert b-a == 360 and box[-1]>.55
        elif cover==137:
            assert 122<b-a<207 and a<180<b and box[-1]<.55
        else:
            assert a==b and box[-1]==0


def test_unoccluded_shading_keeps_outline(tmp_path):
    frame = target()
    shadow = frame.copy()
    shadow[:,140:] = np.uint8(shadow[:,140:] * .67)
    p = movie(tmp_path,[frame]*4+[shadow]*6)
    arcs = []
    track(p,0,10,[135,92,110,60,0],visible_arcs=arcs)
    assert arcs == [[0,360]]*10


def test_occurrence_replaces_stale_masks_but_keeps_animated_intro(tmp_path):
    frame = target()
    take = movie(tmp_path,[frame]*5+[target(occlusion=137)]*2+[frame]*4)
    arcs = [[15,15],[15,120],[15,200],[15,375]]+[[15,40]]*7
    doc = dict(width=336,height=192,fps=30,
               media={'clip':dict(kind='video',width=336,height=192,fps=30)},
               items=[dict(kind='video',start=0,end=11,source='clip',id='main',offset=0),
                      dict(kind='ring',start=0,end=11,id='mark',x=135,y=92,w=110,h=60,arcs=arcs)])
    op = follow(doc,{'clip':take},dict(action='track',frame=4,id='mark'))
    assert op['fields']['arcs'][:3]==arcs[:3]
    assert op['fields']['arcs'][5][1]-op['fields']['arcs'][5][0]<205
    assert op['fields']['arcs'][-1]==[0,360] and arcs[-1]==[15,40]


def test_arc_seam_stabilization_and_intersection():
    arcs = [[359,508],[0,151],[1,148],[358,502],[0,151]]
    result = stabilize(arcs)
    assert all(130<b-a<155 for a,b in result)
    assert keep_reveal([[320,320],[320,440],[320,680]],[[0,360],[30,210],[20,170]])==[
        [320,320],[30,80],[20,170]]


def test_texture_local_reacquisition(tmp_path):
    rng=np.random.default_rng(42)
    patch=rng.integers(0,255,(54,64,3),np.uint8)
    distractor=rng.integers(0,255,(54,64,3),np.uint8)
    frames = []
    for i in range(14):
        f = np.zeros((192,336,3),np.uint8)
        f[55:109,96+i:160+i] = distractor if 4<=i<=8 else patch
        frames.append(f)
    q=track(movie(tmp_path,frames),0,len(frames),[128,82,64,54,0],mode='flow')
    assert max(v[-1] for v in q[4:9])==0
    assert abs(q[-1][0]-141)<1.5 and q[-1][-1]>.55
