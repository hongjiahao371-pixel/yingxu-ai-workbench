import hashlib,json
from pathlib import Path
import pytest
from backend import core,recipes
from backend.server import app
from fastapi.testclient import TestClient

@pytest.fixture
def recipe(tmp_path):
    root=core.DATA/'recipes'/'test_recipe';root.mkdir(parents=True,exist_ok=True)
    source=root/'render.py';source.write_text('line one\nline two\nline three',encoding='utf8')
    dependency=tmp_path/'audio.wav';dependency.write_bytes(b'original samples')
    manifest={'id':'test_recipe','name':'test','scenes':[{'index':0},{'index':1}],'audio':[],
        'files':[{'id':'f1','relative_path':'render.py','bytes':source.stat().st_size,'sha256':hashlib.sha256(source.read_bytes()).hexdigest()}],
        'dependencies':[{'id':'audio','path':str(dependency),'bytes':dependency.stat().st_size,'sha256':hashlib.sha256(dependency.read_bytes()).hexdigest()}]}
    (root/'recipe.json').write_text(json.dumps(manifest),encoding='utf8')
    return root,source,dependency

def test_recipe_paging_and_actual_source(recipe):
    result=recipes.read({'recipe_id':'test_recipe','section':'scenes','limit':1})
    assert result['next_offset']==1 and result['items']==[{'index':0}]
    result=recipes.read({'recipe_id':'test_recipe','section':'source','file_id':'f1','offset':1,'limit':1})
    assert result['text']=='line two' and result['next_offset']==2

def test_recipe_missing_and_changed_dependencies(recipe):
    args={'recipe_id':'test_recipe','section':'dependencies','hashes':True}
    assert recipes.verify(args)['items'][0]['hash_matches']
    recipe[2].write_bytes(b'changed samples!')
    assert not recipes.verify(args)['items'][0]['hash_matches']
    recipe[2].unlink()
    assert not recipes.verify(args)['items'][0]['exists']
    recipe[1].unlink()
    assert not recipes.verify({'recipe_id':'test_recipe','section':'files'})['items'][0]['exists']

def test_recipe_path_escape_rejected(recipe):
    with pytest.raises(ValueError):recipes.folder('../other')
    path=recipe[0]/'recipe.json';m=json.loads(path.read_text());m['files'][0]['relative_path']='../outside.py';path.write_text(json.dumps(m))
    with pytest.raises(ValueError):recipes.resource('test_recipe','f1')
    with pytest.raises(ValueError):recipes.verify({'recipe_id':'test_recipe','section':'files'})

def test_recipe_agent_api_and_download(recipe):
    c=TestClient(app,headers={'X-Workbench':'1'})
    r=c.post('/api/agent/call',json={'name':'production_recipe_read','arguments':{'recipe_id':'test_recipe','section':'source','file_id':'f1'}})
    assert r.status_code==200 and 'line one' in r.json()['text']
    assert c.get('/api/production-recipes/test_recipe/files/f1').content==recipe[1].read_bytes()
    assert c.post('/api/agent/call',json={'name':'production_recipe_verify','arguments':{'recipe_id':'test_recipe','limit':26}}).status_code==400
