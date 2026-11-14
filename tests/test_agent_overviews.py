import copy
import pytest
from backend import core,narration,agent_api,agent_overviews
from test_narration import voice,args
from test_narration_local_review import make_review


def test_asset_pages_bound_payload_keep_original_indices_and_full_detail(voice):
    p,_=voice
    p['assets']=[{'id':str(i),'name':f'Q2 贝加尔湖畔 {i}','kind':'audio','duration':120,
        'path':f'Z:/recordings/{i}.wav','description':'x'*600,'probe':{'huge':'z'*50000}}
        for i in range(55)]
    core.save_project(p);before=core.get_project(p['id']);rows=[];offset=0
    while offset is not None:
        result=agent_api.execute('project_read',{'project_id':p['id'],'section':'asset_overview','offset':offset,'limit':100},None)
        assert len(core.dump(result))<14000
        assert all('probe' not in item for item in result['items'])
        rows.extend(result['items']);offset=result['next_offset']
    assert [r['index'] for r in rows]==list(range(55))
    assert core.get_project(p['id'])==before
    detail=agent_api.execute('project_read',{'project_id':p['id'],'section':'assets','offset':rows[-1]['index'],'limit':1},None)
    assert detail['items'][0]['probe']['huge']=='z'*50000


def test_asset_filter_normalizes_case_and_preserves_source_index(voice):
    p,_=voice;p['assets'][0]['name']='Ｑ２ 贝加尔湖畔';core.save_project(p)
    r=agent_api.execute('project_read',{'project_id':p['id'],'section':'asset_overview','query':'q2','kind':'audio'},None)
    assert r['total']==1 and r['items'][0]['index']==0
    r=agent_api.execute('project_read',{'project_id':p['id'],'section':'asset_overview','query':'q2','kind':'video'},None)
    assert r['total']==0 and r['next_offset'] is None


def test_selected_take_overview_contains_actual_text_and_filter_anchor(voice):
    p,_=voice;narration.save_plan(args(p));before=core.get_project(p['id'])
    r=agent_api.execute('narration_read',{'project_id':p['id'],'section':'draft_overview','query':'连接'},None)
    assert r['total']==1 and r['items'][0]['index']==1
    assert r['items'][0]['take_id']=='next' and r['items'][0]['text']=='接下来是连接方式的升级'
    assert 'reason' not in r['items'][0] and core.get_project(p['id'])==before


def test_take_overview_uses_bound_local_evidence_and_explicit_captions(voice,monkeypatch):
    p,_=voice;report=make_review(p,monkeypatch);a=args(p)
    a['takes'][0].update(source_start=1.2,source_end=1.9,source_review_id=report['id'],reason='已核对完整句尾')
    a['takes'][1]['text']='连接方式，接着试听'
    narration.save_plan(a);before=core.get_project(p['id'])
    r=agent_api.execute('narration_read',{'project_id':p['id'],'section':'draft_overview'},None)
    assert [x['text'] for x in r['items']]==['完整句尾','连接方式，接着试听']
    assert r['items'][0]['insert_count']==1 and core.get_project(p['id'])==before


@pytest.mark.parametrize('tool,section',[('project_read','assets'),('narration_read','draft_takes')])
def test_query_rejected_on_unsearchable_sections(voice,tool,section):
    p,_=voice
    with pytest.raises(ValueError,match='仅用于'):
        agent_api.execute(tool,{'project_id':p['id'],'section':section,'query':'q2'},None)


def test_overview_rejects_missing_or_stale_draft(voice):
    p,_=voice
    with pytest.raises(ValueError,match='当前来源'):agent_overviews.takes(p,{})
    narration.save_plan(args(p));p=core.get_project(p['id'])
    p['source_transcript']['captions'][0]['text']='changed'
    with pytest.raises(ValueError,match='当前来源'):agent_overviews.takes(p,{})


@pytest.mark.parametrize('change',[{'query':'x'*301},{'query':3},{'kind':'unknown'}])
def test_overview_rejects_invalid_filter(voice,change):
    p,_=voice
    with pytest.raises(ValueError):agent_overviews.assets(p,change)
