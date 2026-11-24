import copy
from pathlib import Path
import numpy as np
import pytest
import soundfile as sf
from backend import core, sound_coverage as coverage, editorial, delivery, production_build, render
from test_sound_tools import p, plan, call, Dummy


def read(p, **kw):
    return call('sound_read', dict(project_id=p['id'], section='coverage', **kw))


def test_unselected_gaps_have_scene_and_caption_context_with_pagination(p):
    p['captions'] = [dict(start=0, end=2, text='第一段'), dict(start=13, end=16, text='总结')]
    core.save_project(p)
    first = read(p, limit=1)
    assert first['state'] == 'not_selected' and first['total'] == 2
    assert first['required_seconds'] == 6 and first['uncovered_seconds'] == 6
    assert first['items'] == [dict(start=0, end=3, seconds=3, scene_ids=['a'], scene_count=1, caption_excerpt='第一段')]
    second = read(p, offset=first['next_offset'], limit=1)
    assert second['items'][0]['scene_ids'] == ['b'] and second['items'][0]['caption_excerpt'] == '总结'
    assert second['next_offset'] is None and first['listening_windows'] == [dict(start=3, end=13, seconds=10)]
    assert core.get_project(p['id']) == p


def test_partial_plan_reports_exact_hole_and_every_entry_point_agrees(p):
    args = plan(p)
    args['music']['segments'][1]['start'] = 14
    saved = call('sound_plan', args)
    q = core.get_project(p['id']); result = read(q)
    assert result['items'][0]['start'] == 13 and result['items'][0]['end'] == 14
    assert result['covered_seconds'] == 5 and result['coverage_ratio'] == pytest.approx(5/6)
    expected = saved['coverage']
    assert call('sound_read', dict(project_id=q['id']))['coverage'] == expected
    assert editorial.quality_report(q)['music_coverage'] == expected
    assert production_build.preflight(q)['music_coverage'] == expected
    flow = delivery.workflow_read(dict(project_id=q['id']))
    assert flow['music_coverage'] == expected and any('section=coverage' in s for s in flow['next_steps'])


def test_overlapping_listening_windows_are_unioned_and_clipped(p):
    p['listening'] = [dict(start=-1,end=4), dict(start=3,end=8), dict(start=7,end=20)]
    r = coverage.report(p)
    assert r['listening_windows'] == [dict(start=0,end=16,seconds=16)]
    assert r['gap_count'] == 0 and r['required_seconds'] == 0 and r['coverage_ratio'] is None


def test_fades_and_one_sample_holes_are_not_rounded_into_missing_sections(p):
    args = plan(p); args['music']['segments'][1]['start'] = 13 + 1/48000
    call('sound_plan',args); r = read(p)
    assert r['gap_count'] == 1 and r['uncovered_seconds'] == 1/48000
    assert r['items'][0]['start'] == 13
    call('sound_plan', plan(core.get_project(p['id'])))
    r = read(p)
    assert r['gap_count'] == 0 and r['coverage_ratio'] == 1


def test_selected_short_track_loops_but_listening_stays_exempt(p,tmp_path):
    short = tmp_path/'short.wav'; sf.write(short, np.ones((4800,2))*.01, 48000)
    p['music'] = str(short); core.save_project(p)
    r = read(p)
    assert r['covered_seconds'] == 6 and r['coverage_ratio'] == 1 and r['total'] == 0


def test_explicit_none_and_mixed_do_not_invent_music_missing_claims(p):
    call('sound_plan',plan(p,music=dict(mode='none')))
    r = read(p)
    assert r['state'] == 'intentionally_none' and r['gap_count'] == 0 and r['coverage_ratio'] is None
    q = core.get_project(p['id']); q['audio_mode'] = 'mixed';core.save_project(q)
    r = read(q)
    assert r['state'] == 'embedded_mix_unverified' and r['covered_seconds'] is None and r['gap_count'] is None
    assert not r['issues']


@pytest.mark.parametrize('change', ['timeline','source','suspend'])
def test_invalid_or_suspended_sound_does_not_claim_full_coverage(p,change):
    call('sound_plan',plan(p));q=core.get_project(p['id'])
    if change=='timeline':
        q['scenes'][0]['source_in']=1;core.save_project(q)
    elif change=='source':
        Path(q['assets'][0]['path']).write_bytes(b'changed')
    else:
        call('sound_plan',dict(project_id=q['id'],expected_revision=q['revision'],action='suspend',cues=[]))
    r=read(p)
    assert r['state'] == ('suspended' if change=='suspend' else 'stale')
    assert r['coverage_ratio'] is None and r['gap_count'] is None


def test_missing_selected_source_blocks_before_render_and_dry_run_is_atomic(p,tmp_path):
    p['music']=str(tmp_path/'missing.wav');core.save_project(p)
    r=editorial.quality_report(p)
    assert any(i.get('code')=='music_source_missing' and i['severity']=='error' for i in r['issues'])
    result=call('sound_plan',plan(p,dry_run=True))
    assert result['coverage']['coverage_ratio']==1 and core.get_project(p['id'])==p


def test_repair_from_gap_restores_music_and_preserves_real_effects_and_listening(p,tmp_path):
    args=plan(p);args['music']['segments']=args['music']['segments'][:1]
    call('sound_plan',args);before=core.get_project(p['id'])
    first=tmp_path/'before';first.mkdir();render.audio_mix(before,Dummy(),first)
    r=read(p);assert r['items'][0]['scene_ids']==['b']
    old=call('sound_read',dict(project_id=p['id']))['design']
    music=dict(mode='segments',segments=[])
    for gap in r['items']:
        music['segments'].append(dict(asset_id='musicB',start=gap['start'],end=gap['end'],source_in=2))
    call('sound_plan',dict(project_id=p['id'],expected_revision=before['revision'],action='fill_gaps',cues=[],music=music))
    after=core.get_project(p['id']);second=tmp_path/'after';second.mkdir();render.audio_mix(after,Dummy(),second)
    assert after['sound_design']['cues']==old['cues']
    assert after['sound_design']['music']['segments'][0]==old['music']['segments'][0]
    assert read(p)['coverage_ratio']==1
    for name in ('voice','sfx','listening'):
        a, rate_a=sf.read(first/f'stem_{name}.wav');b, rate_b=sf.read(second/f'stem_{name}.wav')
        assert rate_a==rate_b and np.array_equal(a,b)
    music0,sr=sf.read(first/'stem_music.wav');music1,_=sf.read(second/'stem_music.wav')
    assert not np.any(music0[13*sr:]) and np.any(music1[14*sr:15*sr])
    assert not np.any(music1[3*sr:13*sr])
    assert np.array_equal(music0[:3*sr],music1[:3*sr])


@pytest.mark.parametrize('span', [(2,3),(3,5),(12,14)])
def test_gap_only_edit_rejects_existing_music_and_listening(p,span):
    args=plan(p);args['music']['segments']=args['music']['segments'][:1]
    call('sound_plan',args);before=core.get_project(p['id'])
    with pytest.raises(ValueError,match='缺口'):
        call('sound_plan',dict(project_id=p['id'],expected_revision=before['revision'],action='fill_gaps',cues=[],
            music=dict(mode='segments',segments=[dict(asset_id='musicB',start=span[0],end=span[1])])))
    assert core.get_project(p['id'])==before


def test_gap_only_edit_dry_run_and_conflict_preserve_original(p):
    args=plan(p);args['music']['segments']=args['music']['segments'][:1]
    call('sound_plan',args);before=core.get_project(p['id'])
    fill=dict(project_id=p['id'],expected_revision=before['revision'],action='fill_gaps',cues=[],
        music=dict(mode='segments',segments=[dict(asset_id='musicB',start=13,end=16)]))
    assert call('sound_plan',dict(fill,dry_run=True))['coverage']['gap_count']==0
    assert core.get_project(p['id'])==before
    with pytest.raises(ValueError,match='音效'):call('sound_plan',dict(fill,cues=before['sound_design']['cues']))
    call('sound_plan',fill);after=core.get_project(p['id'])
    with pytest.raises(ValueError,match='版本'):call('sound_plan',fill)
    assert core.get_project(p['id'])==after


def test_gap_only_edit_does_not_override_intentional_none(p):
    call('sound_plan',plan(p,music=dict(mode='none')));q=core.get_project(p['id'])
    with pytest.raises(ValueError,match='有效'):
        call('sound_plan',dict(project_id=p['id'],expected_revision=q['revision'],action='fill_gaps',cues=[],
            music=dict(mode='segments',segments=[dict(asset_id='musicB',start=0,end=3)])))
    assert core.get_project(p['id'])==q


@pytest.mark.parametrize('kind',['preview','render','timeline_preview'])
def test_export_inspection_cannot_accidentally_start_another_render(p,kind):
    from backend import agent_api
    calls=[]
    with pytest.raises(ValueError,match='重新生成'):
        agent_api.execute('run_job',dict(project_id=p['id'],kind=kind,export_id='existing'),lambda *args:calls.append(args))
    assert calls==[]
