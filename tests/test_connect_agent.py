import json,sys
from pathlib import Path
import pytest
from connect_agent import configure,server_config,check_bridge

@pytest.fixture
def entry(tmp_path):
    app=tmp_path/'工作台 with spaces';app.mkdir()
    (app/'agent_mcp.py').write_text('# bridge',encoding='utf-8')
    return server_config(app,sys.executable)

def test_preview_preserves_file_and_apply_backs_up_opaque_settings(tmp_path,entry):
    path=tmp_path/'config.json'
    original=b'{"hooks":{"custom":true},"mcp":{"servers":{"other":{"env":{"TOKEN":"private"}}}}}'
    path.write_bytes(original)
    assert configure(path,entry)['changed']
    assert path.read_bytes()==original
    result=configure(path,entry,apply=True)
    assert Path(result['backup']).read_bytes()==original
    saved=json.loads(path.read_text(encoding='utf-8'))
    assert saved['hooks']=={'custom':True}
    assert saved['mcp']['servers']['other']['env']['TOKEN']=='private'
    assert saved['mcp']['servers']['yingxu-workbench']==entry
    assert 'private' not in str(result)
    assert not configure(path,entry,apply=True)['changed']
    assert len(list(tmp_path.glob('*.bak')))==1

def test_conflict_requires_explicit_replace_and_backups(tmp_path,entry):
    path=tmp_path/'config.json';old={'mcp':{'servers':{'yingxu-workbench':{'enabled':False}}}}
    path.write_text(json.dumps(old),encoding='utf-8')
    with pytest.raises(ValueError,match='同名'):configure(path,entry,apply=True)
    assert json.loads(path.read_text())==old
    assert configure(path,entry,apply=True,replace=True)['applied']

@pytest.mark.parametrize('content',['[]','{bad','{"mcp":[]}','{"mcp":{"servers":null}}'])
def test_malformed_config_is_not_overwritten(tmp_path,entry,content):
    path=tmp_path/'config.json';path.write_text(content,encoding='utf-8')
    with pytest.raises(ValueError):configure(path,entry,apply=True)
    assert path.read_text(encoding='utf-8')==content

def test_first_native_server_must_not_silence_fallback(tmp_path,entry):
    path=tmp_path/'config.json';fallback=tmp_path/'fallback.json'
    fallback.write_text('{"mcpServers":{"existing":{"command":"anything"}}}',encoding='utf-8')
    with pytest.raises(ValueError,match='失效'):configure(path,entry,apply=True,fallback_path=fallback)
    assert not path.exists()

def test_native_servers_already_shadow_fallback(tmp_path,entry):
    path=tmp_path/'config.json';fallback=tmp_path/'fallback.json'
    path.write_text('{"mcp":{"servers":{"active":{"command":"other"}}}}',encoding='utf-8')
    fallback.write_text('{"mcpServers":{"old":{}}}',encoding='utf-8')
    assert configure(path,entry,apply=True,fallback_path=fallback)['applied']

def test_transport_check_uses_actual_subprocess_and_does_not_expose_project_data(tmp_path):
    bridge=tmp_path/'agent_mcp.py'
    bridge.write_text('''import sys,json
for line in sys.stdin:
 m=json.loads(line)
 if 'id' not in m:continue
 result={}
 if m['method']=='tools/list':result={'tools':[{'name':'workbench_status'}]}
 if m['method']=='tools/call':result={'content':[{'type':'text','text':json.dumps({'version':'test','projects':['private-project']})}]}
 print(json.dumps({'jsonrpc':'2.0','id':m['id'],'result':result}),flush=True)
''',encoding='utf-8')
    assert check_bridge(server_config(tmp_path,sys.executable))=={'connected':True,'version':'test','tool_count':1}

def test_error_output_does_not_echo_server_secrets(tmp_path):
    (tmp_path/'agent_mcp.py').write_text('print("private-secret")',encoding='utf-8')
    with pytest.raises(ValueError,match='未通过') as exc:check_bridge(server_config(tmp_path,sys.executable))
    assert 'private-secret' not in str(exc.value)
