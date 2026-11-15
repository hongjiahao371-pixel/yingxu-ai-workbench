import copy,json,subprocess
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from backend import core,media,render,render_engine as engine,production_build as build,production_render as native,render_resume,agent_api,agent_runner
from backend.intelligence import make_scene
from backend.server import app


class Task:
    process=None
    def check(self):pass
    def update(self,*args):pass


@pytest.fixture(autouse=True)
def isolated_detection(monkeypatch):
    monkeypatch.setenv('AICUT_VIDEO_ENCODER','auto')
    monkeypatch.setattr(engine,'_CACHE',{})


def fake_detection(monkeypatch,available):
    calls=[]
    def probe(path,codec):
        calls.append(codec)
        return {'codec':codec,'ok':codec in available,'detail':'test'}
    monkeypatch.setattr(engine,'probe_encoder',probe)
    return calls


@pytest.mark.parametrize('mode,available,expected,calls',[
    ('auto',{'h264_nvenc','libx264'},'h264_nvenc',['h264_nvenc']),
    ('auto',{'libx264'},'libx264',['h264_nvenc','libx264']),
    ('cpu',{'h264_nvenc','libx264'},'libx264',['libx264']),
    ('nvenc',{'libx264'},None,['h264_nvenc']),
    ('auto',set(),None,['h264_nvenc','libx264'])])
def test_actual_availability_selection_and_explicit_mode(monkeypatch,mode,available,expected,calls):
    monkeypatch.setenv('AICUT_VIDEO_ENCODER',mode)
    seen=fake_detection(monkeypatch,available)
    report=engine.status()
    assert report['codec']==expected and seen==calls
    assert report['ready']==bool(expected)
    engine.status();assert seen==calls  # No recurring encodes on every scene.
    if not expected:
        with pytest.raises(ValueError,match='编码器'):engine.selected()


def test_missing_binary_and_invalid_mode_are_explicit(monkeypatch):
    monkeypatch.setattr(engine,'binary',lambda name:None)
    report=engine.status()
    assert not report['ready'] and not report['attempts'] and not any(report['features'].values())
    monkeypatch.setenv('AICUT_VIDEO_ENCODER','arbitrary-command')
    with pytest.raises(ValueError,match='只能是'):engine.status()


def test_probe_timeout_is_failure_not_hardware_ready(monkeypatch):
    def timeout(args,**kwargs):raise subprocess.TimeoutExpired(args,kwargs['timeout'])
    monkeypatch.setattr(engine.subprocess,'run',timeout)
    report=engine.status()
    assert not report['ready'] and len(report['attempts'])==2
    assert all(not row['ok'] and '超时' in row['detail'] for row in report['attempts'])


def test_refresh_cannot_switch_running_render_and_cache_identity(monkeypatch):
    available={'h264_nvenc','libx264'};fake_detection(monkeypatch,available)
    plan={'scenes':[{}],'captions':[],'dependencies':[]}
    first=render_resume.key(plan,{},0,30,'base')
    @engine.render_session
    def job():
        assert engine.selected()['codec']=='h264_nvenc'
        available.remove('h264_nvenc')
        assert engine.status({'refresh':True})['codec']=='libx264'
        assert engine.selected()['codec']=='h264_nvenc'
        assert render_resume.key(plan,{},0,30,'base')==first
    job()
    assert engine.selected()['codec']=='libx264'
    assert render_resume.key(plan,{},0,30,'base')!=first


@pytest.mark.parametrize('stabilization',['none','vidstab','subpixel'])
def test_real_cpu_finishing_fallback_lut_stabilization_audio_and_cache(tmp_path,monkeypatch,stabilization):
    # Reject only the GPU probe; CPU probing, all filters, encodes and checks are real.
    original=engine.probe_encoder
    def probe(path,codec):
        if codec=='h264_nvenc':return {'codec':codec,'ok':False,'detail':'test: unavailable GPU'}
        return original(path,codec)
    monkeypatch.setattr(engine,'probe_encoder',probe)
    source=tmp_path/'source.mp4';audio=tmp_path/'mix.m4a';lut=tmp_path/'identity.cube'
    media.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=size=640x360:rate=30:duration=2','-an','-c:v','libx264','-preset','ultrafast',source])
    media.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=sample_rate=48000:duration=1','-c:a','aac',audio])
    lut.write_text('LUT_3D_SIZE 2\n0 0 0\n1 0 0\n0 1 0\n1 1 0\n0 0 1\n1 0 1\n0 1 1\n1 1 1\n')
    p=core.create_project('CPU actual export',audio_mode='mixed',mix_path=str(audio),voice_duration=1,auto_sfx=False,editing_profile='tech-review-v1')
    p['assets']=[dict(id='source',kind='video',path=str(source),name='Synthetic',duration=2,width=640,height=360,tags=[],lut=str(lut))]
    p['scenes']=[make_scene(dict(frames=30,text='实拍字幕'),'source',.25)]
    p['scenes'][0].update(stabilize=stabilization!='none',labels=[dict(primary='产品',secondary='CPU',x=.5,y=.1)])
    p['scenes'][0]['finishing_grade']=dict(profile='neutral',rgb_gains=[1,1,1],midtone_delta=.025,saturation=.98,brightness=.01,stabilization=stabilization,denoise=False)
    p['captions']=[dict(start=0,end=1,text='实际画面与声音')]
    core.save_project(p);build.prepare(p['id'],Task(),0)
    prepared=core.get_project(p['id']);before=copy.deepcopy(prepared['production']['plan'])
    result=render.render_project(p['id'],Task())
    report=json.loads(Path(result['quality']).read_text('utf8'))
    assert report['encoding']['codec']=='libx264' and report['encoding']['decoder']=='software'
    assert report['full_decode'] and report['frames']==30 and report['audio_bitstream_identical']
    stream=json.loads(media.run(['ffprobe','-v','error','-select_streams','v:0','-show_streams','-of','json',result['path']]))['streams'][0]
    assert stream['codec_name']=='h264' and stream['pix_fmt']=='yuv420p' and stream['color_space']=='bt709'
    assert core.get_project(p['id'])['production']['plan']==before
    second=render.render_project(p['id'],Task())
    assert second['checks']['composition_reused']==1 and second['checks']['video_encoder']=='libx264'
    scene=native.sources(before)[0]
    cpu_key=native.base_key(before,scene)
    monkeypatch.setattr(engine,'probe_encoder',lambda path,codec:{'codec':codec,'ok':True,'detail':'test'})
    engine.status({'refresh':True})
    assert native.base_key(before,scene)!=cpu_key


def test_cpu_cancel_does_not_register_incomplete_export(tmp_path,monkeypatch):
    monkeypatch.setenv('AICUT_VIDEO_ENCODER','cpu')
    out=tmp_path/'pending.mp4'
    import numpy as np
    task=Task();count=0
    def frames():
        nonlocal count
        while count<10:
            if count==2:raise core.Cancelled('stop actual CPU encode')
            count+=1;yield np.zeros((1080,1920,3),dtype=np.uint8)
    with pytest.raises(core.Cancelled):
        render_resume.chunk(tmp_path,'cpu',10,lambda dest:native.pipe_frames(dest,frames(),10,task),native.verify_clip,task)
    assert task.process is None and not (tmp_path/'cpu/verified.json').exists() and not (tmp_path/'cpu/clip.mp4').exists()


def test_status_available_to_web_and_all_agent_scopes_without_project_changes(monkeypatch):
    fake_detection(monkeypatch,{'libx264'})
    p=core.create_project('Read-only diagnostics');before=core.get_project(p['id'])
    client=TestClient(app,headers={'X-Workbench':'1'})
    response=client.get('/api/render-engine?refresh=true')
    assert response.status_code==200 and response.json()['codec']=='libx264'
    result=client.post('/api/agent/call',json={'name':'render_engine_status','arguments':{}})
    assert result.status_code==200 and result.json()['encoding_ready']
    for scope in ('inspect','labels','color','audio','full'):
        agent_runner.policy(dict(id='test',project_id=p['id'],scope=scope),'render_engine_status',{})
    assert core.get_project(p['id'])==before
    with pytest.raises(ValueError):agent_api.validate_arguments('render_engine_status',{'codec':'cpu'})
