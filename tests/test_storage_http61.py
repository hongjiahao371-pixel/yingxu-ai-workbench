"""Exercise disk management via the real same-origin editor endpoints."""
from pathlib import Path
import time
from fastapi.testclient import TestClient
import pytest
from backend import core, server, scratch61, storage61, layer_store


@pytest.fixture
def project(tmp_path,monkeypatch):
    data=tmp_path/'isolated'
    data.mkdir()
    monkeypatch.setattr(core,'DATA',data)
    monkeypatch.setattr(scratch61,'test_root',lambda:tmp_path/'qa')
    core.init()
    p=core.create_project('示例')
    return TestClient(server.app,headers={'x-workbench':'1'}),p['id']


def run(c,url,action,**kw):
    r=c.post(url,json={'action':action,**kw})
    assert r.status_code==200,r.text
    for _ in range(300):
        res=c.get(url).json()
        if res['task']['state']!='running':
            assert res['task']['state']=='done',res['task']
            return res
        time.sleep(.01)
    pytest.fail('Storage job timed out')


def test_http_backup_restoration_is_isolated(project,tmp_path):
    c,pid=project
    path=tmp_path/'voice.wav'
    path.write_bytes(b'content')
    p=core.get_project(pid)
    p.update(music=str(path))
    core.save_project(p)
    url=f'/api/projects/{pid}/storage'
    assert c.get(url).json()['project']['referenced_files']==1
    b=run(c,url,'backup')
    uid=b['backup']['entries'][0]['id']
    assert b['task']['written']==7
    assert run(c,url,'backup')['task']['written']==0
    path.unlink()
    assert run(c,url,'verify',id=uid)['backup']['entries'][0]['verified']
    data=run(c,url,'restore',id=uid)
    new=data['task']['project_id']
    assert pid!=new
    assert core.get_project(pid)['music']==str(path) and not path.exists()
    assert Path(core.get_project(new)['music']).read_bytes()==b'content'
    assert data['scratch']['bytes']==0


def test_upload_reuse_and_cleaner_never_remove_active_sessions(project):
    c,pid=project
    for name in ('one.txt','two.txt'):
        r=c.post(f'/api/projects/{pid}/upload?kind=script',files={'file':(name,b'hello','text/plain')})
        assert r.status_code==200,r.text
    assert len(list((core.project_dir(pid)/'uploads').iterdir()))==1
    url=f'/api/projects/{pid}/storage'
    with scratch61.temporary(core.DATA/'scratch61','active') as inside:
        (inside/'demo').write_bytes(b'abc')
        res=run(c,url,'cleanup')
        assert res['scratch']['active']==1 and res['scratch']['bytes']==3
        assert (inside/'demo').exists()
    assert c.get(url).json()['scratch']['count']==0


def test_reject_unowned_request_or_unknown_action(project):
    c,pid=project
    url=f'/api/projects/{pid}/storage'
    assert c.post(url,json={'action':'cleanup'},headers={'Origin':'https://invalid.example'}).status_code==403
    for body in ({'action':'delete'}, {'action':'backup','path':'outside'}, {'action':'restore','id':'../wrong'}):
        assert c.post(url,json=body).status_code==400


def test_active_render_does_not_rotate(project,monkeypatch):
    c,pid=project
    monkeypatch.setitem(layer_store._jobs,pid,dict(state='running'))
    with pytest.raises(ValueError,match='多轨'):
        storage61.vault.backup(pid)
