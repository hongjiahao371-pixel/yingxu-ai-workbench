"""Replay is an edge property, not an intrinsic flaw in either adjacent segment."""
from copy import deepcopy
import pytest
from backend import continuity44 as cuts, quality46 as quality, revision_media
from backend import narrative_selection, auto_director


def fixture(a='aa', b='bb', total=0, seam=0):
    n=len(a)
    units=[dict(id=i+1,frames=60,cues=[[0,60,'主体']]) for i in range(n)]
    cfg=dict(edition=46,fps=30,min_frames=10,max_shots=6,units=units,
             assets={k:dict(start=0,end=2,roles=['subject']) for k in a+b})
    def plan(keys):
        return dict(segments=[dict(id=i+1,shots=[[k,0,60,1,'still','cut']],labels=[],
                                fx=[],focus=[],music=[1,0,-20]) for i,k in enumerate(keys)])
    parts=[plan(a),plan(b)]
    metrics=dict(reading=0,opening=[],errors=[],actions=[],missing=[],conflicts=0,
                 black=0,stalls=0,lag=0,hits=0,tests=0)
    body=dict(format=1,brief=quality.brief(cfg),sections=[metrics]*n,title='参考',video='old',
              edges=[0]+[seam]*(n-1),total=total)
    cfg['quality_reference']=dict(body=body,checksum=quality.digest(body))
    def item(name):
        return dict(name=name,score=92,blocked=False,penalty=0,relevance=100,
                    content=dict(missed=[],conflicts=0))
    rows=[dict(candidates=[item('初剪'),item('复审')],reasons=[]) for _ in units]
    return cfg,parts,rows


def measured(cfg,plan,monkeypatch):
    def row():
        return dict(blocked=False,penalty=0,flags=[],
                    metrics=dict(black_frames=0,stall_frames=0,voice_lag_ms=0),
                    content=dict(samples=1,conflicts=0,missed=[],cue_hits=[],uncertain=0,
                                 screen_samples=[],action_windows=[]))
    proof=dict(sha256='video',size=[640,360],sections=[row() for _ in cfg['units']])
    monkeypatch.setattr(revision_media,'fingerprint',lambda _:proof['sha256'])
    quality.evaluate_render(cfg,plan,proof,'unused')
    return proof


def vote(cfg,parts,rows,eligible=None):
    n=len(rows)
    return cuts.choose(cfg,[(p,) for p in parts],rows,eligible or [[0,1]]*n,[0]*n)


def test_both_drafts_exceed_edge_floor_but_cross_cut_is_safe(monkeypatch):
    cfg,parts,rows=fixture(total=60)
    for p in parts:
        proof=measured(cfg,p,monkeypatch)
        assert proof['schedule46']['edges']==[0,60]
        assert not any(c['blocked'] for c in proof['sections'])
        # The same render is rejected as a finished film.
        report=dict(sections=deepcopy(rows))
        assert quality.conclude(cfg,p,report,proof)
        assert report['sections'][1]['quality46']['blocked'] and report['gate46']['blocked']
    order,seq=vote(cfg,parts,rows)
    assert order[0]!=order[1]
    combined=dict(segments=seq)
    assert quality.conclude(cfg,combined,dict(sections=rows),measured(cfg,combined,monkeypatch))==[]


def test_non_adjacent_total_is_checked_on_actual_selection():
    cfg,parts,rows=fixture('aca','bcb')
    order,seq=vote(cfg,parts,rows)
    assert order[0]!=order[2] and cuts.totals(cfg,seq)==(0,[0,0,0])
    with pytest.raises(ValueError,match='重放'):
        vote(cfg,parts,rows,[[0],[0],[0]])


def test_high_rank_cannot_override_budget_or_revive_blocked_options():
    cfg,parts,rows=fixture()
    for row in rows:
        for idx,c in enumerate(row['candidates']):
            c['panel42']=dict(sheet=str(idx),total=14-idx,grades=[5,5,4-idx])
    assert vote(cfg,parts,rows)[0] in ([0,1],[1,0])
    for row in rows:
        row['candidates'][1]['blocked']=True
    with pytest.raises(ValueError,match='重放'):
        vote(cfg,parts,rows)


def test_dual_screen_passes_mixed_sequence_to_composition(monkeypatch):
    cfg,parts,rows=fixture()
    first,second=parts
    a,ar=auto_director.decide(cfg,first)
    b,br=auto_director.decide(cfg,second,a)
    assert cuts.totals(cfg,a['segments'])[0]==cuts.totals(cfg,b['segments'])[0]==60
    monkeypatch.setattr(narrative_selection,'_verify',
                        lambda c,pair:measured(c,pair[0],monkeypatch))
    chosen,report=narrative_selection.choose(cfg,(a,ar,'a'),(b,br,'b'))
    assert cuts.totals(cfg,chosen['segments'])==(0,[0,0])
    assert all(z['screening']['continuity44']['overlap']==0 for z in report['sections'])


def test_six_sections_find_safe_low_ranked_path_and_reject_weak_substitute():
    # Every position permits two takes. Only the combined source intervals
    # decide whether earlier uses conflict with the last two choices.
    cfg,pairs,rows=fixture('abcdab','efcdef')
    for row in rows:
        row['candidates'][0]['score']+=4
    order,seq=vote(cfg,pairs,rows)
    assert len(order)==6 and cuts.totals(cfg,seq)==(0,[0]*6)
    for row in rows:
        row['candidates'][1]['score']-=20
    with pytest.raises(ValueError,match='重放'):
        vote(cfg,pairs,rows)
