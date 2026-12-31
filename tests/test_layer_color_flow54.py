"""Color, history and sample frame invariants on a real 15-frame input."""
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



def test_separate_color_on_shared_media(project):
    pid,*_=project
    ls.change(pid,dict(action='edit',version=1,ops=[dict(op='set',id='b',fields=dict(locked=False))]))
    initial=ls.state(pid)['doc']
    b=dict(action='colorPreview',id='b',version=2,frame=8,cfg={'exposure':.22})
    view=ls.change(pid,b)
    assert view['before']!=view['after'] and view['frame']==8 and ls.state(pid)['doc']==initial
    assert view['before']==ls.change(pid,dict(b,cfg={}))['after']
    pair=[dict(id='a',cfg=dict(temp=20)),dict(id='b',cfg=dict(temp=-20))]
    ls.change(pid,dict(action='rebuild',id='a',version=2,colors=pair))
    state=wait(pid)
    assert state['task']['state']=='done',state['task']
    a,b,label=state['doc']['items']
    assert len({a['source'],b['source'],'plate'})==3
    assert a['crop']==initial['items'][0]['crop'] and b['offset']==8
    assert state['origins'][a['source']]['color']['temp']==20
    assert state['origins'][b['source']]['color']['temp']==-20
    assert label==initial['items'][2]
    assert ls.change(pid,dict(action='undo',version=3))['doc']['items']==initial['items']
    assert ls.change(pid,dict(action='redo',version=4))['doc']['items']==state['doc']['items']


def test_fail_before_start(project):
    pid,*_=project
    a=dict(id='a',cfg=dict(shadows=10))
    for colors in ([a,a],[a,dict(a,id='b')],[a,dict(a,id='b0')],[],[dict(a,cfg={'path':'x'})]):
        with pytest.raises(ValueError):
            ls.change(pid,dict(action='rebuild',id='a',version=1,colors=colors))
    for action in ['colorPreview','colorTrack','colorMatch']:
        with pytest.raises(ValueError):
            ls.change(pid,dict(action=action,version=1,id='a',frame=7))
        with pytest.raises(ValueError):
            ls.change(pid,dict(action=action,version=0,id='a',frame=0))
    assert ls.state(pid)['doc']['version']==1


def test_mask_intensity_keyframe_and_identity(project):
    import numpy as np
    from backend.layer_color import Processor
    cfg=dict(masks=[dict(exposure=.8,opacity=0,keys=[dict(frame=0,opacity=0),dict(frame=6,opacity=100)])])
    proc=Processor(cfg)
    img=np.full((200,320,3),100,dtype=np.uint8)
    assert np.array_equal(proc(img,0),img)
    assert 100<proc(img,3)[100,160,0]<proc(img,6)[100,160,0]
    bad=dict(masks=[dict(keys=[dict(frame=0,opacity=101)])])
    with pytest.raises(ValueError):Processor(bad)
    pid,*_=project
    one=dict(id='a',cfg=cfg)
    ls.change(pid,dict(action='rebuild',id='a',version=1,colors=[one]))
    assert wait(pid)['task']['state']=='done'
    # A second pass starts from the same neutral source, not the graded cache.
    v=ls.change(pid,dict(action='colorPreview',id='a',version=2,frame=5))
    z=ls.change(pid,dict(action='colorPreview',id='a',version=2,frame=5,cfg={}))
    assert v['before']==z['after'] and v['after']!=z['after']
