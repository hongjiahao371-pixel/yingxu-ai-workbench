from copy import deepcopy
from pathlib import Path
import pytest
from backend import auto_director as ad, minimax47 as mm, quality46, opening_story
from yingxu_minimax import bundle, submit


def shot(key,start=0,n=60):
    return [key,start,n,1,'still','cut']


def fixture():
    unit=dict(id=1,frames=180,cues=[[0,60,'转身'],[60,120,'用标尺量8厘米'],[120,180,'展示']])
    seg=dict(id=1,shots=[shot('a',2),shot('b'),shot('c')],labels=[],fx=[],focus=[],music=[1,0,-18])
    lib={k:dict(start=0,end=10,roles=[role],expressions=[
                dict(kind=act,start=2,end=5,samples=12,confidence=.96)])
         for k,role,act in [('a','ruler','check'),('b','room','pause'),
                            ('c','result','end'),('d','device','rotate')]}
    cfg=dict(edition=47,editor_model='MiniMax-M3.1-Flash',units=[unit],assets=lib,
             fps=30,min_frames=10,max_shots=6)
    return cfg,unit,seg


def test_automatic_path_and_single_repair_agree():
    cfg,u,s=fixture()
    s['labels']=[[4,49,'TL','note','握持细节']]
    plan=dict(segments=[s])
    saved=deepcopy(plan)
    for result,report in (ad.decide(cfg,plan), quality46.repair(cfg,plan)):
        assert report['engine']=='0.47'
        assert result['segments'][0]['labels']==[[4,49,'TL','tag','握持细节']]
        assert any(x['kind']=='leader' and x['action']=='apply' for x in report['sections'][0]['minimax47']['items'])
        assert not mm.neutralize(cfg,u,result['segments'][0])[1]
    assert plan==saved


@pytest.mark.parametrize('guard',['preserve_labels','locked','confirmed_labels','label_anchors','pointers','asset','legacy','other','off'])
def test_pointer_protections(guard):
    cfg,u,s=fixture()
    s['labels']=[[47,90,'TL','note','接缝']]
    if guard=='asset':cfg['assets']['b']['pointers']=True
    elif guard=='legacy':cfg['edition']=46
    elif guard=='other':cfg['editor_model']='other'
    elif guard=='off':cfg['minimax_review']=False
    elif guard=='confirmed_labels':u[guard]=deepcopy(s['labels'])
    else:u[guard]=True
    assert mm.neutralize(cfg,u,s)==(s,[])


def setup_pair():
    cfg,u,s=fixture()
    u.update(opening=dict(pool=['d','a','c'],evidence=[
        dict(cue=0,kinds=['rotate'],seconds=1,video=True),
        dict(cue=1,roles=['ruler'],kinds=['check'],seconds=1,video=True)]),
        alternates=['d','a','c'],recall=True)
    s['labels']=[[60,120,'TL','number','8厘米']]
    return cfg,u,s


def test_paired_cues_preserve_clock():
    cfg,u,s=setup_pair()
    base=deepcopy(s)
    trials=mm.pair(cfg,u,[dict(segment=s)])
    assert len(trials)==2
    chosen=trials[1]['segment']
    assert [x[0] for x in chosen['shots']]==['d','a','c']
    assert opening_story.profile(cfg,u,chosen)['matched']==2
    assert dict(chosen,shots=s['shots'])==s==base
    assert [x[2] for x in chosen['shots']]==[60,60,60]


@pytest.mark.parametrize('guard',['locked','preserve_shots','sync_sound','fx','occupied','anchor','meaning','forbidden'])
def test_pair_veto(guard):
    cfg,u,s=setup_pair()
    if guard=='fx':s['fx']=[[40,'tap']]
    elif guard=='occupied':u['opening']['later_shots']=[shot('d',0,290)]
    elif guard=='anchor':u['label_anchors']={'8厘米':[1,2]}
    elif guard=='meaning':s['labels'][0][4]='8元价格'
    elif guard=='forbidden':u['forbid']=['d']
    else:u[guard]=True
    assert mm.pair(cfg,u,[dict(segment=s)])==[dict(segment=s)]


def test_clock_repair_and_ambiguous_cases():
    cfg,u,s=fixture()
    u['events']=[['a',1,30,'一'],['b',3,90,'二'],['c',5,150,'三']]
    s['shots']=[shot(k,0,49)for k in 'abc']
    before=deepcopy(s)
    fixed,log=ad._normalize(cfg,u,s)
    assert sum(x[2] for x in fixed['shots'])==180 and s==before
    assert [e['delta'] for e in ad._row(cfg,u,fixed)['events']]==[0,0,0]
    assert '逐镜' in log[0]['text']
    for changes in [dict(locked=True),dict(events=[]),dict(events=u['events'][::-1][:2])]:
        with pytest.raises(ValueError):
            ad._normalize(cfg,dict(u,**changes),s)
    with pytest.raises(ValueError):
        ad._normalize(dict(cfg,edition=46),u,s)


def test_no_cloud_in_preview(tmp_path,capsys):
    brief=tmp_path/'brief.txt'
    img=tmp_path/'index.jpg'
    out=tmp_path/'plan.json'
    brief.write_text('本地简报',encoding='utf8')
    img.write_bytes(bytes.fromhex('ffd8ff00ffd9'))
    digest,_=bundle(brief,[img])
    submit(brief,[img],None,out,None)
    assert digest in capsys.readouterr().out and not out.exists()
    brief.write_text('已修改',encoding='utf8')
    cfg=dict(model='MiniMax-M3.1-Flash',base_url='https://api.minimax.cn/v1')
    with pytest.raises(ValueError):
        submit(brief,[img],None,out,digest,cfg)
    with pytest.raises(ValueError):
        submit(brief,[img],None,out,bundle(brief,[img])[0],dict(cfg,base_url='https://invalid.example/v1'))
    assert not out.exists()
