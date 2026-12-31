"""A failed local audio match must never substitute the guessed time."""
from pathlib import Path

import numpy as np
import pytest

from backend import core, media, review_sync as rs
from test_workbench import client, project


def rnd(n, seed=87):
    return np.random.default_rng(seed).normal(0, .08, n)


def test_noise_gain_and_quiet_gap_with_changed_background():
    clip = rnd(3*rs.RATE)
    center = len(clip)//2
    clip[center-3000:center] *= .02
    ref = np.concatenate([rnd(1234, 6), clip * .37, rnd(8700, 33)])
    ref += rnd(len(ref), 47) * .05
    match = rs._match(clip, ref, center)
    assert match['matched'] and .95 < match['confidence'] <= 1.
    assert match['at'] == (center+1234)/rs.RATE


@pytest.mark.parametrize('case', ['silence','low','different','repeated','short','cut','no-center'])
def test_ambiguous_audio_never_seeks(case):
    x = rnd(3*rs.RATE)
    y = x.copy()
    if case == 'silence':
        x[:] = 0
    elif case == 'low':
        y *= .001
    elif case == 'different':
        y = rnd(len(x), 619)
    elif case == 'repeated':
        y = np.concatenate([x, np.zeros(300), x*.5])
    elif case == 'short':
        x = y = x[:4000]
    elif case == 'cut':
        # The waveform before and after the cursor matches exactly, but the
        # half second at the cursor was replaced with unrelated sound.
        y[10000:14000] = rnd(4000, 98)
    elif case == 'no-center':
        x[9000:15000] = y[9000:15000] = 0
    result = rs._match(x,y,len(x)//2)
    assert not result['matched'] and result['at'] is None and result['confidence']==0
    assert result['reason']


@pytest.fixture
def pair(project, tmp_path):
    src = project['assets'][0]
    ref = tmp_path/'reference.mp4'
    ref.write_bytes(b'video')
    project['exports'] = [dict(id='prev', path=str(ref), start=77.5, revision=0)]
    core.save_project(project)
    return project, [Path(src['path']), ref], dict(source='asset',id='a',
        other_source='export',other_id='prev',at=2.5,guess=2.5)


def test_request_validates_project_and_file_identity(pair):
    p, _, body = pair
    for bad in [None, {}, dict(body,path='unknown'),dict(body,source='audio'),
                dict(body,other_id='missing'),dict(body,other_id='a',other_source='asset'),
                dict(body,at=True),dict(body,at=float('nan')),dict(body,guess=-.1),
                dict(body,guess='0')]:
        with pytest.raises(ValueError):
            rs.locate(p['id'],bad)


def test_shortcut_when_muted_or_unreadable_or_beyond_window(pair,monkeypatch):
    p, _, body = pair
    monkeypatch.setattr(media, 'probe', lambda path:dict(duration=4.,has_audio=False))
    assert '音轨' in rs.locate(p['id'],body)['reason']
    monkeypatch.setattr(media, 'probe', lambda path:dict(duration=4.,has_audio=True))
    with pytest.raises(ValueError,match='超出'):
        rs.locate(p['id'],dict(body,at=5.))
    assert not rs.locate(p['id'],dict(body,guess=60.))['matched']
    def fail(*_):
        raise ValueError('unreadable')
    monkeypatch.setattr(rs, '_audio', fail)
    assert not rs.locate(p['id'],body)['matched']


def test_changed_file_invalidates_match(pair,monkeypatch):
    p, paths, body = pair
    monkeypatch.setattr(media, 'probe', lambda path:dict(duration=4.,has_audio=True))
    def change(path, start, length):
        paths[0].write_bytes(b'replaced')
        return rnd(3*rs.RATE)
    monkeypatch.setattr(rs,'_audio',change)
    with pytest.raises(ValueError,match='已变化'):
        rs.locate(p['id'],body)


def test_real_encoded_versions_file_times_not_timeline(pair, tmp_path):
    import soundfile as sf
    p, paths, body = pair
    x = rnd(rs.RATE*6)
    y = x[rs.RATE*3//4:] * .65
    for path, signal in zip(paths,[x,y]):
        wav=tmp_path/'input.wav'
        sf.write(wav,signal,rs.RATE)
        media.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','color=size=160x96:rate=30',
                   '-i',wav,'-t',len(signal)/rs.RATE,'-ar','48000','-c:a','aac',
                   '-c:v','libx264','-preset','ultrafast',path])
    response=client.post('/api/projects/'+p['id']+'/review-sync',json=body)
    assert response.status_code==200,response.text
    result=response.json()
    assert result['matched'] and result['at']==pytest.approx(1.75,abs=.002)
    assert core.get_project(p['id'])==p
