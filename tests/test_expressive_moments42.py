from copy import deepcopy

from backend.expressive_moments import profile


def window(kind,start=0,end=2,**kw):
    return dict(kind=kind,start=start,end=end,samples=4,text=kind,**kw)


def asset(kind,*other,still=False):
    return dict(start=0,end=0 if still else 6,still=still,expressions=[window(kind),*other])


def sequence():
    cfg=dict(fps=30,assets=dict(
        opening=asset('eye_contact',window('tongue',0,.105)),
        scale=asset('held'),feed=asset('feeding',still=True),
        rest=asset('sleep'),recall=asset('recovery',still=True)))
    u=dict(frames=300,opening=dict(turn=240))
    seg=dict(shots=[[key,0,60,1,'still','cut'] for key in cfg['assets']])
    return cfg,u,seg


def test_observed_intro_and_contrast():
    cfg,u,s=sequence()
    original=deepcopy(s)
    p=profile(cfg,u,s)
    assert p['hook']==5 and p['turn']>2.7 and p['protected']
    assert 9<p['score']<=10 and s==original
    assert 'tongue' in p['summary'] and 'sleep' in p['summary']


def test_duration_and_speed_and_transition():
    cfg,u,s=sequence()
    s['shots'][0][1:4]=[1.8,60,2]
    assert not profile(cfg,u,s)['protected']
    s['shots'][0][1:4]=[0,60,1]
    s['shots'][0][5]='fade'
    assert 'tongue' not in profile(cfg,u,s)['summary']
    s['shots'][0][1:4]=[2,60,1]
    assert profile(cfg,u,s)['hook']==0


def test_ordinary_motion_and_one_frame_are_not_evidence():
    cfg,u,s=sequence()
    lead=cfg['assets']['opening']
    lead.update(visual=dict(activity=[(0,2)]),expressions=[window('movement'),window('eye_contact',0,.033)])
    assert profile(cfg,u,s)['hook']==0
    lead['expressions']=[dict(window('eye_contact'),samples=1)]
    assert not profile(cfg,u,s)['protected']


def test_no_unsupported_gesture_or_still_action():
    cfg,u,s=sequence()
    lead=cfg['assets']['opening']
    lead['expressions']=[window('tongue')]
    assert not profile(cfg,u,s)['hook']
    lead.update(still=True,expressions=[window('eye_contact'),window('play')])
    result=profile(cfg,u,s)
    assert not result['protected'] and all(z['kind']!='play' for z in result['moments'])


def test_peak_must_be_visible():
    cfg,u,s=sequence()
    cfg['assets']['opening']['expressions']=[window('play',.1,5,peak=[3,4])]
    assert not profile(cfg,u,s)['hook']
    s['shots'][0][1]=2.8
    assert profile(cfg,u,s)['hook']>0


def test_turn_needs_immediate_before_and_after():
    cfg,u,s=sequence()
    u['opening']['turn']=221
    assert not profile(cfg,u,s)['turn']
    u['opening']['turn']=240
    s['shots'][0][0]='recall'
    assert not profile(cfg,u,s)['turn']
    s['shots'][0][0]='opening'
    s['shots'][-1][5]='fade'
    assert profile(cfg,u,s)['turn']>2


def test_only_an_opening_can_be_protected():
    cfg,u,s=sequence()
    u.pop('opening')
    assert not profile(cfg,u,s)['protected']


def test_unlabelled_source_and_invalid_records():
    cfg,u,s=sequence()
    for x in cfg['assets'].values():
        x['expressions']=[None,{},window('eye_contact',confidence=float('nan'))]
    assert profile(cfg,u,s)['score']==0


def test_repeated_annotation_cannot_inflate_score():
    cfg,u,s=sequence()
    base=profile(cfg,u,s)
    for asset in cfg['assets'].values():
        asset['expressions']*=5
    assert 0<=base['score']==profile(cfg,u,s)['score']<=10


def test_hidden_subject_and_truncated_peak():
    cfg,u,s=sequence()
    cfg['assets']['opening']['subject_range']=(1.7,2)
    assert profile(cfg,u,s)['hook']==0
    cfg['assets']['opening']=asset('eye_contact',window('tongue',1.8,2,peak=[1.84,1.98]))
    s['shots'][0][1]=1.28
    assert 'tongue' in profile(cfg,u,s)['summary']
    s['shots'][0][2]=18
    assert 'tongue' not in profile(cfg,u,s)['summary']


def test_required_relationship_before_pivot():
    cfg,u,s=sequence()
    cfg['assets']['scale']['expressions']=[]
    p=profile(cfg,u,s)
    assert p['turn']>2.5 and not p['protected']
