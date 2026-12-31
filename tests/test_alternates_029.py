from yingxu_options import proposals
from copy import deepcopy

def test_contact_just_after_last_frame():
    s=dict(fps=30,min_frames=10,assets=dict(movie=dict(start=0,end=5),other=dict(start=0,end=5)),
       units=[dict(id=1,frames=90,cues=[[0,90,'A']],events=[['movie',1.5,45,'A']])])
    p=dict(segments=[dict(id=1,shots=[['movie',0,45,1,'still','cut'],['other',0,45,1,'still','cut']],fx=[[44,'tap']])])
    old=deepcopy(p)
    d=proposals(s,p)
    assert p==old and d['before']['summary']['errors']==1 and d['after']['summary']['errors']==0
    assert sum(q[2] for q in d['plan']['segments'][0]['shots'])==90
    assert d['plan']['segments'][0]['fx']==[]

def test_reading_time_and_dip():
    cfg=dict(fps=25,min_frames=15,assets=dict(clip=dict(start=0,end=20),card=dict(start=0,end=0,still=True)),
        units=[dict(id=1,frames=120,cues=[[0,120,'A']],beats=[dict(range=[40,95],min=45,text='A',assets=['card'])],
                     sound_intent=[dict(type='quiet',range=[40,95],text='read')])])
    p=dict(segments=[dict(id=1,music=[1,0,-20],shots=[['clip',0,50,1,'still','cut'],['clip',4,40,1,'still','cut'],['card',0,30,1,'still','cut']])])
    result=proposals(cfg,p)
    shot=result['plan']['segments'][0]
    assert shot['shots'][1][2]==55 and shot['dips']==[[40,95,-6]]
    assert result['after']['sections'][0]['craft']['timing']['matches'][0]['ok']
    assert proposals(cfg,result['plan'])['changes']==[]

def test_missing_shot_not_invented():
    cfg=dict(fps=25,assets=dict(room=dict(start=0,end=20)),units=[dict(id=1,frames=120,cues=[],beats=[dict(range=[40,95],min=45,text='A',assets=['missing'])])])
    p=dict(segments=[dict(id=1,shots=[['room',0,120,1,'still','cut']])])
    result=proposals(cfg,p)
    assert result['plan']==p and not result['changes']
