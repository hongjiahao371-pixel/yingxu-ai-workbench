"""Frame regressions with the role bounds and cut points of the two actual edits."""
from copy import deepcopy
import pytest

from backend import binding46 as binding


def shot(key, start, n, rate=1, motion='still'):
    return [key,start,n,rate,motion,'cut']


def tag(a,b,text):
    return [a,b,'TL','tag',text]


def config():
    return dict(edition=46,fps=30000/1001,assets=dict(
        drink=dict(roles=['pet','sample','drinking'],end=7.1,role_bounds=dict(drinking=[1.5,7.1])),
        other=dict(roles=['pet','contrast','sample']),
        passing=dict(roles=['pet','contrast','idle','walking','leaving'],end=2.8,
                     role_bounds=dict(idle=[0,.9],walking=[1,2.6],leaving=[.94,2.6])),
        camera=dict(roles=['camera','installation'],end=7.7,subject_range=[3.637,7.7],
                    role_bounds=dict(camera=[3.5,7.7])),
        wide=dict(roles=['surface','camera','equipment'],start=0,end=40,role_bounds=dict(surface=[35.5,37.136])),
        water=dict(roles=['surface','bowl'],start=0,end=4,tracked_region=dict(
            role='surface',size=[640,360],ellipses=[[.25+.5*i,313,180,120,110,10] for i in range(7)]),
            windows=[dict(start=.25,end=2.75,quality=97)])
    ))


def calibration():
    return dict(id=5,shots=[shot('passing',.14,60,.768),shot('drink',4.64755,98,.75,'out'),
                            shot('camera',5.8982,45,1.2,'in')],
                labels=[[0,59,'TR','tag','调整观察角度'],[154,202,'TL','note','正反样本']],
                music=[2,0,-20],fx=[[5,'water']],focus=['样本'])


def test_restore_swapped_claims_without_new_cut_or_audio_changes():
    cfg=config()
    seg=calibration()
    out,logs=binding.apply(cfg,{},seg)
    assert seg==calibration()
    assert out==dict(seg,labels=[[36,84,'TL','tag','正反样本'],[158,203,'TR','tag','调整观察角度']])
    assert [m['action'] for m in logs]==['move','move']
    assert '无指向角标' in logs[1]['text']
    assert all(m['state']=='supported' for m in binding.inspect(cfg,{},out))
    assert binding.apply(cfg,{},out)[0]==out


def test_trim_premature_action_and_drop_unreadably_short_movement():
    cfg=config()
    seg=dict(shots=[shot('drink',1.5,245,.62),shot('passing',.14,70,.7)],
             labels=[tag(274,314,'起身离开')])
    assert binding.apply(cfg,{},seg)[0]['labels']==[tag(280,315,'起身离开')]
    seg=dict(shots=[shot('drink',4.953116,60,.98),shot('passing',0,52,.67),shot('other',0,42)],
             labels=[tag(3,58,'饮水示例'),tag(62,109,'路过示例'),tag(115,151,'对照样本示意')])
    out,logs=binding.apply(cfg,{},seg)
    assert out['labels']==seg['labels'][::2]
    assert logs[1]['action']=='remove'
    seg=dict(shots=[shot('other',0,48)],labels=[tag(2,41,'路过示例')])
    assert binding.apply(cfg,{},seg)[0]==seg
    assert binding.inspect(cfg,{},seg)[0]['state']=='unknown'


def test_track_required_for_entire_label_not_just_the_source_role():
    cfg=config()
    u=dict(tutorial_hints=[dict(start=49,end=114,roles=['surface'],text='水面范围示意')])
    seg=dict(shots=[shot('wide',0,49),shot('water',.42,65)],labels=[tag(54,105,'水面范围示意')])
    assert binding.inspect(cfg,u,seg)[0]['state']=='supported'
    cfg['assets']['water']['tracked_region']['ellipses'].pop(3)
    assert binding.inspect(cfg,u,seg)[0]['state']=='conflict'
    seg['shots'][1]=shot('wide',35.5,65,1.2,'tight')
    assert binding.apply(cfg,u,seg)[0]['labels']==[]


def test_coframe_requires_both_subjects_in_one_take():
    cfg=config()
    seg=dict(shots=[shot('wide',35.5,49),shot('water',.25,65)],labels=[tag(49,98,'摄像头与水面同框')])
    assert binding.apply(cfg,{},seg)[0]['labels']==[tag(0,49,'摄像头与水面同框')]
    seg['labels'][0][-1]='摄像头与水面是否同框？'
    assert binding.apply(cfg,{},seg)[0]==seg


@pytest.mark.parametrize('protection',['locked','preserve_labels','confirmed_labels'])
def test_locked_items_stay_visible_but_do_not_count_as_a_pass(protection):
    seg=calibration()
    for scope in ('cfg','unit','segment'):
        cfg,u,cut=config(),{},deepcopy(seg)
        data={'cfg':cfg,'unit':u,'segment':cut}[scope]
        data[protection]=True
        before=deepcopy(cut)
        new,log=binding.apply(cfg,u,cut)
        assert new==before and all(e['action']=='review' and e['state']=='conflict' for e in log)


def test_no_overwrite_of_confirmed_or_unrelated_occupied_captions():
    cfg=config()
    seg=calibration()
    u=dict(confirmed_labels=[seg['labels'][1]])
    assert binding.apply(cfg,u,seg)[0]['labels']==seg['labels'][1:]
    seg['labels'][1]=tag(164,201,'其他内容')
    assert binding.apply(cfg,{},seg)[0]['labels']==seg['labels'][1:]


def test_other_subjects_use_explicit_contracts_and_segment_frames():
    cfg=dict(fps=25,assets=dict(wheel=dict(roles=['wheel']),motor=dict(
        roles=['housing','cable'],role_bounds={'cable':[3.2,6.0]})))
    seg=dict(shots=[shot('wheel',1,60),shot('motor',3,80,.5)],labels=[tag(0,50,'线缆入壳')])
    u=dict(label_bindings={'线缆入壳':dict(roles=['housing','cable'],range=[65,119],opposes=['wheel'])})
    assert binding.apply(cfg,u,seg)[0]['labels']==[tag(70,119,'线缆入壳')]
    cfg['assets']['wheel']['roles']=[]
    del u['label_bindings']['线缆入壳']['range']
    assert binding.apply(cfg,u,seg)[0]==seg
    u['label_bindings']['线缆入壳']['roles']='cable'
    with pytest.raises(ValueError):
        binding.inspect(cfg,u,seg)


def test_unused_readable_tracked_take_stays_on_same_cue():
    cfg=config()
    cfg['assets']['near']=dict(start=0,end=10,roles=['camera','surface'])
    u=dict(id=1,frames=114,cues=[[0,49,'画面'],[49,114,'标出水面']],
           alternates=['near','water'],sound_roles=dict(water=['surface']),
           tutorial_hints=[dict(start=49,end=114,roles=['surface'],text='水面范围示意')])
    seg=dict(id=1,shots=[shot('wide',0,49),shot('near',2,65,1.2,'tight')],
             labels=[tag(54,105,'水面范围示意')],music=[4,0,-22],fx=[[49,'water']],focus=[])
    before=deepcopy(seg)
    out,logs=binding.prefer_tracked(cfg,u,seg,[])
    assert logs and out==dict(seg,shots=[shot('wide',0,49),shot('water',.25,65)])
    assert seg==before
    assert binding.prefer_tracked(cfg,u,seg,[out])==(seg,[])
    assert binding.prefer_tracked(cfg,dict(u,locked=True),seg,[])==(seg,[])
    assert binding.prefer_tracked(cfg,dict(u,sound_roles={}),seg,[])==(seg,[])
    cfg['assets']['water']['visual']={'soft':[[.5,.8]]}
    assert binding.prefer_tracked(cfg,u,seg,[])==(seg,[])
