import pytest
from copy import deepcopy
from backend import revision_review as rr
from yingxu_recheck import inspect, check_objects


def test_ambiguous_repeats_and_explicit_exclusions():
    cfg = dict(units=[dict(sight=[dict(text='近景',range=[1,30],roles=['water'])])],
               content_bank=dict(rows=[dict(name='水面',roles=['water'])]))
    z = dict(frame=8,status='match',text='已检出「摄像机」',subject='水面')
    obs = [z,dict(z,frame=11,status='uncertain'),dict(z,frame=30)]
    c = dict(name='复审',hash='y',blocked=False,content=dict(missed=['近景'],observations=obs))
    s = dict(winner='复审',candidates=[c,dict(name='初剪',hash='x',blocked=False,content={})])
    report = dict(schema=rr.digest(cfg),sections=[dict(screening=s)])
    before = deepcopy(report)
    assert inspect(cfg,report)['cases'][0]['priority_review']
    rules = [dict(labels=['摄像机'],exclude_scenes=['水面'])]
    assert check_objects(cfg,report,rules)[0]['review']=='初剪'
    assert before == report
    obs.pop()
    assert not check_objects(cfg,report,rules)
    obs.append(dict(z,frame=13,status='conflict'))
    assert not inspect(cfg,dict(report=report))['cases'][0]['priority_review']
    with pytest.raises(ValueError):
        inspect(dict(cfg,fps=25),report)
    with pytest.raises(ValueError):
        check_objects(dict(cfg,fps=25),report,rules)