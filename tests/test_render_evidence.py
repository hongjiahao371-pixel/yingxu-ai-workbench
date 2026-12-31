"""Decode actual synthetic movies, with no project, network or original footage."""
from copy import deepcopy
import hashlib
import json
import shutil
import subprocess as sp

import cv2
import numpy as np
import pytest

from backend import joint_review, render_evidence
from backend.revision_review import digest

pytestmark = pytest.mark.skipif(not shutil.which('ffmpeg'), reason='requires local ffmpeg')
FPS, N = 25, 50


def _make(tmp, clips, *, count=N):
    path = tmp/'现场复核.mkv'
    frames = np.concatenate([pic for pic, *_ in clips])
    sp.run(['ffmpeg', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'gray', '-s', '192x108',
            '-r', str(FPS), '-i', 'pipe:0', '-f', 'lavfi', '-i',
            f'sine=frequency=800:sample_rate=16000:duration={len(clips)*N/FPS}',
            '-c:v', 'ffv1', '-c:a', 'pcm_s16le', str(path)], check=True,
           input=frames[:count*len(clips)].tobytes())
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    cfg = dict(fps=FPS, units=[], assets={})
    plan = dict(segments=[])
    rows = []
    for i, (_, asset, speed, transition) in enumerate(clips):
        key = f'v{i}'
        cfg['assets'][key] = asset
        cfg['units'].append(dict(id=i, frames=N))
        plan['segments'].append(dict(id=i, shots=[[key, 0, N, speed, 'still', transition]]))
        rows.append(dict(start_frame=i*N, frames=N, shots=1,
                         media=dict(offset=i*N, frames=N, cuts=[0])))
    total = len(clips)*N
    if count == N:
        joint = joint_review.inspect(path, cfg, plan)
        for row, item in zip(rows, joint.pop('sections')):
            row['joint'] = item
    else:
        # Matching metadata and hashes cannot substitute for decoding all frames.
        joint = dict(frames=total)
        for i, row in enumerate(rows):
            row['joint'] = dict(id=i, offset=i*N, frames=N, events=[])
    audit = dict(verified=True, result=digest(plan), schema=digest(cfg), video=sha, sections=rows,
                 joint=dict(joint, sha256=sha), picture_check=dict(ok=True, complete=True, fps=FPS,
                 decoded_frames=total, expected_frames=total, samples=total))
    return path, cfg, plan, audit


def _motion():
    image = np.full((108, 192), 80, dtype=np.uint8)
    for y in range(6, 108, 12):
        cv2.putText(image, f'{y+27} / Example 123', (6, y), cv2.FONT_HERSHEY_SIMPLEX, .46, 170)
    return np.stack([np.roll(image, i, axis=1) for i in range(N)])


def test_local_defects_and_intention(tmp_path):
    normal = _motion()
    stall = normal.copy()
    stall[12:23] = stall[11]
    flash = normal.copy()
    flash[23] = 251
    dark = normal.copy()
    dark[9:25] = 0
    fade = normal.copy()
    fade[:6] = (normal[:6]*np.arange(6)[:, None, None]/6).astype('u1')
    jump = normal.copy()
    jump[19:] = 225
    slow = np.repeat(normal[:N//2], 2, axis=0)
    clips = [(normal, {}, 1, 'cut'), (stall, {}, 1, 'cut'), (flash, {}, 1, 'cut'),
             (dark, {}, 1, 'cut'), (fade, {}, 1, 'fade'), (jump, {}, 1, 'cut'),
             (slow, {}, .6, 'cut'), (normal, {}, .6, 'cut'),
             (stall, dict(screen=True), 1, 'cut'), (normal, dict(reading=True), 1, 'cut'),
             (normal[:1].repeat(N, axis=0), dict(reading=True, still=True), 1, 'cut')]
    path, cfg, plan, audit = _make(tmp_path, clips)
    original = deepcopy((cfg, plan, audit))
    result = render_evidence.inspect(path, cfg, plan, audit)
    assert (cfg, plan, audit) == original
    assert result['sha256'] == audit['video']
    assert str(tmp_path) not in json.dumps(result, ensure_ascii=False, allow_nan=False)
    seq = result['sections']
    for i in (0, 4, 7, 8, 10):
        assert seq[i]['penalty'] == 0 and not seq[i]['flags']
    for i, frame in ((1, 12), (2, 23), (3, 9), (5, 19)):
        assert seq[i]['flags'][0]['frame'] == frame
        assert 6 <= seq[i]['penalty'] <= 12
    assert seq[3]['blocked'] and seq[3]['metrics']['black_frames'] == 16
    assert seq[6]['metrics']['slow_repeats'] >= 15 and seq[6]['penalty'] > 0
    assert seq[9]['metrics']['reading_motion_frames'] > 0 and seq[9]['penalty'] > 0
    # The exact same frame pair is an expected cut if listed in the used plan.
    plan['segments'][5]['shots'] = [['v5', 0, 19, 1, 'still', 'cut'], ['v5', 2, 31, 1, 'still', 'cut']]
    audit['sections'][5]['media']['cuts'].append(19)
    audit['sections'][5]['shots'] = 2
    audit['result'] = digest(plan)
    assert render_evidence.inspect(path, cfg, plan, audit)['sections'][5]['penalty'] == 0


def test_provenance_and_same_name_replacement(tmp_path):
    path, cfg, plan, audit = _make(tmp_path, [(_motion(), {}, 1, 'cut')])
    for target, key, value in [('audit', 'video', '0'*64), ('audit', 'verified', False),
                               ('joint', 'sha256', '1'*64), ('joint', 'frames', N-1),
                               ('picture_check', 'complete', False), ('picture_check', 'samples', N-1),
                               ('media', 'cuts', [1]), ('unit', 'rms_dbfs', -90.)]:
        copy = deepcopy(audit)
        dst = dict(audit=copy, joint=copy['joint'], picture_check=copy['picture_check'],
                   media=copy['sections'][0]['media'], unit=copy['sections'][0]['joint'])
        dst[target][key] = value
        with pytest.raises(ValueError):
            render_evidence.inspect(path, cfg, plan, copy)
    with pytest.raises(ValueError):
        render_evidence.inspect(path, dict(cfg, edition=7), plan, audit)
    with pytest.raises(ValueError):
        render_evidence.inspect(path, cfg, dict(plan, accent='new'), audit)
    path.write_bytes(b'broken')
    with pytest.raises(ValueError, match='哈希'):
        render_evidence.inspect(path, cfg, plan, audit)
    audit['joint']['sha256'] = audit['video'] = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match='解码'):
        render_evidence.inspect(path, cfg, plan, audit)


def test_missing_frame_despite_valid_hash(tmp_path):
    args = _make(tmp_path, [(_motion(), {}, 1, 'cut')], count=N-1)
    with pytest.raises(ValueError, match='帧数'):
        render_evidence.inspect(*args)


def test_confirmed_audio_offsets(tmp_path):
    path, cfg, plan, audit = _make(tmp_path, [(_motion(), {}, 1, 'cut')])
    j = audit['sections'][0]['joint']
    j.update(voice_lag_ms=160., voice_corr=.86,
             events=[dict(kind='tap', frame=10, recorded=False, mix_corr=.88,
                          mix_onset_frame=13., offset_ms=120.)])
    plan['segments'][0]['fx'] = [[10, 'tap']]
    audit['result'] = digest(plan)
    sec = render_evidence.inspect(path, cfg, plan, audit)['sections'][0]
    assert sec['blocked'] and sec['penalty'] >= 12
    assert [item['frame'] for item in sec['flags']] == [0, 10]
    assert sec['metrics']['max_offset_ms'] == 120
    j['events'][0]['mix_corr'] = .1
    with pytest.raises(ValueError, match='起音'):
        render_evidence.inspect(path, cfg, plan, audit)
