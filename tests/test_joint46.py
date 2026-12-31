"""The allocator accepts a pair only when both editorial contracts survive."""
from copy import deepcopy
import pytest

from backend import joint46


def pair():
    def section(i):
        return dict(id=i, frames=60, cues=[[0,60,'示例']], recall=True,
                    intent=[dict(cue=0,direct=['sample'])],
                    sight=[dict(roles=['operation'], range=[0,60], sequence=True)])
    cfg = dict(edition=46,fps=30,min_frames=15,units=[section(1),section(2)],
               assets={'a':dict(start=0,end=4,roles=['operation','sample'])})
    segments = [dict(id=i,shots=[['a',1,60,1,'still','cut']],labels=[],fx=[],
                     music=[1,0,-20]) for i in (1,2)]
    return cfg,segments


def test_source_budget_uses_both_ends_and_preserves_cut_grid():
    cfg,segments = pair()
    original = deepcopy(segments)
    result,notes = joint46.apply(cfg,segments)
    assert original==segments
    assert all(r[0]['action']=='apply' for r in notes)
    assert joint46._cost(cfg,result)==(0,0,0)
    assert [s['shots'][0][1] for s in result]==[0,2]
    assert all(dict(a,shots=b['shots'])==b for a,b in zip(result,original))
    assert joint46.apply(cfg,result)[0]==result


def test_alias_and_speed():
    cfg,segments=pair()
    cfg['assets']['a'].update(end=3.4,retime_ok=True,source_id='take')
    cfg['assets']['b']=dict(cfg['assets']['a'],source_offset=.1,end=3.3)
    segments[1]['shots'][0][0]='b'
    result,_ = joint46.apply(cfg,segments)
    assert joint46._cost(cfg,result)==(0,0,0)
    assert all(.8<=s['shots'][0][3]<=1 for s in result)


@pytest.mark.parametrize('flag',['locked','source_audio','confirmed_fx','preserve_shots','events',
                                 'confirmed_labels','action_windows','confirmed_shots','keep_audio',
                                 'response_windows','original_audio','opening'])
def test_freeze_sensitive_takes(flag):
    cfg,segments=pair()
    for unit in cfg['units']:
        unit[flag]=[dict(range=[0,60])] if flag=='response_windows' else True
    assert joint46.apply(cfg,segments)[0]==segments


@pytest.mark.parametrize('flag',['soft','dark','unsafe','edge'])
def test_no_improvement_by_unusable_footage(flag):
    cfg,segments=pair()
    cfg['assets']['a']['visual']={flag:[[0,1.5],[2.5,4]]}
    assert joint46.apply(cfg,segments)[0]==segments


def test_no_improvement_by_losing_the_action_or_moving_reprises():
    cfg,segments=pair()
    cfg['assets']['a']['role_bounds']={'operation':[1,3]}
    assert joint46.apply(cfg,segments)[0]==segments
    del cfg['assets']['a']['role_bounds']
    cfg['units'][1]['reuse_ok']=['a']
    assert joint46.apply(cfg,segments)[0]==segments


def three():
    cfg,segments = pair()
    a=cfg['assets']['a']
    a['end']=2
    for seg in segments:
        seg['shots'][0][1]=0
    cfg['assets']['b']=dict(a,roles=['operation','sample','pet'])
    cfg['assets']['c']=dict(a,roles=['pet'],expressions=[
        dict(kind='turn',start=0,end=2,samples=12,confidence=.9)])
    cfg['units'][1]['alternates']=['a','b']
    cfg['units'].insert(0,dict(id=0,frames=60,recall=True,alternates=['b','c'],
        cues=[[0,60,'回应']],intent=[dict(cue=0,direct=['pet'])],
        response_windows=[dict(range=[0,60],roles=['pet'],pool=['c'])]))
    segments.insert(0,dict(deepcopy(segments[0]),id=0))
    segments[0]['shots'][0][0]='b'
    return cfg,segments


def test_rereserve_reaction_and_sample_atomically():
    cfg,segments=three()
    result,notes=joint46.apply(cfg,segments)
    assert [s['shots'][0][0] for s in result]==['c','a','b']
    assert notes[0] and notes[2]
    assert joint46._cost(cfg,result)==(0,0,0)


@pytest.mark.parametrize('flag',['no_proof','unsuitable','confirmed','fixed','forbid','audio'])
def test_no_partial_trade(flag):
    cfg,segments=three()
    if flag=='no_proof':
        cfg['assets']['c']['expressions']=[]
    elif flag=='unsuitable':
        cfg['assets']['c']['roles']=['test']
    elif flag=='confirmed':
        segments[0]['confirmed_labels']=True
    elif flag=='fixed':
        cfg['assets']['b']['locked']=True
    elif flag=='forbid':
        cfg['units'][0]['forbid']=['c']
    else:
        segments[0]['fx']=[[12,'ding']]
    assert joint46.apply(cfg,segments)[0]==segments


def test_claim_and_response_pool_require_real_evidence():
    cfg,segments=three()
    segments[-1]['labels']=[[0,48,'TR','tag','装置与量具同框']]
    cfg['units'][-1]['coframe_claims']={'装置与量具同框':['operation','gauge']}
    cfg['assets']['a']['roles'].append('gauge')
    assert joint46.apply(cfg,segments)[0]==segments
    segments[-1]['labels']=[]
    cfg['units'][0]['response_windows'][0]['subject_roles']=['operator']
    assert joint46.apply(cfg,segments)[0]==segments


def test_locked_context_and_action_evidence_survive_two_pairs():
    cfg,segments=three()
    cfg['assets']['d']=dict(start=0,end=4,roles=['sample','operation'],
                           role_bounds={'operation':[.5,3.5]},retime_ok=True)
    for i in (1,2):
        cfg['units'][i]['frames']=120
        cfg['units'][i]['cues'][0][1]=120
        cfg['units'][i]['sight'][0]['range'][1]=120
        if i==1:
            segments[i]['shots'].insert(0,['d',1.2,60,.8,'still','cut'])
        else:
            segments[i]['shots'].append(['d',1.2,60,.8,'still','cut'])
    result,logs=joint46.apply(cfg,segments)
    assert joint46._cost(cfg,result)==(0,0,0)
    assert all([x[2] for x in new['shots']]==[x[2] for x in old['shots']]
               for new,old in zip(result,segments))
    assert all(.5<=x[1] and x[1]+x[2]*x[3]/30 <= 3.5+1e-6
               for seg in result for x in seg['shots'] if x[0]=='d')
    assert all(note['action'] in ('keep','apply') and note['kind']=='跨段联合选镜'
               for history in logs for note in history)
