import base64,io,threading
from pathlib import Path
import numpy as np
import pytest
from PIL import Image
from backend import core,media,agent_api,agent_runner as ar,reference_tools as rt
from backend.server import start_job

class Task:
    process=None
    def check(self):pass
    def update(self,*args):pass

@pytest.fixture
def project(tmp_path,monkeypatch):
    monkeypatch.setattr(core,'api_key',lambda:'')
    monkeypatch.setattr(core,'provider_config',lambda:{'base_url':'https://example.invalid','model':'test','vision_model':'vision'})
    path=tmp_path/'reference.mp4'
    media.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=red:s=320x180:r=30:d=1','-f','lavfi','-i','color=c=blue:s=320x180:r=30:d=1','-filter_complex','[0:v][1:v]concat=n=2:v=1:a=0[v]','-map','[v]','-c:v','libx264','-pix_fmt','yuv420p',str(path)])
    p=core.create_project('Reference evidence',reference=str(path));return p

def test_local_scan_pagination_and_actual_frame(project):
    p=project;pid=p['id'];assert rt.read({'project_id':pid})['candidate_shots']==0
    result=rt.scan(pid,Task());assert result['decoded_frames']==60 and result['model_requests']==0
    assert core.get_project(pid)['revision']==p['revision']
    page=agent_api.execute('reference_read',{'project_id':pid,'section':'shots','limit':1},start_job)
    assert page['total']>=2 and len(page['items'])==1 and page['next_offset']==1
    result=agent_api.execute('inspect_frame',{'project_id':pid,'reference':True,'seconds':1.5},start_job)
    rgb=np.array(Image.open(io.BytesIO(base64.b64decode(result['frame']['data'])))).mean(axis=(0,1))
    assert rgb[2]>220 and rgb[0]<20 and result['reference_fingerprint']==core.fingerprint(p['reference'])
    assert result['evidence_id'] is None
    with pytest.raises(ValueError):agent_api.frame({'project_id':pid,'reference':True,'asset_id':'bad','seconds':0})
    with pytest.raises(ValueError):agent_api.frame({'project_id':pid,'reference':True,'seconds':3})

def test_observations_are_source_bound(project):
    p=project;pid=p['id'];fp=core.fingerprint(p['reference']);rt.scan(pid,Task())
    rt.record_observation(pid,1.5,'蓝色画面','test',core.uid(),fp)
    assert rt.read({'project_id':pid})['single_frame_observations']==1
    Path(p['reference']).touch()
    assert rt.read({'project_id':pid})['candidate_shots']==0 and rt.read({'project_id':pid,'section':'observations'})['total']==0
    with pytest.raises(ValueError,match='变化'):rt.record_observation(pid,1.5,'旧画面','test','r',fp)

def test_reference_vision_uses_shared_budget_and_records_only_real_observation(project,monkeypatch):
    pid=project['id'];r={'id':core.uid(),'project_id':pid,'status':'budget','created':core.now(),'scope':'inspect','instruction':'核对参考片颜色','observed_revision':0,'allow_vision':False,'requests':0,'request_limit':1,'events':[],'usage':[],'provider_signature':ar.signature(core.provider_config())}
    call={'function':{'name':'inspect_frame','arguments':core.dump({'project_id':pid,'reference':True,'seconds':1.5})}}
    v=ar.execute_step(r,call,start_job,threading.Event());assert '未发送' in v['visual_review'] and rt.read({'project_id':pid})['single_frame_observations']==0
    monkeypatch.setattr(ar,'request_model',lambda *args:({'content':'蓝色画面，无产品和文字。'},{'total_tokens':1}))
    r['allow_vision']=True;v=ar.execute_step(r,call,start_job,threading.Event())
    assert r['requests']==1 and rt.read({'project_id':pid})['single_frame_observations']==1
    ar.execute_step(r,call,start_job,threading.Event());assert r['requests']==1 and rt.read({'project_id':pid})['single_frame_observations']==1

def test_image_payload_is_not_counted_as_text_history(project,monkeypatch):
    r={'id':core.uid(),'project_id':project['id'],'status':'budget','created':core.now(),'requests':0,'request_limit':1,'events':[],'usage':[],'provider_signature':ar.signature(core.provider_config())}
    payload='data:image/jpeg;base64,'+'a'*240000
    def model(config,messages,tools,vision):
        assert messages[0]['content'][0]['image_url']['url']==payload and vision
        return {'content':'模型观察'},{}
    monkeypatch.setattr(ar,'request_model',model)
    ar.model_step(r,[{'role':'user','content':[{'type':'image_url','image_url':{'url':payload}}]}],vision=True)
    assert r['requests']==1
