from copy import deepcopy
from backend.continuity44 import edge,choose,shortlist,totals,check_render
import pytest


def fixture():
    cfg=dict(fps=30,assets={'a':{},'b':{},'trim':dict(source_id='a',source_offset=1)},
             units=[dict(frames=60,id=i) for i in (1,2)])
    def part(k,start=0):
        return dict(shots=[[k,start,60,1,'still','cut']],labels=[])
    def c(k,s,grade):
        return dict(name=k,penalty=0,blocked=False,relevance=95,score=s,
          panel42=dict(total=grade,sheet=k,grades=[5,5,grade-10]),
          content=dict(missed=[],conflicts=0))
    rows=[dict(reasons=[],candidates=[c('初剪',95,14),c('复审',99,14)]) for _ in range(2)]
    pairs=[(dict(segments=[part('b'),part('a',.25)]),),(dict(segments=[part('a'),part('a',.25)]),)]
    return cfg,pairs,rows


def test_intervals():
    cfg,pairs,rows=fixture()
    seq=pairs[1][0]['segments']
    assert totals(cfg,seq)==(52,[0,52])
    seq[1]['shots'][0][0]='trim'
    assert edge(cfg,*seq,cfg['units'][1])==22
    seq[1]['shots'][0][3]=.75
    assert edge(cfg,*seq,cfg['units'][1])==30
    cfg['units'][1]['reuse_ok']=['trim']
    assert totals(cfg,seq)==(0,[0,0])


def test_replay_beats_independent_winner_but_cannot_unlock():
    cfg,pairs,rows=fixture()
    original=deepcopy(pairs)
    order,segs=choose(cfg,pairs,rows,[[0,1],[0,1]],[1,1])
    assert order==[0,1] and pairs==original
    assert rows[1]['continuity44']['overlap']==0
    assert choose(cfg,pairs,rows,[[1],[1]],[1,1])[0]==[1,1]


def test_blocked_and_missed_never_rescued():
    for attr in ('blocked','missed','conflict','score','relevance'):
        cfg,pairs,rows=fixture()
        old=rows[0]['candidates'][0]
        if attr=='blocked':old['blocked']=True
        if attr=='missed':old['content']['missed']=['feature']
        if attr=='conflict':old['content']['conflicts']=1
        if attr=='score':old['score']=90
        if attr=='relevance':old['relevance']=85
        assert choose(cfg,pairs,rows,[[0,1],[1]],[1,1])[0]==[1,1]


def test_regression_and_inconsistent_claim():
    cfg,pairs,rows=fixture()
    rows[0]['candidates'][0]['panel42']['total']=15
    order,seq=choose(cfg,pairs,rows,[[0,1],[1]],[1,1])
    assert order==[0,1] and rows[0]['continuity44']['protected']
    rows[1]['continuity44']['after']=1234
    with pytest.raises(ValueError,match='跨段'):
        check_render(cfg,dict(segments=seq),[(r,{}) for r in rows],'missing.mp4')
