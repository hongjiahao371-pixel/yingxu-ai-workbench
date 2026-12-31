import json
from copy import deepcopy
from pathlib import Path
import pytest

from backend import aesthetic_review as ar, auto_director as ad, revision_review as rr


def photos(left=19):
    cfg=dict(edition=34,fps=30,min_frames=15,max_shots=6,assets={
        k:dict(start=0,end=0,still=True,roles=[k]) for k in 'abc'},
        units=[dict(id=1,frames=134,cues=[[0,60,'开始'],[60,134,'然后']],needs=[])])
    plan={'segments':[dict(id=1,shots=[['a',0,left,1,'in','cut'],['b',0,134-left,1,'still','cut']],
                           music=[1,0,-19],labels=[],fx=[],focus=[])]}
    return cfg,plan


def test_dwell_and_consistent_comparison():
    cfg,src=photos()
    saved=deepcopy(src)
    out,r=ad.decide(cfg,src)
    assert src==saved and r['engine']=='0.34' and r['result']==rr.digest(out)
    assert sum(x[2] for x in out['segments'][0]['shots'])==134
    assert min(x[2] for x in out['segments'][0]['shots'])>=36
    s=r['sections'][0];review=s['aesthetics']
    assert review['chosen']['score']>review['proposed']['score']
    assert [c['plan'] for c in s['narrative']['choices'] if c['selected']]==out['segments']


def test_locks_and_intentional_montage():
    cfg,p=photos()
    for flag in ('locked','montage','preserve_shots'):
        cfg['units'][0][flag]=True
        assert ad.decide(cfg,p)[0]['segments'][0]['shots']==p['segments'][0]['shots']
        del cfg['units'][0][flag]


def test_first_cut_fallback_and_readonly_inspection():
    cfg,p=photos()
    prior=photos(64)[1]
    snap=deepcopy(prior)
    out,r=ad.decide(cfg,p,prior)
    assert out==snap==prior
    row=r['sections'][0]
    assert row['aesthetics']['decision']=='保留初剪' and r['previous']==rr.digest(prior)
    read=ar.inspect(cfg,out,rr.evaluate(cfg,out)[1])
    assert read['sections'][0]['aesthetics']['chosen']==row['aesthetics']['chosen']
    with pytest.raises(ValueError):ar.inspect(cfg,p,read)


def test_no_trading_required_story_for_better_pacing():
    cfg,p=photos()
    cfg['units'][0].update(story=[dict(cue=0,roles=['a']),dict(cue=1,roles=['b'])],
                           cues=[[0,19,'开始'],[19,134,'然后']])
    out,r=ad.decide(cfg,p)
    assert out['segments'][0]['shots'][0][2]==19
    assert r['sections'][0]['aesthetics']['rejected']>0


def test_no_resurrecting_forbidden_media_or_mismatched_ids():
    cfg,p=photos()
    prior=photos(62)[1]
    prior['segments'][0]['shots'][1][0]='c'
    cfg['units'][0]['forbid']=['c']
    with pytest.raises(ValueError):ad.decide(cfg,p,prior)
    cfg['units'][0]['forbid']=[]
    prior['segments'][0]['id']=2
    with pytest.raises(ValueError):ad.decide(cfg,p,prior)


def test_slack_only_if_explicit_full_motion_and_same_voice():
    path=Path(__file__).parents[1]/'examples/revision34'
    load=lambda k:json.loads((path/(k+'.json')).read_text('utf8'))
    cfg=load('schema');p=load('draft')
    soft,r=ad.decide(cfg,p)
    u=cfg['units'][0]
    ev=r['sections'][0]['continuity']['action']['events']
    assert all(e['complete'] and abs(e['delta'])<=2 for e in ev)
    assert max(e['speed'] for e in ev)<1.6
    u.pop('motion_slack')
    _,r=ad.decide(cfg,p)
    assert all(e['delta']==0 for e in r['sections'][0]['continuity']['action']['events'])
    u['motion_slack']=3
    with pytest.raises(ValueError):ad.decide(cfg,p)


def test_replace_inferior_prior_and_keep_new_sound():
    cfg,old=photos()
    new=photos(63)[1]
    new['segments'][0]['fx']=[[60,'tap']]
    best,r=ad.decide(cfg,new,old)
    assert best['segments'][0]['fx']==[[60,'tap']]
    assert r['sections'][0]['aesthetics']['decision']=='采用修订'


def test_reading_and_preserve_approved_alternates_only():
    cfg,p=photos()
    cfg['units'][0]['recall']=True
    cfg['assets']['b']['reading']=True
    p['segments'][0]['shots'][1][4]='tight'
    a,r=ad.decide(cfg,p)
    assert all(x[0] in ['a','b'] for x in a['segments'][0]['shots'])
    assert a['segments'][0]['shots'][1][4]=='still'
    assert a['segments'][0]['shots'][1][2]>=102
