from copy import deepcopy
import pytest
from examples import check_focus, opening_supply


def doc():
    cfg = dict(fps=30, edition=44, units=[
        dict(id=1, cues=[[0,60,"第一句"], [60,90,"第二句"]],
             opening=dict(evidence=[dict(cue=0, kinds=["turn"], seconds=.5, video=True)]),
             alternates=["face","still"],frames=90),
        dict(id=2,cues=[[0,60,"成品"]],frames=60)],
        assets=dict(face=dict(start=0,end=3,roles=["host"],
                         expressions=[dict(kind="turn",start=0,end=1.5,samples=8)]),
                    still=dict(start=0,end=0,roles=["host"],still=True)))
    plan = dict(segments=[
        dict(id=1,shots=[["still",0,60,1,"still","cut"],["still",0,30,1,"still","cut"]],
             focus=["第一","一句第","第一","第二句"]),
        dict(id=2,shots=[["face",0,60,1,"still","cut"]])])
    return cfg, plan


def test_later_use_isolated_without_new_render():
    cfg, plan=doc()
    copies = deepcopy((cfg,plan))
    r, = opening_supply.inspect(cfg,plan)
    assert r["before"] == ["face"] and r["after"] == []
    assert r["also_used"] == {"face":[2]} and not r["passed"]
    assert (cfg,plan) == copies


def test_consistent_preflight_focus_exact_single_line():
    cfg, plan=doc()
    copies = deepcopy((cfg,plan))
    a,b=check_focus.inspect(cfg,plan)
    assert {r["kind"] for r in a["issues"]}=={"重复","超量","未命中单条字幕"}
    assert a["matched"][-1]["intervals"]==[[60,90,0]] and not b["issues"]
    assert any(i["kind"]=="超长" for i in check_focus.inspect(cfg,plan,2)[0]["issues"])
    assert (cfg,plan)==copies


@pytest.mark.parametrize("test",[opening_supply.inspect,check_focus.inspect])
def test_refuse_mismatched_unit(test):
    cfg,plan=doc()
    plan["segments"].reverse()
    with pytest.raises(ValueError):
        test(cfg,plan)


def test_veto_queue_coalesces_flags_and_stays_local():
    from examples import review_veto
    cfg = dict(fps=30,units=[dict(id=2,frames=200)])
    first = dict(name="初剪",hash="1",panel42=dict(total=15),blocked=True,
                 flags=[dict(text="A",frame=i) for i in (3,8,9,170)])
    other = dict(name="复审",hash="2",panel42=dict(total=14),blocked=False)
    doc = dict(sections=[dict(frames=200, screening=dict(winner="复审",candidates=[first,other]))])
    before = deepcopy(doc)
    a,b = review_veto.queue(cfg,doc)
    assert (a["start_frame"],a["end_frame"],a["reasons"]) == (0,40,["A"])
    assert (b["start_frame"],b["end_frame"]) == (140,200)
    assert doc == before
    first["blocked"]=False
    assert not review_veto.queue(cfg,doc)
    first["blocked"]=True
    first["panel42"]=None
    assert not review_veto.queue(cfg,doc)


def test_joint_caption_review_uses_whole_interval():
    from yingxu_coframe import review
    cfg=dict(units=[dict(id=1)],fps=30,assets={
        "one":dict(start=0,end=5,roles=["camera"]),
        "two":dict(start=0,end=5,roles=["surface"])})
    item=[0,45,"TL","tag","摄像头与水面同框"]
    shots=[[k,0,45,1,"still","cut"] for k in ["one","two"]]
    old=dict(segments=[dict(id=1,shots=shots,labels=[item])])
    pick=deepcopy(old)
    pick["segments"][0]["labels"][0][:2]=[45,90]
    assert review(cfg,old,pick,{})[0]==pick
    evidence=dict(bounds={"one":{"surface":[[0,1.49]]}})
    assert review(cfg,old,pick,evidence)[0]==pick
    evidence["bounds"]["one"]["surface"]=[[0,1.5]]
    original=deepcopy((old,pick))
    result,changes=review(cfg,old,pick,evidence)
    assert changes[0]["action"]=="restore" and result==old and (old,pick)==original
    assert review(cfg,old,result,evidence)[1]==[]
    for key in ["locked","confirmed_labels","preserve_labels"]:
        seg=pick["segments"][0]
        seg[key]=True
        assert review(cfg,old,pick,evidence)[0]==pick
        seg.pop(key)
    pick["segments"][0]["shots"][0][4]="in"
    assert review(cfg,old,pick,evidence)[0]==pick
