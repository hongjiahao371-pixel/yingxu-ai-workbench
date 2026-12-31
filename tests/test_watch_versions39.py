import pytest
from backend.content_watch import describe

@pytest.mark.parametrize('edition',[37,38,39])
def test_window_dispatch_including_real_describer(edition):
    item=dict(name='例子',certain=True,roles=['test'],confidence=.98,margin=.4,
              objects=[{'kind':'test'}],spatial='已定位',temporal='单一时刻')
    unit=dict(sight=[dict(range=[0,30],roles=['test'],sequence=True,text='动作',minimum=2)])
    result=describe(dict(edition=edition,fps=30),unit,{}, {6:item},{})
    assert result['observations'][0]['spatial']=='已定位'
    assert result['observations'][0]['temporal']=='单一时刻'
    if edition>=38:
        assert len(result['action_windows'])==1
        assert result['action_windows'][0]['state']!='ok'
    else:
        assert 'action_windows' not in result
