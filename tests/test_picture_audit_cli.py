from copy import deepcopy
from yingxu_picture_audit import audit

def edit():
    v=dict(supported=[3.5,6.5],activity=[[3,4]],query=['group','on','off'])
    cfg=dict(fps=30,units=[dict(id=i,frames=60,cues=[[0,60,'open']],
        beats=[dict(text='goal',assets=['A'],range=[0,30],min=10,visual_check=['A'])])for i in (1,2)],
        assets={'A':dict(start=0,end=7,visual=v)})
    plan=dict(segments=[dict(id=1,shots=[['A',3,60,1,'still','cut']]),
                        dict(id=2,shots=[['A',0,60,1.5,'still','cut']],fx=[[3,'chime'],[32,'chime']])])
    return cfg,plan
def test_checks_each_shot_no_writes():
    cfg,plan=edit()
    before=deepcopy((cfg,plan))
    result=audit(cfg,plan)
    assert [x['master_frame']for x in result['flags']]==[60,63]
    assert result['frames']==120 and (cfg,plan)==before
def test_no_motion_no_guesses():
    cfg,p=edit()
    cfg['assets']['A']['visual']['activity']=[]
    p['segments'][-1]['fx']=[[4,'tap'],[31,'tap']]
    assert not audit(cfg,p)['flags']
