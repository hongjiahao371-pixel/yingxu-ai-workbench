"""Non-destructive rebuild on actual local media, including races and missing inputs."""
import time
from pathlib import Path
import subprocess
import pytest
from backend import core,layer_native,layer_rebuild as rb,layer_store as ls,layer_origin


@pytest.fixture
def project(tmp_path,monkeypatch):
    monkeypatch.setattr(core,'DATA',tmp_path)
    core.init()
    p=core.create_project('回套',width=320,height=180,fps=30)
    pid=p['id']
    folder=core.project_dir(pid)/'layers'/'entry'
    folder.mkdir(parents=True)
    f=tmp_path/'origin.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=320x180:r=30:duration=0.5',
                    '-an','-threads','2','-c:v','libx264','-pix_fmt','yuv420p',f],check=True)
    decoded=folder/'plate.mp4'
    decoded.write_bytes(f.read_bytes())
    meta,ref=layer_native.register(pid,folder,'plate',decoded,30)
    items=[dict(id='a',kind='video',start=0,end=7,source='plate',offset=0,crop=[8,6,240,136]),
           dict(id='b',kind='video',start=7,end=14,source='plate',offset=8,locked=True),
           dict(id='b0',kind='label',start=2,end=13,text='标题')]
    info=dict(width=320,height=180,fps=30,frames=14,media={'plate':meta},items=items,direct=True)
    recipe=dict(version=1,width=320,height=180,fps=[30,1],source_fps=30,ids=list(range(15)),
        matrices=[[1,0,0,0,1,0]]*15,curves=[list(range(256))]*3)
    ls.install(p,'entry',info,{'plate':ref},origins={'plate':dict(mode='recipe',source=f.name,
                    path=str(f),recipe=recipe,in_frame=0,fps=30,notes='原片')})
    return pid,f,decoded


def wait(pid):
    for _ in range(300):
        result=ls.state(pid)
        if result['task']['state']!='running':return result
        time.sleep(.05)
    raise AssertionError('timed out')


def test_atomic_batch_safe_and_reversible(project):
    pid,f,decoded=project
    start=ls.state(pid)
    assert str(f.parent) not in str(start) and 'curves' not in str(start)
    assert ls.change(pid,dict(action='audit',version=1))==dict(checked=1,issues=[])
    peek=ls.change(pid,dict(action='originFrame',id='a',frame=4,version=1))
    assert peek['index']==4 and peek['image'].startswith('data:image/jpeg;base64,')
    with pytest.raises(ValueError):ls.change(pid,dict(action='originFrame',id='a',frame=7,version=1))
    with pytest.raises(ValueError):ls.change(pid,dict(action='rebuild',version=1,id='b'))
    ls.change(pid,dict(action='rebuild',version=1,id='*'))
    r=wait(pid)
    assert r['task']['state']=='done',r['task']
    a,b,text=r['doc']['items']
    assert a['source']!='plate' and b['source']=='plate' and text['text']=='标题'
    assert a['crop']==[8,6,240,136] and a['start']==0 and a['end']==7
    assert ls.media_file(pid,'entry',a['source']).is_file()
    assert decoded.read_bytes()==f.read_bytes()
    assert ls.change(pid,dict(action='undo',version=2))['doc']['items']==start['doc']['items']


def test_modified_master_blocks_rebuild(project):
    pid,f,decoded=project
    f.write_bytes(b'changed')
    assert ls.change(pid,dict(action='audit',version=1))['issues'][0]['role']=='master'
    ls.change(pid,dict(action='rebuild',version=1,id='*'))
    r=wait(pid)
    assert r['task']['state']=='error' and r['doc']['version']==1
    assert ls.media_file(pid,'entry','plate')==decoded


def test_intervening_edit_survives(project,monkeypatch):
    pid,f,decoded=project
    def concurrent(path,recipe,out,progress=None):
        ls.change(pid,dict(version=1,action='edit',ops=[dict(op='set',id='b0',fields={'text':'新标题'})]))
        out.write_bytes(f.read_bytes())
    monkeypatch.setattr(layer_origin,'rebuild',concurrent)
    ls.change(pid,dict(action='rebuild',version=1,id='a'))
    result=wait(pid)
    assert result['task']['state']=='error'
    assert result['doc']['items'][2]['text']=='新标题'
    assert result['doc']['items'][0]['source']=='plate'
    assert not list(decoded.parent.glob('hq-*.mp4'))


def test_compact_manifest():
    recipe=dict(ids=[1,3,5],curves=[list(range(256))]*3)
    assert rb.unpack(rb.pack(recipe))==recipe
    assert rb.unpack(recipe)==recipe
    with pytest.raises(ValueError):rb.unpack(rb.pack(recipe)[:-4])
