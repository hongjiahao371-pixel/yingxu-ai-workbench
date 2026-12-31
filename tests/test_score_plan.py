"""Cue-sheet planning should be explainable without playback or a model."""
from copy import deepcopy
import json
import pytest
from backend import score_plan, sound_design


def cue(a,b,text):
    return dict(start=a,end=b,text=text)


def project(lengths, captions, **params):
    return dict(fps=30,scenes=[dict(id=str(i),frames=round(t*30)) for i,t in enumerate(lengths)],
                captions=captions,**params)


def test_content_turns_use_original_cues_and_keep_script_and_timeline():
    caps=[
        cue(.2,3,'很多人都来问我'),cue(3.1,6.7,'这些版本有什么区别'),
        cue(7,10.5,'新的问题又来了'),cue(10.6,14,'使用成本太高'),
        cue(15,18,'换个思路'),cue(18.2,22,'这一次我们自己动手'),
        cue(23,26,'测试结果成功了'),cue(26.2,31,'终于可以松一口气'),
        cue(31,34,'需要提醒大家'),cue(34.1,39,'这里只适合室内'),
        cue(39,41,'感谢收看'),
    ]
    p=project([3,5,15,4,6,10],caps,script='保持次序',cut_locks={'dialogue':True})
    before=deepcopy(p)
    result=score_plan.plan(p)
    assert p==before
    rows=result['sections']
    assert [(r['kind'],r['start']) for r in rows]==[
        ('intro',0),('problem',7),('idea',15),('proof',23),('caution',31),('outro',39)]
    assert rows[-1]['end']==43
    assert rows[3]['energy']>rows[4]['energy'] and rows[3]['cue']==caps[6]['text']
    assert all(r['energy'] in range(101) and r['reason'] and r['action'] for r in rows)
    assert all(r['end']==s['start'] for r,s in zip(rows,rows[1:]))
    assert rows[0]['anchor']==.2 and rows[0]['cuts']==2
    assert result['coverage_state']=='not_selected' and all(r['music_pct']==0 for r in rows)


def test_protected_listening_is_an_exact_boundary_even_across_captions():
    p=project([2,2,2,2,2],[cue(0,10,'甲乙丙丁戊己庚辛壬癸')],
              listening=[dict(start=2,end=4),dict(start=3,end=6.0054),dict(start=12,end=14)])
    rows=score_plan.plan(p)['sections']
    assert [(r['start'],r['end']) for r in rows]==[(0,2),(2,6.0054),(6.0054,10)]
    assert [r['cuts'] for r in rows]==[1,3,2]
    assert [r['density'] for r in rows]==[1,0,1]
    assert rows[1]['kind']=='listen' and rows[1]['energy']==0 and not rows[1]['cue']


def test_scene_speed_and_cue_density_reduce_busy_arrangement():
    text='一共有十二个选项'
    base=score_plan.plan(project([7],[cue(0,7,text*4)]))['sections'][0]
    dense=score_plan.plan(project([7],[cue(0,7,text*8)]))['sections'][0]
    fast=score_plan.plan(project([1]*7,[cue(0,7,text*4)]))['sections'][0]
    assert dense['energy']<base['energy'] and '信息较密' in dense['reason']
    assert fast['energy']<base['energy'] and '切换频繁' in fast['reason']


def test_only_subtitles_do_not_imply_silence_or_music_placement():
    rows=[cue(10,12,'怎么回事'),cue(4.75,5.8,'刚刚出发'),cue(10,12,'怎么回事')]
    out=score_plan.plan({'captions':rows})
    assert out['coverage_state']=='no_timeline' and out['duration']==12
    assert all(s['cuts']==0 and s['music_pct'] is None for s in out['sections'])
    breaks=[s for s in out['sections'] if s['kind']=='break']
    assert [(s['start'],s['end']) for s in breaks]==[(0,4.75),(5.8,10)]
    assert all('需回听' in s['reason'] and s['anchor'] is None for s in breaks)
    assert out['sections'][-1]['density']==2


@pytest.mark.parametrize('mode,expected',[
    ('mixed','embedded_mix_unverified'),('outdated','stale'),
    ('suspended','suspended'),('missing','missing_source')])
def test_never_claim_current_music_coverage_on_unverified_input(mode,expected,tmp_path):
    p=project([4],[cue(0,4,'准备开始了')])
    if mode=='mixed':
        p['audio_mode']='mixed'
    elif mode=='outdated':
        p['sound_design']={'timeline_signature':'no longer valid','music':{'mode':'segments'}}
    elif mode=='suspended':
        p['suspended_sound_design']={'music':'待恢复'}
    else:
        p['music']=str(tmp_path/'missing.wav')
    result=score_plan.plan(p)
    assert result['coverage_state']==expected
    assert result['sections'][0]['music_pct'] is None


def test_authored_music_or_silence_respect_sound_coverage(monkeypatch):
    p=project([10],[cue(0,10,'讲一下操作')],sound_design={
        'music':dict(mode='segments',segments=[dict(start=2,end=5),dict(start=4,end=6)])})
    monkeypatch.setattr(sound_design,'current_design',lambda project:project['sound_design'])
    assert score_plan.plan(p)['sections'][0]['music_pct']==40
    p['sound_design']['music']={'mode':'none'}
    result=score_plan.plan(p)
    assert result['coverage_state']=='intentionally_none' and result['sections'][0]['energy']==0


def test_missing_caption_timing_does_not_invent_speech():
    p=project([10],[None,{},cue(-2,3,'早于开始'),cue(4,3,'倒置'),
                    cue(2,float('nan'),'无效'),cue(0,5,'……')],script='请勿根据字数猜时间')
    r=score_plan.plan(p)
    assert not r['sections'] and '定时字幕' in r['scope']
    json.dumps(r,allow_nan=False)


def test_pause_and_long_lectures_do_not_chop_each_caption():
    caps=[cue(i*2,i*2+1.9,'介绍实验过程') for i in range(70)]
    caps[5]=cue(10,10.2,'第一组')
    r=score_plan.plan(project([140],caps))
    rows=r['sections']
    assert 3<=len(rows)<=7
    assert rows[1]['start']==12
    assert all(0<=s['start']<s['end']<=140 for s in rows)


def test_audio_boundaries_follow_fractional_fps_and_ignore_off_timeline_text():
    p=project([1],[cue(5,12,'这句已剪掉')])
    p['fps']=30000/1001
    p['scenes'][0]['frames']=31
    assert not score_plan.plan(p)['sections']
    p['captions']=[cue(0,2,'短片')]
    row=score_plan.plan(p)['sections'][0]
    assert row['end']==31/p['fps']
    assert row['density']==1
