from copy import deepcopy
import pytest
from backend import source_reuse as sr, auto_director as ad


def case(n=2):
    video=dict(start=0,end=10,roles=['demo'])
    cfg=dict(fps=30,min_frames=15,max_shots=6,edition=33,
        assets={'x':video,'y':dict(video),'z':dict(video,still=True,end=0)},
        units=[dict(id=i,frames=60,cues=[[0,60,'示范']],needs=[],story=[dict(cue=0,roles=['demo'])])for i in range(n)])
    seg=[dict(id=i,shots=[['x',0,60,1,'still','cut']],fx=[],labels=[],focus=[],music=[1,0,-21])for i in range(n)]
    return cfg,seg


def test_union_overlapping_owners_speed_and_source_offsets():
    cfg,segs=case(4)
    segs[1]['shots'][0][1]=1
    cfg['assets']['y'].update(source_id='x',source_offset=1)
    segs[2]['shots'][0][:4]=['y',0,60,2]
    segs[3]['shots'][0][:4]=['x',5,60,.75]
    info=sr.measure(cfg,segs)
    assert [r['overlap_frames']for r in info]==[0,30,30,0]
    assert len(info[2]['items'][0]['earlier'])==2


def test_same_unit_repeat_and_deliberate_reprise():
    cfg,s=case()
    s[0]['shots']=[['x',0,30,1,'still','cut'],['x',0,30,.6,'still','cut']]
    cfg['units'][1]['reuse_ok']=['x']
    r=sr.measure(cfg,s)
    assert r[0]['overlap_frames']==30 and r[0]['flags'][0]['frame']==30
    assert r[1]['allowed_frames']==30 and r[1]['overlap_frames']==0


def test_preserve_lock_and_reserve_evidence():
    cfg,segments=case()
    cfg['units'][1]['locked']=True
    src=deepcopy(segments)
    out,rep=sr.refine(cfg,segments)
    assert src==segments and out[1]==src[1] and out[0]!=src[0]
    assert sum(x['saved_frames']for x in rep)==60
    assert not any(x['overlap_frames']for x in rep)
    cfg['units'][0]['beats']=[dict(text='短动作',range=[0,60],min=30,assets=['x'],source_by_asset={'x':[0,2]})]
    second,review=sr.refine(cfg,segments)
    assert second==segments and review[1]['overlap_frames']==60


def test_explicit_alternate_only_and_no_fabricated_roles():
    cfg,s=case()
    cfg['assets']['x']['end']=2
    cfg['units'][0].update(recall=True,alternates=['y'],forbid=['y'])
    cfg['units'][1]['preserve_shots']=True
    assert sr.refine(cfg,s)[0]==s
    cfg['units'][0]['forbid']=[]
    assert sr.refine(cfg,s)[0][0]['shots'][0][0]=='y'
    cfg['assets']['y']['roles']=['other']
    assert sr.refine(cfg,s)[0]==s


def test_still_and_screen_repetitions_are_reported():
    cfg,segs=case()
    for seg in segs:seg['shots'][0][0]='z'
    cfg['assets']['z']['reading']=True
    assert sr.measure(cfg,segs)[1]['overlap_frames']==60
    assert sr.refine(cfg,segs)[0]==segs


def test_edition33_preserves_selected_digest_and_locks():
    from backend.revision_review import digest
    cfg,s=case()
    cfg['units'][1]['locked']=True
    plan={'segments':s}
    out,r=ad.decide(cfg,plan)
    assert out['segments'][1]==s[1] and r['result']==digest(out)
    assert out['segments'][0]!=s[0]
    assert r['engine']=='0.33'
    for row,seg in zip(r['sections'],out['segments']):
        assert [x['sha256']for x in row['narrative']['choices'] if x['selected']]==[digest(seg)]
        assert set(row['continuity'])=={'emotion','action','reuse'}
    cfg['edition']=32
    out,r=ad.decide(cfg,plan)
    assert 'continuity' not in r['sections'][0]
