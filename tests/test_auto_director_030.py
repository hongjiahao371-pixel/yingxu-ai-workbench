import pytest
from copy import deepcopy
from backend.auto_director import decide
from backend.revision_review import digest

def regular():
    unit=dict(id=1,frames=150,recall=True,cues=[[0,50,'参观'],[50,100,'读数'],[100,150,'回访']],
        beats=[dict(text='读数',range=[50,100],assets=['detail'],min=40)],
        sound_intent=[dict(type='cue',range=[46,64],sounds=['chime'],text='读数')])
    return dict(fps=25,min_frames=10,assets={'wide':dict(start=1,end=20),'detail':dict(still=True,start=0,end=0)},units=[unit]),dict(segments=[dict(id=1,shots=[['wide',2,150,2,'in','cut']],labels=[],fx=[])])
def test_recall_and_source_clock():
    cfg,p=regular(); raw=deepcopy(p)
    new,r=decide(cfg,p)
    assert p==raw and r['result']==digest(new)
    assert [x[0] for x in new['segments'][0]['shots']]==['wide','detail','wide']
    assert new['segments'][0]['shots'][2][1]==10
    a=r['sections'][0]['automation']
    assert a['before']['passed']==0 and a['after']['passed']==1 and a['candidates']>0
    assert decide(cfg,new)[0]==new
@pytest.mark.parametrize("key,value",[("recall",False),("forbid",["detail"]),("locked",True)])
def test_locked_and_ineligible(key,value):
    cfg,p=regular();cfg['units'][0][key]=value
    new,r=decide(cfg,p)
    assert new['segments'][0]['shots']==p['segments'][0]['shots']
    assert r['sections'][0]['automation']['status']=='review'
def test_two_beats():
    cfg,p=regular();cfg['assets']['last']=dict(still=True,start=0,end=0)
    cfg['units'][0]['beats'].append(dict(text='回访',range=[100,150],assets=['last'],min=30))
    new,r=decide(cfg,p)
    assert r['sections'][0]['automation']['after']['passed']==2
    assert all(x[2]>=10 for x in new['segments'][0]['shots'])
def test_exact_cut_repair():
    cfg,p=regular();u=cfg['units'][0];u['beats']=[];u['sound_intent']=[]
    u.update(recorded_events=True,events=[['wide',3,50,'A'],['wide',8,100,'B']])
    p['segments'][0].update(shots=[['wide',1,50,1,'still','cut'],['wide',6,50,1,'still','snap'],['detail',0,50,1,'still','cut']],fx=[[50,'tap']])
    new,r=decide(cfg,p);row=r['sections'][0]
    assert row['automation']['after']['actions']==2
    assert not new['segments'][0]['fx']
    assert all(e['delta']==0 for e in row['events'])
    assert not r['summary']['errors'] and decide(cfg,new)[0]==new
def test_cannot_fit():
    cfg,p=regular()
    cfg['assets']['detail']=dict(start=1,end=1.1)
    new,r=decide(cfg,p)
    assert r['sections'][0]['automation']['after']['passed']==0
    assert new['segments'][0]['shots']==p['segments'][0]['shots']
def test_strict_duration():
    cfg,p=regular();p['segments'][0]['shots'][0][2]=95
    with pytest.raises(ValueError):decide(cfg,p)
    p['segments'][0]['shots'][0][2]=151
    assert sum(x[2] for x in decide(cfg,p)[0]['segments'][0]['shots'])==150
def test_unknowns():
    cfg,p=regular();p['segments'][0]['shots'][0][0]='other'
    with pytest.raises(ValueError):decide(cfg,p)
def test_rollback():
    cfg,p=regular();prior=decide(cfg,p)[0];cfg['units'][0]['recall']=False
    chosen,r=decide(cfg,p,prior)
    assert chosen==prior and r['sections'][0]['automation']['edits'][0]['kind']=='回退'
def test_no_evidence_invention():
    cfg,p=regular();u=cfg['units'][0]
    u.update(needs=[dict(text='缺操作画面',range=[0,50],assets=[],min=1)])
    _,r=decide(cfg,p)
    assert any('缺操作' in t for t in r['sections'][0]['automation']['remaining'])
