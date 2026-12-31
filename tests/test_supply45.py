from copy import deepcopy
import pytest

from backend import opening_story, source_schedule, supply45


def setup():
    first=dict(id=1,frames=60,recall=True,cues=[[0,60,"看镜头"]],
        intent=[dict(cue=0,direct=['person'])],alternates=['face','static'],
        opening=dict(pool=['face','static'],evidence=[dict(cue=0,roles=['person'],
                                                         kinds=['turn'],video=True,seconds=.7)]))
    second=dict(id=2,frames=60,cues=[[0,60,'回头']],recall=True,
                intent=[dict(cue=0,direct=['person'])],alternates=['face','other'])
    def asset():
        return dict(start=0,end=2,roles=['person'],
                    expressions=[dict(kind='turn',start=0,end=2,samples=12)])
    cfg=dict(edition=45,fps=30,min_frames=12,units=[first,second],
             assets=dict(face=asset(),other=asset(),static=dict(start=0,end=2,roles=['person'])))
    seg=[dict(id=i+1,shots=[[k,0,60,1,'still','cut']],labels=[],fx=[],music=[1,0,-19])
         for i,k in enumerate(['static','face'])]
    return cfg,seg


def propose(cfg,segments):
    alloc=supply45.Reservation(cfg,0,segments)
    rows=alloc.offer(cfg['units'][0],[dict(name='原稿',segment=segments[0])])
    return alloc,rows


def test_displace_only_after_vote():
    cfg,seg=setup()
    orig=deepcopy(seg)
    alloc,rows=propose(cfg,seg)
    assert len(rows)==2 and seg==orig and alloc.trace['moves']
    alloc.finish(seg[0],{},[[],[]])
    assert seg==orig and alloc.trace['status']=='declined'
    alloc,rows=propose(cfg,seg)
    best=rows[1]['segment']
    alloc.finish(best,{},[[],[]])
    seg[0]=best
    assert alloc.trace['status']=='applied'
    assert source_schedule._counts(cfg,seg)==(0,0)
    assert [s['shots'][0][0] for s in seg]==['face','other']
    assert opening_story.profile(cfg,cfg['units'][0],best)['matched']==1
    assert len(propose(cfg,seg)[1])==1


@pytest.mark.parametrize("flag",["locked","confirmed_fx","preserve_shots","events","labels","fx","reading","missing","alias"])
def test_protect_later_evidence(flag):
    cfg,seg=setup()
    if flag=='labels':
        seg[1]['labels']=[[0,60,'TR','tag','原有提示']]
    elif flag=='fx':
        seg[1]['fx']=[[5,'tap']]
    elif flag=='reading':
        cfg['assets']['face']['reading']=True
    elif flag=='missing':
        cfg['assets']['other']['expressions']=[]
    elif flag=='alias':
        cfg['assets']['other']['source_id']='face'
    else:
        cfg['units'][1][flag]=True
    orig=deepcopy(seg)
    assert len(propose(cfg,seg)[1])==1 and seg==orig


def test_reuse_distinct_tail_without_changing_locked_incoming():
    cfg,seg=setup()
    cfg['units'][1]['locked']=True
    cfg['assets']['face']['end']=4.5
    ev=cfg['assets']['face']['expressions'][0]
    ev['start']=1.1
    ev['end']=3
    alloc,rows=propose(cfg,seg)
    assert len(rows)==2 and not alloc.trace['moves']
    assert rows[1]['segment']['shots'][0][1]>=2


def test_no_offer_for_unverified_opening():
    cfg,seg=setup()
    cfg['assets']['face']['preview_ok']=False
    assert len(propose(cfg,seg)[1])==1
    cfg['assets']['face'].update(preview_ok=True, safe_range=[0,1.8])
    assert len(propose(cfg,seg)[1])==1
