import pytest
import numpy as np
import cv2
from backend import visual_probe as vp,visual_decisions as vd,auto_director as auto

def trace():
    return {'rows':[dict(t=i*.2,quality=95,motion=.08 if i in [7,8] else .001,drift=.001,
        subject=[0,0,.4,.8],scores={'camera':{'yes':.31 if i>=10 else .22,'no':.254}}) for i in range(30)]}

def example():
    a=dict(start=0,end=6)
    u=dict(id=1,frames=100,visual_timing=True,recall=True,cues=[[0,25,'宽景'],[25,75,'动作'],[75,100,'结果']],
        beats=[dict(text='动作',range=[25,75],min=24,assets=['B'],visual_check=['B'])])
    p=dict(segments=[dict(id=1,shots=[['A',1,25,1,'still','cut'],['B',0,50,1,'still','cut'],['A',4,25,1,'still','cut']])])
    return dict(fps=25,min_frames=12,units=[u],assets=dict(A=a,B=dict(a))),p

def test_zero_shot_late_and_conservative():
    cfg,p=example()
    new=vd.enrich(cfg,{'B':trace()},{'B':['camera','yes','no']})
    assert 'source_by_asset' not in cfg['units'][0]['beats'][0]
    assert new['units'][0]['beats'][0]['source_by_asset']=={'B':[2,6]}
    revised,r=auto.decide(new,p)
    assert r['sections'][0]['automation']['before']['passed']==0
    assert revised['segments'][0]['shots'][1][1]==2
    assert auto.decide(new,revised)[0]==revised
    assert '2–6' in vd.hints(new['assets'])

def test_intersection_and_ambiguity():
    cfg,_=example();cfg['units'][0]['beats'][0].update(source_by_asset={'B':[1.5,3.5]})
    for q,expected in [(['camera','yes','no'],[2,3.5]),(['camera','yes','no',.09],[1.5,3.5])]:
        assert vd.enrich(cfg,{'B':trace()},{'B':q})['units'][0]['beats'][0]['source_by_asset']['B']==expected
    assert not vd.describe({'rows':trace()['rows'][::5]})
    assert not vd.describe(trace(),['unknown','a','b']).get('supported')

def test_joint_handles():
    cfg,p=example()
    for x,v in zip(p['segments'][0]['shots'],[12,44,44]):x[2]=v
    before=auto.decide(cfg,p)[0]
    assert [x[2] for x in before['segments'][0]['shots']]==[25,50,25]
    cfg['units'][0]['locked']=True
    assert auto.decide(cfg,p)[0]==p

def test_edge_without_semantic_override():
    cfg,p=example();r=trace()
    for x in r['rows'][:7]:x['motion']=.19
    out=vd.enrich(cfg,{'B':r})
    assert out['assets']['B']['visual']['edge']
    off=auto.decide(out,p)[0]['segments'][0]['shots'][1]
    assert off[1]>=1.7 and off[2]==50

def test_moving_target(tmp_path):
    p=tmp_path/'test.avi'
    writer=cv2.VideoWriter(str(p),cv2.VideoWriter_fourcc(*'MJPG'),10,(160,96))
    for i in range(65):
        im=np.full((96,160,3),100,np.uint8)
        cv2.rectangle(im,(15+i,25),(45+i,55),(0,255,255),-1)
        writer.write(im)
    writer.release()
    for start,hz,lim in [(1.,4,14),(0,1,3)]:
        res=vp.scan(p,start,end=6,hz=hz,limit=lim,semantic=False)
        assert res['samples']==lim and min(r['t'] for r in res['rows'])>=start
        assert res['windows'] and not res['semantic']
    with pytest.raises(ValueError):vp.scan(p,9,7)
    with pytest.raises(ValueError):vp.scan(p,hz=0)
