import copy
from pathlib import Path
import pytest
from backend import agent_v2,core,edit_advice as ed,media,picture_check,storyboard
from test_workbench import project,client


def asset(p,folder,aid,desc,**kw):
    f=folder/(aid+'.mp4');f.write_bytes(aid.encode())
    a=dict(id=aid,path=str(f),name=f.name,kind='video',description=desc,duration=15,tags=[],
           fingerprint=core.fingerprint(f))
    a.update(kw);p['assets'].append(a);return a


@pytest.fixture
def timeline(project,tmp_path):
    p=project
    p['captions']=[dict(start=0,end=2,text='最好还能接收通知'),
                   dict(start=2,end=4,text='每天将信息报告发送给我'),
                   dict(start=6,end=8,text='我家还有一台 NAS')]
    p['scenes'][0]['labels']=[dict(primary='NAS',start=2,end=4)]
    asset(p,tmp_path,'message','手机消息和日报推送')
    asset(p,tmp_path,'early','NAS 机箱和手机消息日报推送')
    asset(p,tmp_path,'short','手机消息和日报推送',duration=2)
    core.save_project(p)
    return p


def test_exact_overlay_time_caption_and_alternatives(timeline):
    p=timeline;before=copy.deepcopy(p)
    result=ed.analyze(p)
    assert [r['state'] for r in result['rows']].count('early')==1
    hit=result['rows'][1]
    assert hit['expected']['expected']==6 and hit['expected']['evidence']=='标注'
    assert [a['asset_id'] for a in hit['alternatives']]==['message']
    assert hit['fit_seconds']==5 and hit['skipped']['early']==1
    assert p==before and core.get_project(p['id'])==p
    assert ed.analyze(p,dict(allow=True))['early_shots']==0
    assert ed.analyze(p,dict(term='NAS，存储盒',reveal=1))['early_shots']==0


@pytest.mark.parametrize('text',['没有NAS','NASPro','TNAs','不是 NAS'])
def test_no_partial_product_match_or_negative_claim(timeline,text):
    timeline['scenes'][0]['labels'][0]['primary']=text
    assert not ed.analyze(timeline)['early_shots']


def test_current_sources_only_and_missing_footage(timeline):
    p=timeline;v=p['assets'][1]
    Path(v['path']).write_bytes(b'new content')
    row=ed.analyze(p)['rows'][1]
    assert not row['alternatives'] and row['need']
    assert v['id']=='message'
    v['fingerprint']=core.fingerprint(v['path'])
    core.write_json(picture_check._file(p['id'],'asset',v['id']),dict(fingerprint=v['fingerprint'],
        version=picture_check.VERSION,candidates=[dict(start=1,end=2,kind='soft')]))
    row=ed.analyze(p)['rows'][1]
    assert not row['alternatives'] and row['skipped']['quality']==1
    v['excluded']=True
    assert not ed.analyze(p)['rows'][1]['alternatives']


def test_generic_description_cannot_prove_a_bill_and_cuts_are_preserved(timeline,tmp_path):
    p=timeline
    p['captions'][1]['text']='这是我的电费账单'
    asset(p,tmp_path,'cost','Token 费用计算和钱包')
    assert not ed.analyze(p)['rows'][1]['alternatives']
    asset(p,tmp_path,'bill','家庭缴费记录')
    assert ed.analyze(p)['rows'][1]['alternatives'][0]['asset_id']=='bill'
    p['listening']=[dict(start=1.5,end=4.5)]
    assert ed.analyze(p)['rows'][1]['state']=='protected'
    assert not ed.analyze(p)['rows'][1]['alternatives']


def test_description_is_not_the_file_name_or_director_notes(timeline):
    p=timeline;p['assets'][0].update(description='',tags=[],name='NAS.MP4')
    p['scenes'][0].update(labels=[],note='画面放 NAS',subtitle='NAS')
    assert not ed.analyze(p)['early_shots']
    p['assets'][0].update(description='主持人出镜，后方有 NAS')
    assert not ed.analyze(p)['early_shots']
    p['assets'][0].update(description='机柜里的 NAS')
    assert ed.analyze(p)['early_shots']==1


def test_only_time_bound_observations_count_for_actual_shot(timeline):
    p=timeline;p['scenes'][0]['labels']=[]
    frame=dict(status='structured_candidate',views=[dict(asset_id='a',objects=[
        dict(kind='机身',appearance='白色',visible_text=['NAS'])])])
    storyboard.record_observation(p['id'],'a',12,'','test','test',structured=frame)
    assert not ed.analyze(p)['early_shots']
    storyboard.record_observation(p['id'],'a',5,'','test','test',structured=frame)
    assert ed.analyze(p)['rows'][1]['expected']['evidence']=='抽帧记录'


def test_untrusted_caption_timing_sidecar_and_paging(timeline):
    p=timeline;pid=p['id']
    p['timing_estimated']=True
    assert not ed.analyze(p)['available']
    del p['timing_estimated']
    url='/api/projects/'+pid+'/edit-advice'
    r=client.post(url,json=dict(srt='1\n00:00:01,000 --> 00:00:02,500\n这是一条通知\n'))
    data=r.json()
    assert r.status_code==200 and not data['mix']['available'] and data['shot_count']==0
    assert data['rows'][0]['text']=='这是一条通知'
    assert not data['rows'][0]['evidence'] and not data['early_shots']
    for args in (dict(reveal=-1),dict(term=4),dict(srt='1\n时间 --> 01\n测试'),dict(path='x')):
        assert client.post(url,json=args).status_code==400
    out=agent_v2.execute('project_inspect',dict(project_id=pid,section='edit_advice',offset=1,limit=1,query='NAS'),None)
    assert out['total']==3 and out['next_offset']==2 and out['items'][0]['state']=='early'
    assert core.get_project(pid)==p


def test_recommendation_respects_start_of_replacement_not_caption_end(timeline):
    # The chosen clip fills 0-5 s, even when the spoken line is only 2-4 s.
    for reveal in (1,3):
        row=ed.analyze(timeline,dict(term='NAS',reveal=reveal))['rows'][1]
        assert [a['asset_id'] for a in row['alternatives']]==['message']
    assert ed.analyze(timeline,dict(term='NAS',reveal=3))['rows'][1]['state']=='early'
    for settings in (dict(term='NAS',reveal=0),dict(term='NAS',reveal=3,allow=True)):
        assert 'early' in {a['asset_id'] for a in ed.analyze(timeline,settings)['rows'][1]['alternatives']}


def test_consider_every_known_frame_inside_candidate_interval(timeline,monkeypatch):
    p=timeline
    # Neither a neutral description nor a second good observation should
    # undo the first visible product within the same 0-5 s alternative.
    obs=[(.5,'NAS',True),(1.5,'手机日报',False)]
    monkeypatch.setattr(ed,'_observed',lambda p:{'message':obs})
    assert not ed.analyze(p)['rows'][1]['alternatives']
    # The same source can contain another usable passage elsewhere.
    obs.append((9,'手机日报',False))
    alt=ed.analyze(p)['rows'][1]['alternatives'][0]
    assert alt['asset_id']=='message' and alt['source_in']>.5
    obs[:]=[(5,'NAS',False)]
    assert ed.analyze(p)['rows'][1]['alternatives'][0]['source_in']==0
    obs[:]=[(3,'NAS',False)]
    assert ed.analyze(p,dict(term='NAS',reveal=3))['rows'][1]['alternatives']


def test_spec_needs_the_spoken_model_on_current_and_alternative_shots(timeline,tmp_path):
    p=timeline
    p['scenes'][0]['labels']=[]
    p['captions'][1]['text']='RTX 4090 的显存是24GB'
    p['assets'][0]['description']='RTX 3090 的显存参数特写'
    asset(p,tmp_path,'old','RTX 3090 的显存参数特写')
    asset(p,tmp_path,'new','RTX4090 显存参数特写')
    row=ed.analyze(p)['rows'][1]
    assert row['state']=='check'
    assert [a['asset_id'] for a in row['alternatives']]==['new']
    p['assets'][0]['description']='RTX-4090 显存参数特写'
    assert ed.analyze(p)['rows'][1]['state']=='supported'


def test_memory_size_after_ti_is_not_a_model(timeline):
    timeline['captions'][1]['text']='3080 12G、4070 Ti 12G、4090 24G'
    assert [t['name'] for t in ed.analyze(timeline)['terms']]==['NAS']


@pytest.mark.parametrize('neg',['没','未','没在','没有在','并未','没有'])
def test_negated_action_is_not_positive_evidence(timeline,tmp_path,neg):
    p=timeline
    p['scenes'][0]['labels']=[]
    p['captions'][1]['text']='我看它在喝水'
    text='猫咪'+neg+'喝水，只是靠近'
    p['assets'][0]['description']=text
    asset(p,tmp_path,'counterexample',text)
    asset(p,tmp_path,'drinking','猫咪先没喝水，稍后低头喝水')
    row=ed.analyze(p)['rows'][1]
    assert row['state']=='check' and '喝水' not in row['support']
    assert [a['asset_id'] for a in row['alternatives']]==['drinking']
    p['captions'][1]['text']=text
    row=ed.analyze(p)['rows'][1]
    assert row['role']=='pause' and row['state']=='supported'


def test_question_is_not_a_negation_and_water_dispenser_is_not_an_action(timeline):
    assert ed.purpose('判断它有没有喝水')[0]=='action'
    assert ed.purpose('家里没有饮水机')[0]!='pause'
    assert ed.contains('看一下有没有 NAS','NAS')
    assert ed.contains('未来 NAS 的发展','NAS')


def test_outside_captions_filtered_without_losing_indices_or_mix_undo(timeline):
    p=timeline
    p['captions']=[dict(start=10,end=12,text='收到日报'),dict(start=9,end=11,text='看一下')]
    before=copy.deepcopy(p)
    result=ed.analyze(p)
    assert p==before and result['outside']==1 and result['available']
    assert len(result['rows'])==1 and result['rows'][0]['end']==10
    assert result['rows'][0]['caption_index']==1 and result['rows'][0]['at']<10
    p['score_automation']=dict(basis='stale',sections=[])
    for captions in (p['captions'][:1],[]):
        p['captions']=captions
        core.save_project(p)
        result=ed.read(p['id'])
        assert not result['available'] and result['outside']==len(captions)
        assert result['reason'] and not result['rows'] and not result['mix']['available']
        assert result['mix']['active'] and result['mix']['removable'] and not result['mix']['current']

def test_insert_during_silence_is_reviewable_but_not_synthetic_caption(timeline):
    timeline['captions'].pop(1)
    result=ed.analyze(timeline)
    assert result['early_shots']==1 and len(result['rows'])==2
    check,=result['extra_checks']
    assert check['caption_index'] is None and check['index']<0
    assert check['at']==3 and check['expected']['term']=='NAS'
    assert len(timeline['captions'])==2
    core.save_project(timeline)
    page=ed.page(timeline['id'],0,1)
    assert page['total']==2 and page['extra_checks']==[check] and page['extra_total']==1
