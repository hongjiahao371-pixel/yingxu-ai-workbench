import copy,json,threading
from pathlib import Path
import pytest
from PIL import Image
from backend import core,agent_api,agent_runner as ar,storyboard as sb,frame_comparison as fc
from backend.server import start_job
from test_storyboard import project
from agent_mcp import Bridge

def args(p):return {'project_id':p['id'],'asset_id':'a','seconds':0,'comparison_frames':[{'asset_id':'b','seconds':0}], 'question':'比较形状，无法确认就写未确认'}

def test_real_frames_and_text_context_keep_identity_uncertainty(project):
    before=core.get_project(project['id']);value=agent_api.execute('inspect_frame',args(project),None)
    assert value['frame']['type']=='image' and len(value['frame']['data'])>100
    ref=value['comparison_frames'][0]
    assert ref['asset_id']=='b' and ref['name']==project['assets'][1]['name']
    messages=ar.frame_messages(project,args(project),value,value['frame'])
    assert len([x for x in messages[1]['content'] if x['type']=='image_url'])==2
    assert '不能仅按颜色' in messages[0]['content'] and '观察焦点' in messages[1]['content'][-1]['text']
    assert 'frame' not in fc.public_value(value)['comparison_frames'][0]
    assert core.get_project(project['id'])==before


@pytest.mark.parametrize('change',[{'comparison_frames':[{'asset_id':'other','seconds':0}]},
    {'comparison_frames':[{'asset_id':'a','seconds':0}]},{'comparison_frames':[{'asset_id':'b','seconds':0}]*5},
    {'export_id':'bad'},{'reference':True},{'question':'x'*301}])
def test_invalid_or_cross_project_frame_is_rejected(project,change):
    with pytest.raises(ValueError):agent_api.execute('inspect_frame',{**args(project),**change},None)


def test_comparison_source_changed_during_extract_is_rejected(project):
    count=0
    def extract(a):
        nonlocal count
        count+=1
        if count==2:Image.new('RGB',(701,400),'red').save(project['assets'][1]['path'])
        return {'frame':{'type':'image','data':'test'},'seconds':0}
    with pytest.raises(ValueError,match='变化'):fc.extract(args(project),extract)


def test_derived_observation_invalidates_when_anchor_changed_or_renamed(project):
    a=project['assets'][1];related=[{'asset_id':'b','name':a['name'],'fingerprint':core.fingerprint(a['path'])}]
    sb.record_observation(project['id'],'a',0,'结构相似候选，不是认证','test','run',related_sources=related)
    assert len(sb.observations(project))==1
    project['assets'][1]['name']='new-label';core.save_project(project)
    assert not sb.observations(project)
    project['assets'][1]['name']=related[0]['name'];core.save_project(project)
    Image.new('RGB',(702,400),'red').save(a['path'])
    assert not sb.observations(project)
    assert len(json.loads(sb.observation_path(project['id']).read_text('utf8')))==1
    sb.record_observation(project['id'],'a',0,'stale','test','run',related_sources=related)
    assert len(json.loads(sb.observation_path(project['id']).read_text('utf8')))==1


@pytest.mark.parametrize('vision,limit,requests',[(True,None,1),(False,None,0),(True,0,0)])
def test_runner_one_vision_call_for_actual_pair_no_inline_image_leak(project,monkeypatch,vision,limit,requests):
    monkeypatch.setattr(core,'api_key',lambda:'')
    monkeypatch.setattr(core,'provider_config',lambda:{'base_url':'https://example.invalid/v1','model':'test','vision_model':'test'})
    seen=[]
    def model(c,m,tools=None,vision=False):
        seen.append(m);return {'content':'两张图结构尚不足以确认型号。'},{}
    monkeypatch.setattr(ar,'request_model',model)
    r={'id':core.uid(),'project_id':project['id'],'scope':'inspect','status':'running','created':core.now(),
       'observed_revision':project['revision'],'allow_vision':vision,'requests':0,'request_limit':limit,'events':[],'usage':[],
       'provider_signature':ar.signature(core.provider_config())}
    call={'function':{'name':'inspect_frame','arguments':core.dump(args(project))}}
    v=ar.execute_step(r,call,start_job,threading.Event())
    assert r['requests']==requests and len(seen)==requests
    assert not any('frame' in x for x in v['comparison_frames'])
    assert len(core.dump(v))<4000
    assert len(sb.observations(project))==requests
    if seen:assert len([x for x in seen[0][1]['content'] if x['type']=='image_url'])==2


def test_external_mcp_returns_typed_images_not_base64_in_metadata(project,monkeypatch):
    value=agent_api.execute('inspect_frame',args(project),None)
    bridge=Bridge(auto_start=False);bridge.initialized=bridge.ready=True
    monkeypatch.setattr(bridge,'connect',lambda:None)
    monkeypatch.setattr(bridge,'request',lambda *a,**k:copy.deepcopy(value))
    out=bridge.handle({'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'inspect_frame','arguments':args(project)}})['result']
    assert not out['isError'] and len([x for x in out['content'] if x['type']=='image'])==2
    meta=json.loads(out['content'][-1]['text'])
    assert 'frame' not in meta and 'frame' not in meta['comparison_frames'][0]


def test_still_reference_defaults_to_zero_but_video_requires_explicit_time(project):
    a=args(project);del a['comparison_frames'][0]['seconds']
    value=agent_api.execute('inspect_frame',a,None)
    assert value['comparison_frames'][0]['seconds']==0
    project['assets'][1]['kind']='video';core.save_project(project)
    with pytest.raises(ValueError,match='seconds'):agent_api.execute('inspect_frame',a,None)


def test_same_view_reuses_observation_but_changes_and_explicit_refresh_do_not(project,monkeypatch):
    monkeypatch.setattr(core,'api_key',lambda:'')
    monkeypatch.setattr(core,'provider_config',lambda:{'base_url':'https://example.invalid/v1','model':'test','vision_model':'test'})
    seen=[]
    def model(c,m,tools=None,vision=False):
        seen.append(m);return {'content':'仅观察结构，型号未确认'},{}
    monkeypatch.setattr(ar,'request_model',model)
    r={'id':core.uid(),'project_id':project['id'],'scope':'inspect','status':'running','created':core.now(),
       'observed_revision':project['revision'],'allow_vision':True,'requests':0,'request_limit':None,'events':[],'usage':[],
       'provider_signature':ar.signature(core.provider_config())}
    def execute(a):return ar.execute_step(r,{'function':{'name':'inspect_frame','arguments':core.dump(a)}},start_job,threading.Event())
    a=args(project);execute(a)
    reused=execute({**a,'question':'换个说法再次问'})
    assert reused['observation_reused'] and len(seen)==1 and r['requests']==1
    assert reused['original_question']==a['question'] and '没有再次' in reused['reuse_scope']
    execute({**a,'refresh_observation':True});assert len(seen)==2
    Image.new('RGB',(701,401),'green').save(project['assets'][1]['path'])
    assert not execute(a).get('observation_reused') and len(seen)==3
    project['assets'][1]['name']='new';core.save_project(project)
    assert not execute(a).get('observation_reused') and len(seen)==4
    assert 'frame_observations' not in ar.public(r)
    r['allow_vision']=False
    disabled=execute(a)
    assert not disabled.get('observation_reused') and '未发送' in disabled['visual_review'] and len(seen)==4
