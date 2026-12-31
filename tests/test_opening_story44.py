from copy import deepcopy
from pathlib import Path
import pytest
from backend import opening_story as story, performance_cut


def setup_cut():
    assets={}
    for k,roles,kind in [('wide',['part'],'pan'),('blank',['hand'],'hold'),
                         ('reveal',['part'],'rotate'),('measure',['hand','ruler'],'check'),
                         ('finished',['end'],'result')]:
        assets[k]=dict(start=0,end=9,roles=roles,expressions=[
            dict(kind=kind,start=2,end=5,samples=15,peak=[2.4,2.9])])
    u=dict(id=1,frames=180,recall=True,alternates=list(assets),
        opening=dict(turn=120,life_roles=['hand'],turn_roles=['end'],evidence=[
            dict(cue=0,kinds=['rotate'],seconds=1,video=True),
            dict(cue=1,roles=['hand','ruler'],kinds=['check'],seconds=1,video=True),
            dict(cue=2,roles=['end'],seconds=1)]),
        cues=[[i*60,(i+1)*60,k] for i,k in enumerate(['外观','尺寸','结果'])],
        intent=[dict(cue=i,direct=[k]) for i,k in enumerate(['part','hand','end'])])
    s=dict(id=1,shots=[[k,2,60,1,'still','cut'] for k in ('wide','blank','finished')],
           labels=[],fx=[],music=[1,0,-18],focus=[])
    return dict(fps=30,edition=44,min_frames=12,max_shots=6,units=[u],assets=assets),u,s


def test_multi_cue_trial_uses_only_current_material():
    cfg,u,s=setup_cut()
    before=deepcopy((cfg,u,s))
    opts=story.options(cfg,u,s,s)
    assert 2<=len(opts)<=3 and opts[0]['segment']==s
    assert story.profile(cfg,u,opts[1]['segment'])['matched']==3
    assert opts[1]['segment']['shots'][-1]==s['shots'][-1]
    assert (cfg,u,s)==before
    assert len(story.options(cfg,dict(u,locked=True),s,s))==1
    s['labels']=[[61,116,'TL','tag','尺寸']]
    assert all(o['segment']['shots'][1]==s['shots'][1] for o in story.options(cfg,u,s,s))


def test_same_shot_peak_and_role_overlap_required():
    cfg,u,s=setup_cut()
    shot=s['shots'][1]
    shot[0]='measure'
    def check():
        return story.profile(cfg,u,s)['cues'][1]
    assert check()['ok']
    shot[1]=3
    assert not check()['ok']
    shot[1]=2
    a=cfg['assets']['measure']
    a['role_bounds']={'ruler':[2,2.9]}
    assert check()['frames']==27 and not check()['ok']
    a.update(still=True)
    assert not check()['ok']


@pytest.mark.parametrize('marks,replace', [([5,4,5],True),([5,5,4],False),(None,False)])
def test_protected_take_replaced_only_when_review_supports_it(marks,replace):
    cfg,u,s=setup_cut()
    class Panel:
        def review(self,cfg,units,paths,opening):
            return [[dict(total=sum(g),grades=g,reason='画面复核')
                     for g in [[5,4,5],marks,[5,4,5]][:len(paths)]]]
    def render(cfg,u,trial,i):
        return dict(frames=u['frames'],motion=1,brightness=125,detail=30,file=str(i))
    render.directory=Path('.')
    render.panel=Panel() if marks else None
    chosen,trace,note=performance_cut.choose(cfg,u,s,s,render,[])
    if marks:
        assert trace['candidates'][0]['protected']
        assert bool(trace['selected'])==replace
    else:
        assert '实片复评各项未降' not in trace['decision']
    assert len(trace['candidates'])<=3 and note['text']
    if replace:
        assert story.profile(cfg,u,chosen)['matched']==3
