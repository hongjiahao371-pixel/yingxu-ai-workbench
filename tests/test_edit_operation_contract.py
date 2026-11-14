import pytest
from backend import agent_api as api,agent_runner as ar

def args(operation):return dict(project_id='test',expected_revision=0,scope='full',operations=[operation])

@pytest.mark.parametrize('operation',[{'operation':'update_scene','scene_id':'a','patch':{'exposure':.1}},
    {'scene_id':'a','patch':{'exposure':.1}}, {'op':'labels','id':'a','value':[]}])
def test_actual_model_invalid_operations_fail_at_contract_boundary(operation):
    with pytest.raises(ValueError,match=r'工具参数无效：operations.0'):
        api.validate_arguments('project_edit',args(operation))

def test_mcp_and_internal_agent_share_explicit_edit_operation_schema():
    entry=next(t for t in api.TOOLS if t['name']=='project_edit')
    inner=next(t['function'] for t in ar.tool_defs('full') if t['function']['name']=='project_edit')
    assert inner['parameters']['properties']['operations']==entry['inputSchema']['properties']['operations']
    schema=inner['parameters']['properties']['operations']['items']
    assert schema['required']==['op'] and schema['additionalProperties'] is False
    assert api.rules()['operation_schema']==schema
    api.validate_arguments('project_edit',args({'op':'update_scene','scene_id':'a','patch':{'labels':[{'primary':'产品','secondary':'参数','x':.5,'y':.1}]}}))
