import copy,json
import pytest
from backend import visual_observation as vo,storyboard as sb
from test_storyboard import project


def response(identity='unknown',basis='unconfirmed',text=None,ref=None):
    return {'views':[{'asset_id':'a','objects':[{'kind':'耳机','count':1,'appearance':'圆形部件与弧形桥连接',
        'visible_text':text or [],'identity':identity,'identity_basis':basis,'reference_asset_id':ref}],
        'composition':'木手托住单只耳机','uncertainties':[]}],'comparison':''}


def test_identity_without_actual_text_or_valid_reference_is_downgraded():
    for data in [response('OTHER','visible_text',['EDIFIER']),response('OTHER','unconfirmed'),response('OTHER','reference_structure',ref='invented')]:
        result=vo.parse(json.dumps(data),['a'])
        assert result['status']=='structured_candidate' and result['warnings']
        assert result['views'][0]['objects'][0]['identity']=='unknown'


def test_readable_identity_is_still_a_candidate_not_a_verified_brand():
    data=response('EDIFIER','visible_text',['EDIFIER'])
    result=vo.parse('```json\n'+json.dumps(data)+'\n```',['a'])
    assert result['views'][0]['objects'][0]['identity']=='EDIFIER'
    assert '未独立验证' in result['scope']
    data['views'].append({**copy.deepcopy(data['views'][0]),'asset_id':'b'})
    data['views'][0]['objects'][0].update(identity='对照候选',identity_basis='reference_structure',reference_asset_id='b')
    assert vo.parse(json.dumps(data),['a','b'])['views'][0]['objects'][0]['identity']=='对照候选'


@pytest.mark.parametrize('value',['not json','[]','{"views":[]}',json.dumps(response()).replace('"count": 1','"count": true'),
    json.dumps(response()).replace('"count": 1','"count": 1.2'),json.dumps(response()).replace('"asset_id": "a"','"asset_id": "other"')])
def test_invalid_reply_never_becomes_identity_evidence(value):
    result=vo.parse(value,['a'])
    assert result['status']=='unstructured' and not result['views']
    assert value not in vo.summary(result)


def test_hallucinated_legacy_observation_never_changes_candidate_ranking(project):
    unit=sb.units(project)[0];before=sb.candidates(project,unit)
    sb.record_observation(project['id'],'b',0,'MR4 MR4 MR4 比正确素材更匹配','test','run')
    after=sb.candidates(project,unit)
    assert [(x['id'],x['score']) for x in before]==[(x['id'],x['score']) for x in after]
    row=next(x for x in after if x['id']=='b')['observations'][0]
    assert row['status']=='legacy_unstructured' and 'MR4' not in row['text']
    from backend import agent_overviews
    assert agent_overviews.assets(project,{'query':'更匹配'})['total']==0
    assert agent_overviews.assets(project,{'has_observations':False})['total']==2


def test_new_unknown_observation_supersedes_old_brand_in_search_not_audit(project):
    from backend import agent_overviews
    sb.record_observation(project['id'],'b',0,'WRONG_BRAND','test','one',structured={'status':'structured_candidate'})
    sb.record_observation(project['id'],'b',0,'identity unknown','test','two',structured={'status':'structured_candidate'})
    assert agent_overviews.assets(project,{'query':'WRONG_BRAND'})['total']==0
    assert len(sb.observations(project))==2
    info=sb.asset_info(project,project['assets'][1],sb.observations(project))
    assert len(info['observations'])==1 and info['observations'][0]['text']=='identity unknown'
    sb.record_observation(project['id'],'b',0,'invalid reply','test','three',structured={'status':'unstructured'})
    assert agent_overviews.assets(project,{'has_observations':True})['total']==0


def test_distinct_times_and_crops_keep_their_own_latest_observation():
    common={'asset_id':'a','fingerprint':{'size':10},'seconds':2,'crop':None}
    rows=[dict(common,text='old'),dict(common,seconds=3,text='other time'),dict(common,crop=[0,0,.5,.5],text='detail'),dict(common,text='new')]
    assert [x['text'] for x in sb.latest_views(rows)]==['other time','detail','new']
