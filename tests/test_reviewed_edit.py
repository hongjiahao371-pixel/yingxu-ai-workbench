import copy

import pytest

from backend import agent_api, agent_runner, editorial_screening, reviewed_picture, reviewed_repairs, script_segmentation


def take(tid, start=0, end=4):
    return {'take_id':tid,'source_start':start,'source_end':end,'start':start,'end':end,'gap_after':0,
            'source_review_id':'verified','reason':'已按对应原音复核'}


def scene(sid, aid='a', n=120):
    return {'id':sid,'asset_id':aid,'source_in':0,'frames':n,'labels':[]}


def project():
    t=take('t')
    return {'id':'p','fps':30,'captions':[{'start':0,'end':2,'text':'它还支持自定义EQ'}],
            'voice_compilation':{'source_fingerprint':'voice','total_frames':120,'mapping':[t]},
            'narration_draft':{'source_fingerprint':'voice','takes':[t],'inserts':[]},
            'listening':[],'scenes':[scene('s')],'assets':[{'id':'a','description':'实际 APP 设备首页'}]}


def test_screen_catches_unsupported_eq_and_abnormal_word_without_prior_cut():
    p=project()
    findings=editorial_screening.inspect(p,[{'text':'它','start':.1,'end':2.5}])
    assert [r['kind'] for r in findings]==['possible_restart','eq_controls_unconfirmed']
    p['assets'][0]['graphic_spec']={'template':'eq_adjust'}
    assert editorial_screening.inspect(p,[])==[]
    p['assets'][0].pop('graphic_spec')
    p['captions'][0]['text']='对自定义EQ有需求'
    assert editorial_screening.inspect(p,[])==[]


def test_take_recovery_preserves_listening_anchor_when_retake_split():
    p=project()
    p['narration_draft']['inserts']=[{'after_take_id':'t','asset_id':'song','duration':10,'gain_db':0,'product':'耳机'}]
    donor=copy.deepcopy(p)
    donor['narration_draft']['takes']=[take('t',0,1),take('continued',2,4)]
    groups,ops=reviewed_repairs.speech_operations(p,donor,[{'kind':'possible_restart','take_id':'t'}])
    assert groups==[{'old_take_id':'t','new_take_ids':['t','continued']}]
    assert ops[-1]['after_take_id']=='continued' and ops[-1]['items'][0]['duration']==10
    assert reviewed_repairs.speech_operations(p,donor,[])==([],[])
    donor['narration_draft']['takes'][1]['source_end']=5
    with pytest.raises(ValueError):
        reviewed_repairs.speech_operations(p,donor,[{'kind':'possible_restart','take_id':'t'}])


def test_captions_realign_to_same_source_after_earlier_cut():
    p=project();ref=copy.deepcopy(p)
    ref['captions'][0].update(start=8,end=10,text='有依据的显示文字')
    ref['voice_compilation']['mapping'][0].update(start=8,end=12)
    assert reviewed_repairs.reviewed_captions(p,ref,['t'])==[{'start':0,'end':2,'text':'有依据的显示文字'}]
    ref['voice_compilation']['mapping'][0]['source_end']+=.05
    with pytest.raises(ValueError):
        reviewed_repairs.reviewed_captions(p,ref,['t'])


def test_picture_differences_require_whole_interval_and_source_clock():
    p=project();ref=copy.deepcopy(p)
    ref['scenes']=[scene('s_left','b',60),scene('s_right','c',60)]
    assert len(reviewed_picture.differences(p,ref)['s'])==2
    ref['scenes'][1]['id']='unrelated'
    assert not reviewed_picture.differences(p,ref)
    ref['voice_compilation']['mapping'][0]['source_start']+=.04
    with pytest.raises(ValueError):
        reviewed_picture.differences(p,ref)


@pytest.mark.parametrize('protected',['locked','mosaic','redactions'])
def test_picture_recovery_preserves_locked_or_private_scene(protected):
    p=project();ref=copy.deepcopy(p);p['scenes'][0][protected]=True;ref['scenes'][0]['source_in']=2
    with pytest.raises(ValueError,match='锁定|隐私'):
        reviewed_picture.restore(p,ref,['s'])


def test_recover_disclosure_label_and_keep_independent_manual_label(monkeypatch):
    p=project();ref=copy.deepcopy(p)
    for asset in [*p['assets'],*ref['assets']]:
        asset.update(path='fixture.mp4',kind='video',fingerprint='fixture')
    monkeypatch.setattr(reviewed_picture.core,'fingerprint',lambda path:'fixture')
    ref['scenes'][0].update(source_in=.4,labels=[{'primary':'APP 功能页示意'}])
    assert reviewed_picture.restore(p,ref,['s'])['scenes'][0]['labels']==ref['scenes'][0]['labels']
    p['scenes'][0]['labels']=[{'primary':'自行添加'}]
    assert reviewed_picture.restore(p,ref,['s'])['scenes'][0]['labels']==p['scenes'][0]['labels']


def test_script_anchor_uses_measured_word_edge_and_preserves_uncertainty():
    text='这个产品低音清楚而且佩戴舒服'
    script='这个产品低音清楚，而且佩戴舒服。'
    words=[{'text':c,'start':i*.15,'end':i*.15+.13} for i,c in enumerate(text)]
    edges=script_segmentation.spoken_edges(text,words,script,[])
    at=next(e for e in edges if e['offset']==text.index('而且'))
    assert at['left_end']==words[7]['end'] and at['right_start']==words[8]['start']
    assert not script_segmentation.spoken_edges(text,words,script,[{'offset':8}])
    assert script_segmentation.stable_alignment(list('aaaa'),list('aaa'))[1]==(1,2)


def test_apply_is_available_only_to_editing_agents():
    for scope in ('inspect','labels','audio','color','full'):
        names={t['function']['name'] for t in agent_runner.tool_defs(scope)}
        assert 'editorial_screen' in names
        assert ('reviewed_layer_apply' in names)==(scope=='full')
    with pytest.raises(ValueError):
        agent_api.validate_arguments('reviewed_layer_apply',{'project_id':'p','source_revision':1,'expected_revision':2,'path':'other.json'})
