from copy import deepcopy

import pytest
from backend.context_link import apply


def project():
    cfg=dict(edition=45,fps=30,assets={
        'wide':dict(roles=['camera','surface'],role_bounds={'surface':[2,4]}),
        'detail':dict(roles=['surface'])})
    u=dict(frames=120,cues=[])
    s=dict(shots=[['wide',2,60,1,'still','cut'],['detail',0,60,1,'still','cut']],
           labels=[[0,60,'TL','tag','摄像头与水面同框'],[60,120,'TR','tag','水面范围']],
           fx=[[60,'water']])
    return cfg,u,s


def test_keep_and_restore_coframe_without_changing_sound():
    cfg,u,s=project()
    saved=deepcopy((cfg,u,s))
    fixed,log=apply(cfg,u,s,s)
    assert fixed==s and [(r['kind'],r['action']) for r in log]==[('防误改','keep')]
    moved=deepcopy(s)
    moved['labels'][0][:2]=[60,120]
    assert apply(dict(cfg,edition=44),u,s,moved)[0]==moved
    result,events=apply(cfg,u,s,moved)
    assert result==s and events[0]['action']=='move'
    assert (cfg,u,s)==saved and moved['labels'][0][0]==60


@pytest.mark.parametrize('case',['short','cut','locked','hold','confirmed','negation','unknown','crowded','push'])
def test_no_speculative_retiming(case):
    cfg,u,s=project()
    if case=='short': cfg['assets']['wide']['role_bounds']['surface']=[2,3.98]
    if case=='cut': cfg['assets']['wide']['roles']=['camera']
    if case=='locked':u['locked']=True
    if case=='hold':s['preserve_labels']=True
    if case=='confirmed':u['confirmed_labels']=True
    if case=='negation':s['labels'][0][4]='摄像头与水面是否同框'
    if case=='unknown':s['labels'][0][4]='摄像头、水面与标尺同时出现'
    if case=='crowded':s['labels'].append([0,60,'ML','tag','设备一览'])
    if case=='push':s['shots'][0][4]='in'
    chosen=deepcopy(s)
    chosen['labels'][0][:2]=[60,120]
    result,log=apply(cfg,u,s,chosen)
    assert result['labels']==sorted((s if case=='locked' else chosen)['labels'],key=lambda x:x[0])
    if case not in ('locked','hold','confirmed'):
        assert any(r['action']=='review' and r['kind']=='防误改' for r in log)


def test_bounds_must_overlap_in_a_single_shot_and_match_speed():
    cfg,u,s=project()
    u['coframe_claims']={'测量位置':['camera','surface']}
    s['labels'][0][4]='测量位置'
    s['shots'][0][3]=2
    assert apply(cfg,u,s,s)[1][0]['action']=='review'
    s['shots'][0][3]=1
    s['labels'][0][:2]=[30,90]
    assert apply(cfg,u,s,s)[1][0]['action']=='review'
    s['labels'][0][:2]=[0,60]
    assert apply(cfg,u,s,s)[1][0]['action']=='keep'


def test_do_not_stack_duplicate_labels_after_a_move():
    cfg,u,s=project()
    cfg['assets']['wide']['roles']=['camera']
    s['labels'][0][4]='水面范围'
    result,log=apply(cfg,u,s,s)
    assert result==s and any(r['kind']=='防误改' and r['action']=='review' for r in log)


def test_no_evidence_is_not_a_positive_binding_or_a_reorder():
    cfg,u,s=project()
    s['labels']=[s['labels'][1],[60,120,'TL','tag','摄像头与水面同框']]
    assert apply(cfg,u,s,s)[0]==s
    cfg['assets']['wide']['roles']=['camera']
    s['labels']=[[0,60,'TL','tag','摄像头与水面同框']]
    assert apply(dict(cfg,edition=44),u,s,s)[0]['labels'][0][:2]==[60,120]
    out,log=apply(cfg,u,s,s)
    assert out['labels']==s['labels'] and log[0]['action']=='review'
