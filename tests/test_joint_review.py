"""Synthetic waveform/visual tests. No project, credentials or network required."""
from copy import deepcopy
import json
import shutil
import subprocess as sp

import numpy as np
import pytest
import soundfile as sf
from backend.joint_review import inspect

pytestmark = pytest.mark.skipif(not shutil.which('ffmpeg'), reason='requires local ffmpeg')
SR = 16000


def fixture(tmp_path, *, lag=0., fx_lag=0., repeat=False, silence=False, loud=False, nofx=False):
    rng = np.random.default_rng(123)
    voice = rng.normal(0, .05, SR * 2)
    bed = rng.normal(0, .09 if loud else .001, len(voice))
    sound = rng.normal(0, .026, 1700)
    fx = np.zeros_like(voice)
    fx[6400:8100] = sound
    if repeat:
        fx[19200:20900] = sound
    def shift(x,d):
        n = round(d * SR)
        return np.pad(x,(n,0))[:len(x)]
    mix = shift(voice,lag) + bed
    if not nofx:
        mix += shift(fx,fx_lag)
    if silence:
        mix *= 0
    paths = {}
    for name,x in [('voice',voice),('bed',bed),('fx',fx),('mix',mix)]:
        f = tmp_path/(name+'.wav')
        sf.write(str(f), x, SR, subtype='PCM_24')
        paths[name+'_paths'] = [f]
    pic = np.full((50,48,64), 24, np.uint8)
    pic[10:] = 212
    media = tmp_path/'local.mkv'
    sp.run(['ffmpeg','-v','error','-f','rawvideo','-pix_fmt','gray','-r','25','-s','64x48',
            '-i','pipe:0','-i',str(paths.pop('mix_paths')[0]),'-c:v','ffv1','-c:a','pcm_s16le',str(media)],
           input=pic.tobytes(),check=True)
    cfg = dict(fps=25,units=[dict(id=1,frames=50)])
    plan = dict(segments=[dict(id=1,shots=[['a',0,50,1,'still','cut']],fx=[[10,'chime']])])
    return media,cfg,plan,paths


def test_inspect_decodes_and_compares_stems(tmp_path):
    p,cfg,plan,paths = fixture(tmp_path)
    old = deepcopy(plan)
    r = inspect(p,cfg,plan,**paths)
    assert r['frames']==50 and -40 < r['integrated_lufs'] < 0
    assert r['true_peak_dbtp'] < 0
    assert plan == old and str(tmp_path) not in json.dumps(r,ensure_ascii=False,allow_nan=False)
    sec = r['sections'][0]
    assert sec['voice_lag_ms']==0 and sec['voice_corr']>.95 and not sec['flags']
    event = sec['events'][0]
    assert event['visual_change_frame']==10 and abs(event['mix_onset_frame']-10)<.1
    assert event['mix_corr']>.9


def test_injected_extra_burst_and_offset(tmp_path):
    p,cfg,plan,paths = fixture(tmp_path,repeat=True,fx_lag=.12)
    sec = inspect(p,cfg,plan,**paths)['sections'][0]
    assert abs(sec['events'][0]['offset_ms'] - 120)<5
    assert '声画偏移' in [f['kind'] for f in sec['flags']]


def test_repeat_detected_from_sound_and_no_stems(tmp_path):
    p,cfg,plan,paths = fixture(tmp_path,repeat=True)
    sec = inspect(p,cfg,plan,**paths)['sections'][0]
    assert '相似起音' in [f['kind'] for f in sec['flags']]
    plan['segments'][0]['fx'].append([30,'chime'])
    unknown = inspect(p,cfg,plan)['sections'][0]
    assert unknown['voice_lag_ms'] is None
    assert all(e['mix_onset_frame'] is None for e in unknown['events'])
    assert '提示音重复' in [f['kind'] for f in unknown['flags']]


def test_voice_lag(tmp_path):
    p,cfg,plan,paths = fixture(tmp_path,lag=.1)
    sec = inspect(p,cfg,plan,**paths)['sections'][0]
    assert abs(sec['voice_lag_ms']-100) < 1
    assert '口播偏移' in [f['kind'] for f in sec['flags']]


def test_mix_has_no_cue(tmp_path):
    p,cfg,plan,paths = fixture(tmp_path,nofx=True)
    sec = inspect(p,cfg,plan,**paths)['sections'][0]
    assert sec['events'][0]['mix_onset_frame'] is None
    assert '混音待核' in [f['kind'] for f in sec['flags']]


def test_silence_and_level_masking(tmp_path):
    p,cfg,plan,paths = fixture(tmp_path,silence=True,loud=True)
    sec = inspect(p,cfg,plan,**paths)['sections'][0]
    assert sec['voice_lag_ms'] is None
    assert {'接近静音','口播遮蔽风险'} <= set(f['kind'] for f in sec['flags'])
    with pytest.raises(ValueError):
        inspect(p,cfg,plan,fx_paths=[])
    with pytest.raises(ValueError):
        inspect(p,cfg,dict(segments=[]))


def test_recorded_clock(tmp_path):
    p,cfg,plan,paths = fixture(tmp_path)
    s = plan['segments'][0]
    s['shots'] = [['intro',0,5,1,'still','cut'],['move',1,45,2,'still','cut']]
    s['fx'] = []
    cfg['units'][0].update(recorded_events=True,events=[['move',1.4,10,'action']])
    sec = inspect(p,cfg,plan,**paths)['sections'][0]
    assert sec['events'][0]['frame']==10 and sec['events'][0]['recorded']
    assert abs(sec['events'][0]['offset_ms'])<5


def test_sections_are_local_and_quiet_windows_measured(tmp_path):
    p,cfg,plan,paths = fixture(tmp_path,repeat=True)
    cfg['units'] = [dict(id=i,frames=25,sound_intent=[dict(type='quiet',range=[12,25])]) for i in (1,2)]
    plan['segments'] = [dict(id=i,shots=[['a',0,25,1,'still','cut']],fx=[[f,'tap']]) for i,f in [(1,10),(2,5)]]
    split = {}
    for name,lst in paths.items():
        x,rate = sf.read(lst[0])
        wav = []
        for j,part in enumerate(np.split(x,2)):
            t = tmp_path/(name+str(j)+'.wav')
            if name=='bed_paths':
                part[round(rate*.48):] *= .25
            sf.write(t,part,rate,subtype='PCM_24')
            wav.append(t)
        split[name] = wav
    trace = inspect(p,cfg,plan,**split)
    first,second = trace['sections']
    assert first['events'][0]['mix_from_change_ms']==0
    assert second['events'][0]['visual_change_frame'] is None
    assert second['offset']==25 and abs(second['events'][0]['mix_onset_frame']-5)<.1
    assert -13 < second['quiet_windows'][0]['bed_change_db'] < -11
