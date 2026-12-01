import copy
import numpy as np
import pytest
from backend import eq_graphic as eq,generated_graphics as gg,graphic_templates as gt,core,shot_repair
from test_shot_repair import project,arguments

def spec():return {'template':'eq_adjust','frames':90,'product':'LolliClip SE','theme':'light'}

def test_eq_is_explicit_illustration_and_seek_safe():
    r=gg.Renderer(spec());first=r.frame(0);settled=r.frame(45);last=r.frame(89)
    assert first.shape==(1080,1920,3) and not np.array_equal(first,settled)
    np.testing.assert_array_equal(settled,last)
    np.testing.assert_array_equal(r.frame(45),settled)
    # Product, title, disclosure and subtitle-safe area never move.
    for lo,hi in [(0,300),(780,1080)]:np.testing.assert_array_equal(first[lo:hi],settled[lo:hi])
    assert np.unique(first[880:930,140:850].reshape(-1,3),axis=0).shape[0]>10
    assert '非 APP 实录' in eq.NOTICE and '非实测频响' in eq.NOTICE
    assert any(t['id']=='eq_adjust' for t in gt.catalog()['templates'])

@pytest.mark.parametrize('defect',['fake_measurement','hide_notice','short','nan','arbitrary_code'])
def test_eq_does_not_accept_fabricated_measurements_or_disable_disclosure(defect):
    s=spec()
    if defect=='fake_measurement':s['measured_db']=[-1,3,6]
    elif defect=='hide_notice':s['note']=''
    elif defect=='short':s['frames']=12
    elif defect=='nan':s['frames']=float('nan')
    else:s['code']='print(1)'
    with pytest.raises(ValueError):gg.validate(s)

def test_generated_component_can_replace_picture_without_audio_or_timing_change(project):
    p=project
    created=gg.create({'project_id':p['id'],'expected_revision':p['revision'],'name':'EQ 原理','spec':spec()})
    p=core.get_project(p['id']);a=arguments(p)|{'asset_id':created['asset_id'],'labels':[],
        'grade':{'profile':'neutral','rgb_gains':[1,1,1],'midtone_delta':0,'saturation':1,'brightness':0,'stabilization':'none'}}
    q,report=shot_repair.prepare(p,a)
    assert q['captions']==p['captions'] and q['audio_ranges']==p['audio_ranges'] and not report['audio_changed']
    assert sum(s['frames'] for s in q['scenes'])==180
    assert q['scenes'][1]['asset_id']==created['asset_id'] and not q['scenes'][1]['stabilize']
    for change in ('duration','offset','stabilize','untrusted'):
        b=copy.deepcopy(a);before=copy.deepcopy(p)
        if change=='duration':b['start_frame']=0
        elif change=='offset':b['source_in']=1
        elif change=='stabilize':b['grade']['stabilization']='vidstab'
        else:before['assets'][-1]['generated_by']='untrusted'
        with pytest.raises(ValueError):shot_repair.prepare(before,b)
