from examples.check_supply45 import inspect, subtract
import pytest

def demo():
    unit = dict(id=7, frames=40, alternates=['a','b','c'],sight=[dict(sequence=True,roles=['turn'],range=[0,40])])
    cfg = dict(fps=10,units=[unit],assets={k:dict(roles=['turn'],start=0,end=4,source_id='common') for k in 'abc'})
    cfg['assets']['b'].update(source_offset=.5,role_bounds={'turn':[0,2]})
    cfg['assets']['c'].update(source_id='alt',visual={'soft':[[1,2.1]]})
    plan = dict(segments=[dict(id=7,shots=[['a',0,20,1],['b',0,20,1]])])
    return cfg,plan


def test_alias_speed_and_intervals():
    cfg,plan = demo()
    item, = inspect(cfg,plan)
    assert item['repeated_frames']==15
    b,a,c = item['candidates']
    assert b['free']==[[1.5,2]] and not b['fits']
    assert a['fits'] and not a['bounded']
    assert c['free']==[[0,1],[2.1,4]] and not c['fits']
    plan['segments'][0]['shots'][1][3]=.5
    item, = inspect(cfg,plan)
    assert item['repeated_frames']==20 and item['requested_seconds']==1


def test_interval_union_and_opt_out():
    assert subtract(subtract([(0,4)],1,2),1.5,3)==[(0,1),(3,4)]
    cfg,plan = demo()
    cfg['units'][0]['reuse_ok']=['b']
    assert list(inspect(cfg,plan))==[]
    plan['segments'][0]['id']=12
    with pytest.raises(ValueError):
        list(inspect(cfg,plan))
