"""The score curve changes only the independently mixed music track."""
from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from backend import core, render, score_mix as sm, score_plan, sound_design
from test_workbench import client, Dummy

SR = 48000


def noise(path, seed, seconds=4):
    # Deterministic broadband fixtures. No speech, melody or external audio.
    data = np.random.default_rng(seed).uniform(-.08, .08, (SR * seconds, 2))
    sf.write(path, data, SR, subtype='FLOAT')
    return str(path)


@pytest.fixture
def scored(tmp_path):
    bg = noise(tmp_path / '独立配乐.wav', 39)
    voice = noise(tmp_path / '独立人声.wav', 11)
    return core.create_project(
        '分段配乐试验', fps=30, narration=voice, music=bg, music_db=-12, auto_sfx=False,
        script='这里需要提醒大家', captions=[dict(start=0, end=4, text='这里需要提醒大家')],
        scenes=[dict(id='main', frames=120, asset_id='clip', source_in=0)],
        cut_locks=dict(script=True, dialogue=True, captions=True, format=True))


def preflight(p, action='enable'):
    return sm.apply(p['id'], dict(expected_revision=p['revision'], action=action))


def commit(p, action='enable'):
    preview = preflight(p, action)
    result = sm.apply(p['id'], dict(expected_revision=p['revision'], action=action,
                                    check_id=preview['check_id'], dry_run=False))
    assert result['revision'] == p['revision'] + 1 and not result['dry_run']
    return core.get_project(p['id'])


def test_preflight_is_read_only_confirm_and_disable_each_require_a_new_token(scored):
    p = scored
    url = '/api/projects/'+p['id']+'/score-mix'
    body = dict(action='enable', expected_revision=0)
    preview = client.post(url,json=body).json()
    assert preview['dry_run'] and preview['changed'] == 1 and -6 <= preview['min_db'] < 0
    assert core.get_project(p['id']) == p
    for token in ('', 'other'):
        assert client.post(url,json=dict(body,dry_run=False,check_id=token)).status_code == 400
    assert core.get_project(p['id']) == p
    confirmed = dict(body, dry_run=False, check_id=preview['check_id'])
    assert client.post(url,json=confirmed).status_code == 200
    enabled = core.get_project(p['id'])
    assert sm.valid(enabled) and enabled['revision'] == 1
    assert enabled['score_automation']['sections'] == preview['sections']
    assert all(enabled[k]==v for k,v in p.items() if k not in ('versions','updated','revision'))
    assert client.post(url,json=confirmed).status_code == 400
    assert client.post(url,json=dict(confirmed,action='disable',expected_revision=1)).status_code == 400
    with pytest.raises(ValueError):
        preflight(enabled)
    assert core.get_project(p['id']) == enabled
    restored = commit(enabled,'disable')
    assert 'score_automation' not in restored and len(restored['versions']) == 2
    assert all(restored[k]==v for k,v in p.items() if k not in ('versions','updated','revision'))
    with pytest.raises(ValueError):
        preflight(restored,'disable')


@pytest.mark.parametrize('fields',[
    {'audio_mode':'mixed'},
    {'music':''},
    {'captions':[]},
    {'timing_estimated':True},
    {'scenes':[]},
    {'production':{'origin':'locked'}},
    {'sound_design':{'timeline_signature':'old'}},
    {'suspended_sound_design':{'pending':True}},
    {'listening':[dict(start=0,end=4)]},
])
def test_ineligible_timeline_cannot_be_enabled(scored, fields):
    p = dict(scored, **fields, id=core.uid())
    core.save_project(p)
    desc=sm.describe(p,score_plan.plan(p))
    assert not desc['available'] and desc['reason']
    with pytest.raises(ValueError):
        preflight(p)
    assert core.get_project(p['id'])==p


def test_replaced_source_invalidates_confirmation_even_with_same_project_revision(scored):
    old = preflight(scored)
    noise(Path(scored['music']),42,3)
    with pytest.raises(ValueError):
        sm.apply(scored['id'], dict(action='enable', expected_revision=0,
                                   check_id=old['check_id'], dry_run=False))
    assert core.get_project(scored['id'])==scored


def test_curve_stale_after_caption_music_or_timing_change_but_not_picture(scored):
    p=commit(scored)
    swap=deepcopy(p)
    swap['scenes'][0]['asset_id']='another'
    assert sm.valid(swap)
    for fields in [
        {'scenes':[dict(id='main',frames=119)]},
        {'captions':[dict(start=0,end=4,text='改动的字幕')]},
        {'listening':[dict(start=0,end=2)]},
        {'music':scored['narration']},
        {'audio_mode':'mixed'},
    ]:
        stale=dict(p,**fields)
        assert not sm.valid(stale)
        signal=np.ones((SR,2),np.float32)
        sm.attenuate(stale,signal)
        assert np.all(signal==1)
    noise(Path(p['music']),15,2)
    assert not sm.valid(p)
    desc=sm.describe(p,score_plan.plan(p))
    assert desc['active'] and not desc['current'] and desc['removable']
    assert 'score_automation' not in commit(p,'disable')


def test_envelope_smoothly_enters_cut_and_rejects_positive_gain(scored):
    p=commit(scored)
    sample=np.ones((4*SR,2),np.float32)
    sm.attenuate(p,sample)
    assert sample[0,0]==1 and .5<sample[-1,0]<1
    assert np.max(np.abs(np.diff(sample[:,0])))<.001
    assert np.array_equal(sample[:,0],sample[:,1])
    p['score_automation']['sections'][0]['db']=1
    with pytest.raises(ValueError):
        sm.attenuate(p,sample)


def mix(p,folder):
    folder.mkdir()
    result=render.audio_mix(p,Dummy(),folder)
    assert sf.info(result).frames == 4*SR
    return {f.stem:sf.read(f,dtype='float32',always_2d=True)[0]
            for f in [*folder.glob('stem_*.wav'),folder/'premix.wav',Path(result)]}


@pytest.mark.parametrize('segments',[False,True])
def test_real_renderer_only_lowers_music_and_preserves_audition_samples(scored,tmp_path,segments):
    p=scored
    clip=noise(tmp_path/'原声.wav',12)
    mic=noise(tmp_path/'试听.wav',13,1)
    p['assets']=[dict(id='clip',kind='video',path=clip,has_audio=True,audio_channels=2),
                 dict(id='mic',kind='audio',path=mic),
                 dict(id='bed',kind='audio',path=p['music'])]
    p['scenes'][0]['audio_enabled']=True
    p['listening']=[dict(start=1.5,end=2.5,source_in=0,asset_id='mic')]
    if segments:
        p['music']=''
        p['sound_design']={
            'origin':'agent_explicit','timeline_signature':sound_design.timeline_signature(p),
            'listening_signature':sound_design._h(p['listening']),
            'music_bindings':{'bed':core.fingerprint(p['assets'][2]['path'])},
            'music':dict(mode='segments',segments=[
                dict(asset_id='bed', start=0,end=4,source_in=0,gain_db=-3,fade_in=.05,fade_out=.1)]),
            'cues':[dict(scene_id='main',type='asset',asset_id='mic',source_in=0,seconds=.2,
                         offset=.6,gain_db=-12)]}
    p['id']=core.uid()
    core.save_project(p)
    baseline=mix(p,tmp_path/'before')
    enabled=commit(p)
    trial=mix(enabled,tmp_path/'after')
    curve=enabled['score_automation']['sections']
    assert curve[1]==dict(start=1.5,end=2.5,db=0)
    for name in ('stem_voice','stem_clip','stem_listening','stem_sfx'):
        assert np.array_equal(baseline[name],trial[name])
        if name!='stem_sfx' or segments:
            assert np.any(trial[name])
    # Compare actual tracks before master loudness normalization.
    original,lowered=baseline['stem_music'],trial['stem_music']
    assert np.any(original) and np.all(np.abs(lowered)<=np.abs(original)+1e-7)
    for row in (curve[0],curve[-1]):
        assert -6<=row['db']<0
        section=slice(round((row['start']+.45)*SR),round((row['end']-.15)*SR))
        assert np.any(lowered[section])
        np.testing.assert_allclose(lowered[section],original[section]*10**(row['db']/20),atol=1e-7)
    np.testing.assert_allclose(trial['premix']-baseline['premix'],lowered-original,atol=1e-7)
    listening=slice(int(1.5*SR),int(2.5*SR))
    assert not np.any(lowered[listening])
    assert np.array_equal(trial['mix'][listening],baseline['mix'][listening])
    disabled=commit(enabled,'disable')
    back=mix(disabled,tmp_path/'disabled')
    assert np.array_equal(baseline['premix'],back['premix'])


def test_priority_ducking_does_not_counteract_attenuation_or_lift_next_section(scored,tmp_path):
    p=scored
    p['id']=core.uid()
    p['music']=noise(tmp_path/'持续底噪.wav',47,8)
    voice=np.zeros((8*SR,2),dtype='float32')
    voice[:6*SR]=np.random.default_rng(29).uniform(-.02,.02,(6*SR,2))
    sf.write(p['narration'],voice,SR,subtype='FLOAT')
    p['music_db']=-6
    p['scenes'][0]['frames']=240
    p['captions']=[dict(start=0,end=6,text='这里需要提醒大家'),dict(start=6,end=8,text='开始动手')]
    p['sound_design']={
        'origin':'agent_explicit','timeline_signature':sound_design.timeline_signature(p),
        'listening_signature':sound_design._h([]),'ducking':'voice_priority',
        'music':dict(mode='selected'),'cues':[]}
    core.save_project(p)
    enabled=commit(p)
    assert enabled['score_automation']['sections'][-1]['db']==0
    tracks=[]
    for label,project in [('original',p),('attenuated',enabled)]:
        track=tmp_path/label
        track.mkdir()
        render.audio_mix(project,Dummy(),track)
        tracks.append(sf.read(track/'stem_music.wav',dtype='float32')[0])
    original,attenuated=tracks
    assert np.any(original) and np.any(attenuated)
    assert np.max(np.abs(attenuated)-np.abs(original))<1e-7
    np.testing.assert_allclose(original[7*SR:],attenuated[7*SR:],atol=1e-7)
    db=enabled['score_automation']['sections'][0]['db']
    np.testing.assert_allclose(original[SR:4*SR]*10**(db/20),attenuated[SR:4*SR],atol=1e-7)
