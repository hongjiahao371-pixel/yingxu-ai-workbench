from copy import deepcopy
import pytest
from backend import authored_opening as screen


def story():
    units=[]
    assets={k:dict(start=0,end=12,roles=[r],moments=[[0,8,'姿态']])
            for k,r in [('bed','pet'),('gaze','pet'),('hug','size'),('nap','rest'),
                        ('doze','rest'),('old','memory'),('new','memory')]}
    assets['gaze'].update(roles=['pet','contrast'],moments=[[0,.6,'看镜头']],
                          visual=dict(edge=[[1,3]],soft=[[3,12]]))
    assets['bed']['visual']=dict(activity=[[0,6]])
    u=dict(id=1,frames=240,recall=True,alternates=['bed','gaze','nap','doze','hug'],
           opening=dict(turn=180,life_roles=['rest'],turn_roles=['memory'],
                        reserve_roles=['contrast'],expressive_pool=['gaze']),
           cues=[[i*60,i*60+60,str(i)] for i in range(4)],
           beats=[dict(text='档案',assets=['old','new'],range=[180,240],min=40)],
           story=[dict(cue=i,roles=[k])for i,k in enumerate(['pet','size','rest','memory'])],
           intent=[dict(cue=i,direct=[k])for i,k in enumerate(['pet','size','rest','memory'])])
    units.append(u)
    seg=dict(id=1,shots=[[k,t,60,1,'still','cut'] for k,t in
                         [('bed',0),('hug',4),('nap',1),('old',1)]],
             labels=[],fx=[],music=[1,0,-18],focus=[])
    orig=deepcopy(seg)
    for j,k in [(0,'gaze'),(2,'doze'),(3,'new')]:
        orig['shots'][j][0]=k
    return dict(edition=42,fps=30,min_frames=15,max_shots=6,assets=assets,units=units),u,orig,seg


def test_authors_pose_and_tail_survive_low_motion():
    c,u,orig,s=story()
    before=deepcopy((c,u,orig,s))
    r=screen.options(c,u,orig,s)
    assert 2<=len(r)<=3
    assert r[0]['authored'] and r[0]['segment']==orig
    assert any(x['segment']['shots'][0][0]=='bed' for x in r)
    for x in r:
        assert dict(x['segment'],shots=[])==dict(s,shots=[])
        x['segment']['shots'].clear()
    assert before==(c,u,orig,s)


def test_only_explicit_permission_can_borrow_an_expression():
    c,u,_,s=story()
    r=screen.options(c,u,s,s)
    assert r[1]['segment']['shots'][0][:3]==['gaze',0,30]
    assert r[1]['segment']['shots'][1][:3]==['hug',3,90]
    u['opening']['later_shots']=[['gaze',0,30,1,'still','cut']]
    assert '重合' in screen.options(c,u,s,s)[1]['reason']
    u['opening']['expressive_pool']=[]
    assert all(x['segment']['shots'][0][0]!='gaze'for x in screen.options(c,u,s,s))


@pytest.mark.parametrize('bad',[[],[['bed',0,120,1,'still','cut']], [[]],None,
                                [['old',0,60,1,'still','cut']]*4])
def test_invalid_or_irrelevant_source_cannot_win_by_default(bad):
    c,u,orig,s=story()
    orig['shots']=bad
    r=screen.options(c,u,orig,s)
    assert not r[0]['authored']
    assert r[0]['segment']['shots'][0][0]=='bed'


@pytest.mark.parametrize('field,pin',[('fx',[[20,'tap']]),('labels',[[12,39,'TL','tag','观察']])])
def test_protect_sound_and_label(field,pin):
    c,u,orig,s=story()
    s[field]=pin
    r=screen.options(c,u,orig,s)
    assert all(x['segment']['shots'][0]==s['shots'][0] for x in r)


def test_hard_lock_and_exclusions():
    c,u,orig,s=story()
    assert [a['segment']for a in screen.options(c,dict(u,locked=True),orig,s)]==[s]
    c['assets']['gaze']['excluded']=True
    assert all(x['segment']['shots'][0][0]!='gaze' for x in screen.options(c,u,orig,s))


def test_legal_fallback_keeps_authored_life_beat():
    c,u,orig,s=story()
    orig['shots'][0][1]=13
    item=screen.options(c,u,orig,s)[0]
    assert not item['authored']
    assert item['segment']['shots'][0]==s['shots'][0]
    assert item['segment']['shots'][2:]==orig['shots'][2:]


def test_explicit_source_alias_reservation_overrides_portrait_permission():
    c,u,_,s=story()
    c['assets']['alias']=dict(c['assets']['gaze'],source_id='gaze')
    u['opening']['reserve_assets']=['alias']
    assert all(x['segment']['shots'][0][0]!='gaze'for x in screen.options(c,u,s,s))
