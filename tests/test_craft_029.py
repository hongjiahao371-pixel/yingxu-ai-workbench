from backend import edit_craft as ec,revision_review as rev
import pytest, numpy as np
from copy import deepcopy
def example():
    cfg=dict(fps=30,assets={'a':dict(start=0,end=20,windows=[dict(start=5,end=7,quality=90)]),
        'b':dict(start=0,end=7)},units=[dict(id=1,frames=90,cues=[[0,25,'开场'],[25,90,'结果']],
        beats=[dict(text='结果',range=[25,90],assets=['a'],min=40)],
        sound_intent=[dict(range=[30,90],type='quiet',text='转折')])])
    return cfg,dict(segments=[dict(id=1,shots=[['a',0,40,1,'still','cut'],['b',0,50,1,'in','cut']],
        music=[1,0,-20],fx=[[35,'tap']])])
def test_separate_layers():
    cfg,p=example();snapshot=deepcopy(p)
    out,r=rev.evaluate(cfg,p)
    assert p==out==snapshot
    c=r['sections'][0]['craft']
    assert c['timing']['matches'][0]['overlap']==15
    assert any('5.00' in q['text']for q in c['selection']['notes'])
    assert '时机' in ec.feedback(c) and '声音' in ec.feedback(c)
def test_gaps():
    cfg,p=example()
    p['segments'][0]['shots']=[['a',0,45,1,'still','cut'],['b',0,20,1,'in','cut'],['a',2,25,1,'in','cut']]
    m=rev.evaluate(cfg,p)[1]['sections'][0]['craft']['timing']['matches'][0]
    assert (m['overlap'],m['longest'],m['ok'])==(45,25,False)
def test_time_conversion():
    cfg,p=example();u=cfg['units'][0]
    u['beats'][0].update(source_by_asset={'a':[2,3]},min=12)
    p['segments'][0]['shots'][0][3]=2
    m=rev.evaluate(cfg,p)[1]['sections'][0]['craft']['timing']['matches'][0]
    assert m['first']==30 and m['overlap']==10
def test_envelope():
    _,p=example();s=p['segments'][0];s['dips']=[[30,60,-6]]
    gain=ec.bed_envelope(3000,1000,30,s)
    assert np.all(gain[:1000]==1) and np.all(gain[2000:]==1) and np.isclose(gain[1500],10**(-.3))
    assert np.max(abs(np.diff(gain)))<.02
@pytest.mark.parametrize('x',[[1,5,-1],[5,99,-5],[2,1,-4],[True,4,-3],[0,20,float('nan')]])
def test_reject(x):
    cfg,p=example();p['segments'][0]['dips']=[x]
    with pytest.raises(ValueError):rev.evaluate(cfg,p)
def test_ordinary():
    p=dict(revision=2,assets=[dict(id='a',kind='video',duration=12)],fps=30,
       scenes=[dict(id='s',asset_id='a',source_in=1,frames=90,speed=2)],
       captions=[dict(start=0,end=3,text='但其实他生病了')],sound_design={'cues':[{'scene_id':'s','type':'tap','offset':.1}]})
    row=rev.read(p)['sections'][0]
    assert row['start_frame']==0 and len(row['craft']['sound']['notes'])==2
    rev.bind(p,rev.read(p));p['sound_design']['cues']=[]
    assert '失效' in rev.read(p)['scope']
def test_unknown_source():
    cfg,p=example();cfg['units'][0]['beats'][0]['assets']=[]
    assert not rev.evaluate(cfg,p)[1]['sections'][0]['craft']['timing']['matches'][0]['ok']
