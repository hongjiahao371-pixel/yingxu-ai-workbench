import copy,json
import pytest
from backend import visual_detail as vd,visual_observation as vo
from test_visual_observation import response


def observation():
    data=response('SHURE','visible_text',['SHURE']);data['views'][0]['objects'][0]['text_region']=[.4,.3,.2,.2]
    return vo.parse(json.dumps(data),['a'])


def check(result,reply,budget=True,outer=None):
    calls=[]
    def extract(args):
        calls.append(args);return {'frame':{'data':'YXNk','mimeType':'image/jpeg'}}
    def ask(messages):
        assert 'SHURE' not in json.dumps(messages)
        return {'content':reply}
    out=vd.check(result,{'a':{'project_id':'p','seconds':2,'crop':outer}},extract,ask,lambda:budget)
    return out['views'][0]['objects'][0],calls


def test_blind_crop_disagreement_drops_identity_instead_of_promoting_guess():
    result=observation();obj,calls=check(result,json.dumps({'legibility':'readable','visible_text':['EDIFIER']}))
    assert calls[0]['seconds']==2 and calls[0]['crop']==[.4,.3,.2,.2]
    assert obj['identity']=='unknown' and not obj['visible_text'] and result['warnings']
    assert obj['detail_check']['status']=='conflict' and obj['detail_check']['readable_text']==['EDIFIER']


def test_agreement_stays_candidate_and_crop_is_relative_to_original_source():
    obj,calls=check(observation(),json.dumps({'legibility':'readable','visible_text':['SHURE']}),outer=[.2,.1,.5,.5])
    assert calls[0]['crop']==pytest.approx([.4,.25,.1,.1])
    assert obj['identity']=='SHURE' and obj['detail_check']['status']=='agrees'
    assert '不等于' in obj['detail_check']['scope']


@pytest.mark.parametrize('reply',['garbage','[]','{"legibility":"unclear","visible_text":[]}','{"legibility":"readable","visible_text":[4]}'])
def test_malformed_or_unclear_detail_is_not_identity_evidence(reply):
    obj,_=check(observation(),reply)
    assert obj['identity']=='unknown' and obj['detail_check']['status']=='unclear'


def test_budget_or_missing_region_never_leaves_unverified_printed_identity():
    result=observation();obj,calls=check(result,'{}',budget=False)
    assert not calls and obj['identity']=='unknown' and obj['detail_check']['status']=='unavailable'
    result=observation();result['views'][0]['objects'][0]['text_region']=None
    obj,calls=check(result,'{}');assert not calls and obj['identity']=='unknown'


def test_request_cap_demotes_extra_claims_and_failure_is_not_retried():
    data=observation();data['views'][0]['objects']=[copy.deepcopy(data['views'][0]['objects'][0]) for _ in range(3)]
    count=[]
    def fail(args):count.append(args);raise OSError('unavailable')
    vd.check(data,{'a':{'project_id':'p','seconds':2}},fail,lambda m:None,lambda:True)
    assert len(count)==2 and all(o['identity']=='unknown' for o in data['views'][0]['objects'])


def test_two_timestamps_of_same_source_do_not_collapse():
    data=observation();data['views'].append(copy.deepcopy(data['views'][0]));seen=[]
    def extract(args):seen.append(args['seconds']);return {'frame':{'data':'eA=='}}
    vd.check(data,[{'project_id':'p','seconds':2},{'project_id':'p','seconds':8}],extract,
        lambda messages:{'content':'{"legibility":"readable","visible_text":["SHURE"]}'},lambda:True)
    assert seen==[2,8]


def test_withdrawn_identity_cannot_survive_in_searchable_prose():
    data=observation();v=data['views'][0];obj=v['objects'][0]
    obj.update(kind='SHURE 耳机',appearance='shure 刻字、弧形连接件')
    v['composition']='SHURE 被木手托住';v['uncertainties']=['SHURE 可辨认，型号未知']
    data['comparison']='shure 对照候选'
    raw=copy.deepcopy(data)
    out,_=check(data,'{"legibility":"readable","visible_text":["EDIFIER"]}')
    assert 'shure' not in json.dumps(data).casefold()
    assert '弧形连接件' in out['appearance'] and '木手' in v['composition']
    assert out['detail_check']['readable_text']==['EDIFIER']
    assert raw['views'][0]['objects'][0]['identity']=='SHURE'
