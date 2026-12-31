"""Offline checks of review clocks, evidence scope and packet references."""
import base64
from io import BytesIO

from PIL import Image
import pytest

from backend import content_audit, director_plan as dp, sequence_review as seq, shot_candidate


def project(*texts, kind=None):
    return dict(id='p',revision=1,fps=10,script='',
                assets=[dict(id='v',kind='video',duration=50,description='')],
                scenes=[dict(id=f's{i}',asset_id='v',source_in=5+i,frames=10)
                        for i in range(len(texts))],
                captions=[dict(start=i,end=i+1,text=t) for i,t in enumerate(texts)],
                director_briefs=[dict(first=1,last=len(texts),kind=kind)] if kind else [])


def note(start,end,text,state=''):
    return dict(asset='v',start=start,end=end,observation=text,state=state)


def findings(p,records):
    section=next(dp.windows(p))
    return dp.changes(p,section,dp.overlapping(p,section,list(dp.clock(p))),records)


@pytest.mark.parametrize('speed',[.5,1,2])
def test_neighbor_times_follow_each_shot_speed(speed):
    p=project('上一镜','当前镜','下一镜')
    p['scenes'][0]['speed']=speed
    p['scenes'][1].update(source_in=5+speed,speed=2)
    p['scenes'][2].update(source_in=7+speed,speed=.5)
    rows=seq.shots(p)
    assert rows[0]['source_out']==5+speed
    assert not seq.continuity(rows)
    def neighbors(a,b):
        args=dict(expected_revision=1,scene_id='s1',start_frame=a,end_frame=b,asset_id='v',source_in=20)
        _,context=shot_candidate.context(p,args)
        return [n['seconds'] for n in context['neighbors']]
    assert neighbors(0,10)==pytest.approx([5+.96*speed,7+speed+.04*.5])
    assert neighbors(2,8)==pytest.approx([5+speed+.16*2,5+speed+.84*2])
    p['scenes'][2]['source_in']-=.75
    jump,=seq.continuity(seq.shots(p))
    assert jump['source_jump_seconds']==-.75 and jump['scene_id']=='s2'


def test_content_audit_cache_uses_speed_and_still_kind():
    p=project('序言','这是 X2 的操作')
    p['script']='X2 是新款。X2 还有更多功能。P9 是旧款。P9 也可以使用。'
    p['assets'][0]['description']='P9 的正面'
    p['captions'][1].update(start=1.4,end=1.8)
    def candidate():
        audit=content_audit.analyze(p)
        row,=[c for c in audit['issues'] if c['kind']=='shot_product_candidate']
        assert not row['media_verified']
        return audit['signature'],row['source_seconds']
    original,t=candidate()
    assert t==6.6
    for speed in (.5,2):
        p['scenes'][1]['speed']=speed
        signature,t=candidate()
        assert signature!=original and t==6+.6*speed
    p['assets'][0]['kind']='image'
    assert candidate()[1]==0
    rows=seq.shots(p)
    assert not seq.continuity(rows)
    assert all(r['source_out']==seq.source_seconds(r,r['start']+.5)==0 for r in rows)


def test_action_checks_require_local_motion_not_a_whole_shot_tag():
    p=project('依次放入三个零件','第二个零件','最后一个')
    p['scenes']=p['scenes'][:1]
    p['scenes'][0].update(frames=30,speed=2)
    section,=dp.windows(p)
    assert section['kind']=='动作顺序'
    assert [(c['start'],c['end']) for c in section['review_checks']]==[(0,1),(1,2),(2,3)]
    assert '1.00–2.00' in section['intent']
    records=[note(5,7,'放入第一个零件'),note(9,11,'放入最后一个零件')]
    messages,missing=findings(p,records)
    assert not missing and len(messages)==1 and '1.00–2.00' in messages[0]
    assert '跨出' in findings(p,records+[note(5,11,'依次放入三个零件')])[0][0]
    assert findings(p,records+[note(7,9,'没有看到放入动作')])[0]
    assert findings(p,records+[note(7,9,'放入第二个零件')])==([],[])
    p['scenes'][0]['director_still']=True
    assert len(findings(p,[note(5,7,'点击并放入')])[0])==3


def test_mixed_brief_keeps_counterexample_calibration_and_message_values_separate():
    p=project('记录正负样本','反例不计入','根据样本自动校准','收到日报，今天一共12次',kind='样本对比')
    records=[note(5,6,'正样本目标开始移动','正样本'),note(6,7,'正常目标移动','正样本'),
             note(7,8,'样本列表含12次记录','正样本'),note(8,9,'通知页面，数字看不清')]
    messages,missing=findings(p,records)
    assert not missing
    assert any('反例' in m and '1.00–2.00' in m for m in messages)
    assert any('校准' in m and '2.00–3.00' in m for m in messages)
    assert any('通知读数' in m and '3.00–4.00' in m for m in messages)
    assert any('两种' in m for m in messages)
    records[1:]=[note(6,7,'负样本被排除','负样本'),note(7,8,'出现校准界面'),note(8,9,'通知页面显示12次')]
    assert findings(p,records)==([],[])


def test_no_invented_steps_or_hypothetical_delivery():
    p=project('希望以后能收到每周报告，显示次数','已收到日报','今天记录23次')
    future,actual=dp.windows(p)
    assert not future['review_checks']
    assert [(c['kind'],c['caption_number']) for c in actual['review_checks']]==[('通知结果',2),('通知读数',3)]
    p=project('依次插入三个模块')
    check,=next(dp.windows(p))['review_checks']
    assert (check['start'],check['end'])==(0,1)
    assert not next(dp.windows(project('这款有 16GB 内存')))['review_checks']


def test_sequence_packet_links_only_current_samples_and_keeps_export_clock(monkeypatch,tmp_path):
    from backend import agent_api
    p=project('依次放入零件','第二个','第三个',kind='动作顺序')
    p['scenes'][0].update(speed=.5)
    p['scenes'][1].update(speed=2,frames=20)
    p['scenes'][2].update(frames=1)
    p['captions'][0].update(start=1,end=1.3)
    p['captions'][1].update(start=1.5,end=1.6)
    p['captions'][2].update(start=2,end=3.1)
    path=tmp_path/'fixture'
    path.write_bytes(b'fixture')
    p['assets'][0]['path']=str(path)
    export=dict(id='e',path=str(path),sha256=seq.pr.sha(path))
    monkeypatch.setattr(seq.core,'get_project',lambda _:p)
    monkeypatch.setattr(seq,'current_export',lambda *_:export)
    monkeypatch.setattr(seq,'path',lambda _:tmp_path/'packet.json')
    buf=BytesIO()
    Image.new('RGB',(32,18)).save(buf,format='JPEG')
    def frame(args):
        assert args['export_id']=='e' and 0<=args['seconds']<3.1
        return dict(frame=dict(data=base64.b64encode(buf.getvalue()).decode()),evidence_id='frame')
    monkeypatch.setattr(agent_api,'frame',frame)
    packet=seq.inspect(dict(project_id='p',scene_ids=['s1','s2']))
    first,last=packet['items']
    assert [f['seconds'] for f in first['frames']]==[.9,1,2,2.9]
    assert [f['source_seconds'] for f in first['frames']]==pytest.approx([5.45,6,8,9.8])
    assert [c['frame_indices'] for c in first['review_checks']]==[[1],[],[2,3]]
    assert [f['seconds'] for f in last['frames']]==[2.9,3]
    assert last['review_checks'][0]['frame_indices']==[1]
    assert not seq.coverage(p,export)['reviewed']
    p['director_briefs'][0]['kind']='叙事'
    assert seq.binding(p,export)!=packet['binding']
