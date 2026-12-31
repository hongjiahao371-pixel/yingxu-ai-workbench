import json
import pytest
from backend.visual_panel import Panel, validate, ticks
from backend.performance_cut import first_pick, ranked


def test_blind_order_and_frame_binding():
    meta=[{'order':[1,0],'ticks':[0,10],'images':[{'hash':'red'},{'hash':'blue'}]}]
    raw=[[[4,4,4,0,'出现完整起势'],[5,4,5,10,'表情变化明显']]]
    a,b=validate(raw,meta)[0]
    assert a['total']==14 and a['anonymous']=='B' and b['sheet']=='red'
    for i,val in [(0,True),(1,6),(2,0),(3,2),(4,'')]:
        x=[*raw[0][0]];x[i]=val
        with pytest.raises(ValueError):validate([[x,raw[0][1]]],meta)


def test_panel_binds_pixels(tmp_path,monkeypatch):
    from backend import visual_panel
    monkeypatch.setattr(visual_panel,'sheets',lambda *a:[b'test data'])
    src=tmp_path/'clip';src.write_bytes(b'movie')
    panel=Panel(tmp_path/'packet')
    u=dict(frames=22,cues=[[0,22,'你好']])
    def execute():return panel.review(dict(fps=30),[u],[src])
    with pytest.raises(ValueError,match='待填写'):execute()
    dest=panel.folder/'review'
    (dest/'scores.json').write_text(json.dumps([[[4,4,4,0,'正面直视镜头']]]),'utf8')
    assert execute()[0][0]['total']==12
    (dest/'1A.jpg').write_bytes(b'changed')
    with pytest.raises(ValueError,match='抽帧'):execute()
    src.write_bytes(b'different movie')
    with pytest.raises(ValueError,match='候选文件'):execute()


def test_protected_opening_needs_real_improvement():
    base=dict(authored=True,protected=True,readability_drop=False,score=42,panel=dict(total=13,grades=[4,4,5]))
    assert first_pick([base,dict(base,score=45,panel=dict(total=14,grades=[5,4,5]))])==0
    upgrade=dict(base,score=46,panel=dict(total=15,grades=[5,5,5]))
    assert first_pick([base,upgrade])==1
    assert first_pick([base,dict(upgrade,readability_drop=True)])==0
    assert first_pick([base,dict(upgrade,panel=None)])==0


def test_full_render_veto_and_tie():
    cand=[dict(score=94),dict(score=95)]
    a=dict(total=13,grades=[4,5,4],frame=1,reason='左侧画面清晰',sheet='first')
    b=dict(a,total=14,grades=[5,5,4],sheet='second')
    assert ranked([0,1],cand,[a,b],[])==[0]
    b.update(total=15,grades=[5,5,5])
    assert ranked([0,1],cand,[a,b],[])==[1]
    assert ranked([0],cand,[a,b],[])==[0]
    assert ranked([1],cand,[a,b],[])==[1]
    assert ranked([0,1],cand,[a,dict(b,sheet='first')],[])==[0,1]
