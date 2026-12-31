"""Full-resolution seeking and 60-to-30 direct camera regrade round trip."""
import subprocess
import time
import av
import pytest
from backend import core,layer_native,layer_store,layer_seek

def generate(path,width=320,height=180):
    subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i',
       f'testsrc2=size={width}x{height}:rate=60:duration=0.5','-an','-threads','2',
       '-c:v','libx264','-g','30','-pix_fmt','yuv420p',path],check=True)

def test_seek_guard_and_cadence(tmp_path):
    src=tmp_path/'input.mp4';dst=tmp_path/'watch.mp4'
    generate(src)
    layer_seek.build(src,dst,30,15,320,180)
    with av.open(str(dst))as f:
        s=f.streams.video[0]
        assert s.frames==15 and not s.has_b_frames and not f.streams.audio
        ks=[n for n,x in enumerate(f.decode(s)) if x.key_frame]
        assert max(j-i for i,j in zip(ks,ks[1:]))<=6
    with pytest.raises(ValueError):layer_seek.build(src,dst,30,15,320,180)
    with pytest.raises(ValueError):layer_seek.build(src,tmp_path/'a.mp4',30,16,320,180)

def test_direct_camera_grade_twice(tmp_path,monkeypatch):
    monkeypatch.setattr(core,'DATA',tmp_path)
    core.init()
    project=core.create_project('原生',width=320,height=180,fps=30)
    pid=project['id']
    root=core.project_dir(pid)/'layers'/'ctl';root.mkdir(parents=True)
    path=tmp_path/'camera.mp4';generate(path)
    info,ref=layer_native.register(pid,root,'c',path,30)
    plate=dict(id='one',kind='video',start=0,end=12,source='c',offset=2)
    timeline=dict(width=320,height=180,fps=30,frames=12,media={'c':info},items=[plate],direct=True)
    layer_store.install(project,'ctl',timeline,{'c':ref},origins={'c':dict(mode='direct',source=path.name,master=ref,fps=60,in_frame=0,notes='测试')})
    for v in (1,2):
        layer_store.change(pid,dict(action='rebuild',id='one',version=v,colors=[dict(id='one',cfg=dict(exposure=.2*v))]))
        for _ in range(600):
            state=layer_store.state(pid)
            if state['task']['state']!='running':break
            time.sleep(.05)
        assert state['task']['state']=='done',state['task']
        item=state['doc']['items'][0]
        key=item['source']
        assert item['offset']==2 and item['end']==12
        assert state['origins'][key]['depth']==10
        assert state['doc']['media'][key]['frames']==15
        with core.connect() as db:
            row=layer_store._read(db,pid)
        with av.open(str(root/row['files'][key]['ten']))as h:
            s=h.streams.video[0]
            assert s.frames==15 and s.format.name=='yuv420p10le'
        assert layer_store.change(pid,dict(action='originFrame',version=v+1,id='one',frame=3))['index']==10
    assert layer_store.change(pid,dict(action='audit',version=3))['issues']==[]
