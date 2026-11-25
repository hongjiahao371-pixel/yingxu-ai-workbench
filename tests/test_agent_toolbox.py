import copy,json
import pytest
from backend import agent_toolbox as box,agent_runner as ar,agent_api,core
from test_agent_runner import project,start,wait,response


@pytest.mark.parametrize('scope',['inspect','labels','color','audio','full'])
def test_all_allowed_tools_are_reachable_and_exact_schemas_preserved(scope):
    run={'scope':scope,'delivery_directory':'C:/approved','toolbox_mode':box.MODE}
    allowed=ar.tool_defs(scope,'C:/approved')
    box.activate(run,{'tool_groups':list(box.GROUPS)})
    assert box.definitions(run)==allowed
    assert box.definitions({'scope':scope,'delivery_directory':'C:/approved'})==allowed


def test_initial_context_is_smaller_without_weakening_authority():
    run={'scope':'full','toolbox_mode':box.MODE}
    first=box.definitions(run);measure=box.metrics(run,first)
    assert measure['schema_chars']<measure['full_schema_chars']*.45
    assert 'captions_refine' in {t['function']['name'] for t in first}
    assert 'narration_patch' not in {t['function']['name'] for t in first}
    box.activate(run,{'tool_groups':['narration']})
    assert 'narration_patch' in {t['function']['name'] for t in box.definitions(run)}
    assert run['scope']=='full'


@pytest.mark.parametrize('scope',['inspect','labels','color','audio'])
def test_requested_full_discovery_cannot_grant_full_edits(scope):
    run={'scope':scope,'toolbox_mode':box.MODE,'project_id':'owned'}
    box.activate(run,{'tool_groups':['narration','picture','transfer']})
    assert 'narration_patch' not in {t['function']['name'] for t in box.definitions(run)}
    with pytest.raises(ValueError,match='不允许'):
        ar.policy(run,'narration_patch',{'project_id':'owned'})
    assert 'deliver_export' not in {t['function']['name'] for t in box.definitions(run)}


def test_load_groups_then_real_read_in_worker_without_extra_provider_calls(project,monkeypatch):
    p=project;seen=[]
    replies=[response('agent_capabilities',{'scope':'full','tool_groups':['sound','narration']}),
             response('sound_read',{'project_id':p['id'],'section':'summary'},'sound'),{'content':'已读取声音编排，未修改。'}]
    def model(config,messages,tools,vision):
        seen.append(copy.deepcopy(tools));return replies.pop(0),{}
    monkeypatch.setattr(ar,'request_model',model)
    run=wait(start(p,scope='inspect')['id'])
    assert run['status']=='review' and run['requests']==3
    assert 'sound_read' not in {t['function']['name'] for t in seen[0]}
    assert 'sound_read' in {t['function']['name'] for t in seen[1]}
    assert all('narration_patch' not in {t['function']['name'] for t in ts} for ts in seen)
    result=json.loads(next(m['content'] for m in run['messages'] if m['role']=='tool'))
    assert result['effective_scope']=='inspect'
    assert all('narration_patch' not in g['tools'] for g in result['tool_groups'])
    assert core.get_project(p['id'])==p
    assert box.definitions(ar.read(run['id']))==box.definitions(run)


def test_resume_legacy_run_discovers_tools_without_losing_past_calls(project,monkeypatch):
    monkeypatch.setattr(ar,'request_model',lambda *a:(response('project_read',{'project_id':project['id']}),{}))
    run=wait(start(project,scope='full',request_limit=1)['id'])
    for key in ('toolbox_mode','toolbox_groups','toolbox_used'):run.pop(key,None)
    ar.save(run);seen=[]
    def model(config,messages,tools,vision):
        seen.append((messages,tools));return {'content':'已读取原任务，可继续核对。'},{}
    monkeypatch.setattr(ar,'request_model',model)
    current=wait(ar.resume(run['id'],{'additional_requests':1},None)['id'])
    assert current['toolbox_mode']==box.MODE
    assert current['toolbox_used']==['project_read']
    assert any('按需加载' in m.get('content','') for m in current['messages'])
    assert current['requests']==2 and core.get_project(project['id'])==project


@pytest.mark.parametrize('groups',[['unknown'],'sound',[1]])
def test_bad_group_never_enters_state(groups):
    run={'scope':'full'}
    with pytest.raises(ValueError):box.activate(run,{'tool_groups':groups})
    assert run=={'scope':'full'}


def test_mcp_catalog_remains_complete_and_group_query_is_read_only(project):
    before=core.get_project(project['id'])
    all_tools=agent_api.execute('agent_capabilities',{},None)
    assert set(all_tools['mcp_tools'])=={t['name'] for t in agent_api.TOOLS}
    result=agent_api.execute('agent_capabilities',{'scope':'audio','tool_groups':['sound']},None)
    assert result['requested_groups']==['sound']
    assert core.get_project(project['id'])==before
