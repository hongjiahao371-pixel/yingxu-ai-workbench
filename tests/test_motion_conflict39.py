import pytest
from backend.content_watch import describe

def observe(edition=39,text='在旁张望',seen=True,role='drinking',certain=True,ticks=(4,12,16),cross=False):
    items={t:dict(name='行为',certain=certain,roles=[role],confidence=.96,margin=.35)for t in ticks}
    shots=[['x',0,n,1,'still','cut']for n in ([15,15] if cross else [30])]
    data=dict(shots=shots,labels=[[1,26,'TL','tag',text]])
    return describe(dict(edition=edition,fps=30),{},data,items,{(t,0):seen for t in ticks})
def test_genuine_opposed_caption():
    assert observe()['blocked'] and observe()['conflicts']==2
    assert observe(text='仅停留')['blocked']
@pytest.mark.parametrize('change',[dict(edition=38),dict(text='不是在旁张望'),dict(text='路过还是喝水？'),dict(seen=None),dict(certain=False),dict(ticks=(2,3,4)),dict(ticks=(1,11)),dict(role='contrast'),dict(cross=True),dict(text='同一镜头')])
def test_abstain(change):
    assert not observe(**change)['blocked']

@pytest.mark.parametrize('text',['只是路过？','路过还是在喝水','是否只是路过'])
def test_question_is_not_an_action_claim(text):
    assert not observe(text=text)['blocked']
    assert observe(text='路过')['blocked']
    assert observe(text=text,seen=False)['blocked']
