"""Guard against steps in a slow product pan, edge pumping, and cut bleed."""
import cv2
import numpy as np
import pytest
from backend import shot_stabilizer as stab


@pytest.mark.parametrize('count',[1,2,7,120])
def test_constant_pan_has_no_warp_even_at_the_ends(count):
    offset, scale = stab.corrections([(.001, -.0004, 0.)]*(count-1), 30,1920,1080)
    assert scale == 1 and offset.shape==(count,3) and not offset.any()


def test_single_movement_is_smoothed_only_on_one_side_of_cut():
    left = [(.001,0,0)]*28+[(.005,0,0),(-.003,0,0)]+[(.001,0,0)]*30
    total = left + [None] + [(-.002,0.,0.)]*24
    offset, scale = stab.corrections(total, 30, 1920,1080)
    assert -8 < offset[29,0] < -6 and np.abs(offset[61:]).max()<1e-6
    assert 1 < scale <= 1.042
    pos=np.cumsum(np.array([(0.,0.,0.),*left])[:,0]*1920)
    assert np.abs(np.diff(pos+offset[:61,0],n=2)).max()<.1


@pytest.mark.parametrize('size',[(540,960),(960,540)])
def test_corrections_are_bounded_and_no_exposed_edges(size):
    w,h=size
    steps=[(.06,-.05,.046),(-.06,.05,-.046)]*18
    offsets, scale = stab.corrections(steps, 29.97,w,h)
    assert scale<=1.042
    for dx,dy,angle in offsets:
        points = np.array([[0,0],[w-1,0],[0,h-1],[w-1,h-1]],float)
        mat = cv2.getRotationMatrix2D(((w-1)*.5,(h-1)*.5),-np.degrees(angle),scale)
        mat[:,2] += np.array([dx,dy])*scale
        back = cv2.transform(points[None],cv2.invertAffineTransform(mat))
        assert np.all(back>=0) and np.all(back<=[w-1,h-1])


def test_dark_scene_and_cut_never_lock_on_spurious_motion():
    rng = np.random.default_rng(909)
    a = rng.integers(0,256,(250,420),np.uint8)
    b = rng.integers(0,256,(250,420),np.uint8)
    assert stab.movement(np.zeros_like(a),a) is None
    assert stab.movement(a,b) is None
    moved = cv2.warpAffine(a,np.array([[1.,0.,3.],[0.,1.,-2.]]),(420,250))
    dx,dy,angle = stab.movement(a,moved)
    assert (dx*420,dy*250,angle) == pytest.approx((3,-2,0),abs=.05)
