import numpy as np
import pytest
from backend.shot_windows import candidates, scan, RATE, HEIGHT, WIDTH


def texture(seed=3):
    return np.random.default_rng(seed).integers(42,195,(HEIGHT,WIDTH),dtype=np.uint8)


def test_static_detail_retained_without_spurious_alternatives():
    frames=np.repeat(texture()[None],10*RATE,axis=0)
    rows=candidates(frames,3,13)
    assert len(rows)==1 and rows[0]['quality']>=80
    assert '近静止' in rows[0]['reason']


def test_saturated_and_blank_frames_score_lower():
    frames=np.repeat(texture()[None],8*RATE,axis=0)
    frames[:3*RATE]=255
    rows=candidates(frames,5,13,seconds=2)
    assert rows[0]['start']>=8 and rows[0]['quality']>rows[-1]['quality']
    assert all(5 <= w['start'] < w['end'] <= 13 for w in rows)


def test_source_bounds_partial_and_single():
    frames=np.repeat(texture()[None],3*RATE,axis=0)
    rows=candidates(frames,15,17.12)
    assert rows[0]['start']==15 and rows[0]['end']==17.12
    assert candidates(frames[:1],0,3)[0]['end']==.25


def test_reverse_motion_less_stable():
    stable=np.repeat(texture()[None],10,axis=0)
    moving=stable.copy()
    moving[1::2]=np.roll(stable[1::2],4,axis=2)
    assert candidates(moving,0,2.5)[0]['quality'] < candidates(stable,0,2.5)[0]['quality']


def test_windows_limit_and_spacing():
    frames=np.repeat(np.array([texture(i) for i in range(5)]),10,axis=0)
    rows=candidates(frames,0,12.5,limit=2)
    assert len(rows)==2
    assert abs(rows[0]['start']-rows[1]['start'])>=2


@pytest.mark.parametrize('start,end',[(0,0),(-1,3),(5,3),(0,601),(0,float('nan'))])
def test_invalid_range_is_rejected_before_io(start,end):
    with pytest.raises(ValueError):
        scan('absent.mp4',start,end)


def test_decoder_receives_requested_source_range(monkeypatch,tmp_path):
    p=tmp_path/'input.mp4'
    p.touch()
    def stub(cmd,timeout):
        assert cmd[cmd.index('-ss')+1]=='5'
        assert cmd[cmd.index('-t')+1]=='2'
        assert cmd[cmd.index('-protocol_whitelist')+1]=='file'
        return texture().tobytes()*8
    monkeypatch.setattr('backend.shot_windows.subprocess.check_output',stub)
    assert scan(p,5,7)[0]['end']==7
