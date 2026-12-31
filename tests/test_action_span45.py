from copy import deepcopy
import numpy as np
import pytest
from backend import action_span45 as action, content_watch as cw


def case():
    cfg = dict(fps=30,edition=45,assets={'take':dict(roles=['leaving'],role_bounds={'leaving':[.1,2.]})})
    u = dict(frames=42)
    s = dict(shots=[['take',0,42,1,'still','cut']],labels=[[0,37,'TR','tag','起身离开']])
    seq = sorted(set(action.ticks(s,30)))
    obs = {t:dict(name='姿态',roles=['idle'] if t<39 else ['walking'],confidence=.95,
                  margin=.05,certain=(t<22 or t>=39)) for t in seq}
    panels = {(t,0):True for t in seq if 5<=t<37}
    tile = np.random.default_rng(1).integers(0,255,(100,110,3),dtype='uint8')
    images = {}
    for t in seq:
        im=np.full((200,320,3),55,dtype='uint8')
        im[55:155,125-t:235-t]=tile
        images[t]=im
    return cfg,u,s,obs,panels,images


def test_visible_completed_action_reduces_pose_conflict_to_abstention():
    cfg,u,s,obs,p,img=case()
    assert cw.describe(dict(cfg,edition=44),u,s,obs,p)['blocked']
    original=deepcopy(obs)
    result=action.assess(cfg,u,s,obs,p,img)
    row=result['labels'][0]
    assert row['review'] and row['motion']['valid'] and len(row['tail'])>=2
    new=cw.describe(cfg,u,s,obs,p)
    assert not new['blocked'] and not new['conflicts'] and new['uncertain']>0
    assert all(obs[t]['roles']==original[t]['roles'] for t in obs)
    assert cw.describe(dict(cfg,edition=44),u,s,obs,p)['blocked']


@pytest.mark.parametrize('issue',['camera','missing','duration','tail','static','cross_cut','hard','gap','object'])
def test_does_not_clear_sustained_or_unverified_conflict(issue):
    cfg,u,s,r,p,img=case()
    if issue=='camera':
        scene=np.random.default_rng(1).integers(0,255,(200,320,3),dtype='uint8')
        img={t:np.roll(scene,t,axis=1) for t in img}
    elif issue=='missing':cfg['assets']['take'].pop('role_bounds')
    elif issue=='duration':
        for t in r:r[t]['certain']=True
    elif issue=='tail':
        for t in r:
            if t>=39:r[t]['margin']=.005
    elif issue=='static':img={t:img[0] for t in img}
    elif issue=='cross_cut':
        s['shots']=[['take',0,37,1,'still','cut'],['take',0,5,1,'still','cut']]
    elif issue=='hard':
        for t in r:
            if t<20:r[t]['roles']=['drinking']
    elif issue=='gap':
        for t in list(r):
            if 20<t<36:del r[t]
    elif issue=='object':
        for t in r:
            if t<20:r[t].update(object_conflict=True,spatial='物体冲突')
    action.assess(cfg,u,s,r,p,img)
    assert cw.describe(cfg,u,s,r,p)['blocked']


def test_diagnostics_do_not_join_shots():
    cfg,u,s,r,p,img=case()
    s['labels']=[]
    u['sight']=[dict(sequence=True,range=[0,42],roles=['idle'])]
    s['shots']=[['take',0,21,1,'still','cut']]*2
    result=action.assess(cfg,u,s,r,p,img)
    assert [(x['start'],x['end'])for x in result['windows']]==[(0,21),(21,42)]
    assert all(len(x['phases'])==3 for x in result['windows'])
    assert not result['labels']
