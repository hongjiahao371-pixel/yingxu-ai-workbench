"""Local layers share a revision contract across Agent, HTTP and SQLite."""
import json
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from backend import agent_v2, core, layer_store
from backend.server import app


@pytest.fixture
def project(tmp_path,monkeypatch):
    monkeypatch.setattr(core,'DATA',tmp_path)
    core.init()
    p=core.create_project('分层事务',cut_locks={'captions':True})
    path=core.project_dir(p['id'])/'layers'/'case'
    path.mkdir(parents=True)
    (path/'clean.mp4').write_bytes(b'local')
    info=dict(width=1920,height=1080,fps=30,frames=96,
              media={'plate':dict(kind='video',name='底片',frames=96,url='/api/p/clean')},
              items=[dict(id='m',kind='video',start=0,end=96,source='plate',offset=0),
                     dict(id='c',kind='caption',text='人工精修',start=1,end=36,y=880)])
    layer_store.install(p,'case',info,{'plate':'clean.mp4'})
    return p['id']


def tool(pid,name,**args):
    return agent_v2.execute('tool_pack',dict(action='call',tool_name='layer_'+name,
        arguments=dict(project_id=pid,**args)),None)


def ops(y):
    return [dict(op='set',id='c',fields=dict(y=y))]


def test_preview_is_read_only_and_uses_accept_validation(project):
    pid=project
    client=TestClient(app,headers={'X-Workbench':'1'})
    url=f'/api/projects/{pid}/layers'
    src=core.get_project(pid)
    snap=tool(pid,'inspect',kind='caption')
    assert snap['version']==1 and 'text' in snap['items'][0]['protected']
    new=tool(pid,'propose',version=1,ops=ops(820),reason='调整位置')
    payload=dict(version=2,id=new['proposal']['id'])
    before=client.get(url).json()
    trial=client.post(url,json=dict(payload,action='preview')).json()
    assert client.get(url).json()==before
    assert client.post(url,json=dict(payload,action='accept')).json()['doc']['items']==trial['items']
    assert client.post(url,json=dict(payload,action='accept')).status_code==400
    undo=client.post(url,json=dict(action='undo',version=3)).json()
    assert undo['doc']['items']==before['doc']['items']
    assert core.get_project(pid)==src
    assert client.get(url+'/files/case/plate').content==b'local'
    assert client.get(url+'/files/case/unknown').status_code>=400


def test_concurrent_conflict_guard(project):
    def attempt(y):
        try:
            return layer_store.change(project,dict(action='edit',version=1,ops=ops(y)))
        except ValueError:
            return None
    with ThreadPoolExecutor(2) as pool:
        assert sum(bool(v) for v in pool.map(attempt,[829,852]))==1
    out=tool(project,'propose',version=2,ops=ops(771),reason='改动人工调整的字段')
    assert out['proposal']['conflicts']
    for mode in ('preview','accept'):
        with pytest.raises(ValueError,match='保护'):
            layer_store.change(project,dict(action=mode,version=3,id=out['proposal']['id']))
    assert layer_store.state(project)['doc']['version']==3


def test_base_change_does_not_overwrite_refinement(project):
    before=layer_store.state(project)
    p=core.get_project(project)
    p['revision']+=1
    core.save_project(p)
    after=layer_store.state(project)
    assert not before['stale'] and after['stale'] and after['doc']==before['doc']
    with pytest.raises(ValueError):
        layer_store.change(project,dict(action='prepare',version=0))
