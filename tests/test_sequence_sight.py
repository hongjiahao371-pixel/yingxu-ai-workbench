import numpy as np
from backend import sequence_sight as seq


def track(cut=False,frozen=False):
    unit={'sight':[dict(sequence=True,roles=['drink'],range=[0,24])]}
    shots=[['a',0,12,1,'still','cut'],['b',1,12,1,'still','cut']] if cut else [['a',0,24,1,'still','cut']]
    obs={t:dict(certain=t==8,name='喝水',roles=['drink'],confidence=.91,margin=.028 if t==8 else .014) for t in [2,8,14,20]}
    frames={t:np.full((10,10),2 if frozen else t,np.uint8)for t in obs}
    result=seq.series({'fps':30},unit,{'shots':shots},obs,frames)
    return result,seq.check_window(obs,unit['sight'][0],30)


def test_cut_and_pause_never_create_actions():
    assert track()[0]['rescued']==3 and track()[1]=='ok'
    for opts in (dict(frozen=True),dict(cut=True)):
        r,v=track(**opts)
        assert r['rescued']==0 and v=='review'


def test_two_conditions_for_wrong_pointer():
    cfg=dict(camera_absent=['碗'],fps=30)
    def check(hits,name='碗',text='摄像头'):
        poses={f:dict(certain=True,name=name,objects=[dict(kind=o)for o in hits])for f in [2,10]}
        return seq.spatial(cfg,{},dict(labels=[[0,15,'TR','tag',text]]),poses,{(2,0):True,(10,0):True})['conflicts']
    assert check(['bowl'])==2
    assert check([])==check(['camera','bowl'])==check(['bowl'],'其他')==check(['bowl'],text='摄像头视角')==0
