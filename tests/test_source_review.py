import base64, copy, io, json, threading
from pathlib import Path
import pytest
from PIL import Image
from backend import source_review as sr, core, agent_api, agent_runner, agent_toolbox


@pytest.fixture
def project(tmp_path, monkeypatch):
    src=tmp_path/'source.mp4';src.write_bytes(b'source')
    p={'id':'source-test','revision':1,'assets':[{'id':'a','kind':'video','duration':20,'path':str(src),'name':'Unverified EQ footage'}]}
    monkeypatch.setattr(core,'get_project',lambda pid:p)
    monkeypatch.setattr(core,'project_dir',lambda pid:tmp_path)
    img=Image.new('RGB',(64,36),'blue');bio=io.BytesIO();img.save(bio,format='JPEG')
    monkeypatch.setattr(agent_api,'frame',lambda args:{'frame':{'type':'image','mimeType':'image/jpeg','data':base64.b64encode(bio.getvalue()).decode()}})
    return p


def packet(p, **kw): return sr.inspect({'project_id':p['id'],'asset_id':'a','target':'可调整频段的自定义EQ页面','question':'查找自定义EQ调节页面','start':0,'end':20,**kw})


def decisions(pac):
    return [{'frame_index':f['index'],'status':'absent','observed':'实际看到蓝色产品设备首页','visible_text':''} for f in pac['frames']]


def record(p,pac,items=None):
    return sr.record({'project_id':p['id'],'packet_id':pac['packet_id'],'items':items if items is not None else decisions(pac)})


def test_real_samples_crop_native_images_and_no_claim_before_reading(project, monkeypatch):
    args=[];original=agent_api.frame
    monkeypatch.setattr(agent_api,'frame',lambda a:(args.append(a),original(a))[1])
    pac=packet(project,crop=[.1,.2,.5,.6])
    assert len(args)==8 and all(a['crop']==[.1,.2,.5,.6] for a in args)
    assert pac['frames'][0]['seconds']==.06 and pac['frames'][-1]['seconds']==pytest.approx(19.94)
    assert pac['max_sample_gap']==pytest.approx(19.88/7)
    assert len(pac['source_frames'])==2
    read=sr.read({'project_id':project['id']})
    assert read['total']==0 and read['inspected_windows'][0]['observed'] is False
    assert not read['absence_certified'] and not read['quality_approved']


def test_queries_use_observations_not_leading_question_and_refine_does_not_approve_trim(project):
    pac=packet(project);items=decisions(pac);items[3].update(status='present',observed='实际看到五个频段的EQ滑杆',visible_text='自定义')
    record(project,pac,items)
    match=sr.read({'project_id':project['id'],'query':'EQ','status':'present'})
    assert match['total']==1 and match['items'][0]['seconds']==pac['frames'][3]['seconds']
    row=match['items'][0];assert not row['identity_verified'] and not row['trim_approved']
    assert row['refine']['arguments']['start']<row['seconds']<row['refine']['arguments']['end']
    assert sr.read({'project_id':project['id'],'query':'调节页面'})['total']==0
    assert sr.read({'project_id':project['id'],'offset':7,'limit':1})['total']==8
    assert len(sr.read({'project_id':project['id'],'offset':7,'limit':1})['items'])==1


@pytest.mark.parametrize('change',['source','path','duration','removed'])
def test_stale_source_observations_are_excluded_and_cannot_record(project,change,tmp_path):
    pac=packet(project);record(project,pac)
    if change=='source':Path(project['assets'][0]['path']).write_bytes(b'new source')
    if change=='path':project['assets'][0]['path']=str(tmp_path/'missing.mp4')
    if change=='duration':project['assets'][0]['duration']=10
    if change=='removed':project['assets']=[]
    with pytest.raises(ValueError):record(project,pac)
    result=sr.read({'project_id':project['id']})
    assert result['stale_packets']==1 and not result['items'] and not result['inspected_windows']


def test_timeline_revision_does_not_expire_source_and_crops_remain_separate(project):
    pac=packet(project);record(project,pac);project['revision']+=1
    record(project,pac)
    assert sr.read({'project_id':project['id']})['total']==8
    other=packet(project,crop=[0,0,.5,.5]);record(project,other)
    rows=sr.read({'project_id':project['id']})
    assert rows['total']==16 and len(rows['inspected_windows'])==2


def test_different_targets_are_separate_and_refinement_keeps_the_target(project):
    first=packet(project,target='课程封面网格页面',question='区分运动统计页面');record(project,first)
    other=packet(project,target='运动数据统计页面',question='区分课程网格页面');record(project,other)
    rows=sr.read({'project_id':project['id'],'target':'课程封面'})
    assert rows['total']==8
    assert all(r['target']=='课程封面网格页面' for r in rows['items'])
    assert rows['items'][0]['refine']['arguments']['target']=='课程封面网格页面'
    assert [r['seconds'] for r in rows['items']]==sorted(r['seconds'] for r in rows['items'])
    # A new observation contract invalidates older target-ambiguous records.
    store=sr.state(project['id']);store['packets'][first['packet_id']]['binding']='old-contract'
    core.write_json(sr.path(project['id']),store)
    assert sr.read({'project_id':project['id'],'target':'课程封面'})['total']==0


@pytest.mark.parametrize('bad',['missing','duplicate','invented','bool_index','empty','status','no_text'])
def test_batch_atomicity_and_exact_frame_references(project,bad):
    pac=packet(project);items=decisions(pac)
    if bad=='missing':items.pop()
    if bad=='duplicate':items[1]=items[0]
    if bad=='invented':items[0]['frame_index']=8
    if bad=='bool_index':items[0]['frame_index']=False
    if bad=='empty':items[0]['observed']='通过'
    if bad=='status':items[0]['status']='approved'
    if bad=='no_text':items[0].pop('visible_text')
    with pytest.raises(ValueError):record(project,pac,items)
    assert not sr.state(project['id'])['reviews']


@pytest.mark.parametrize('kw',[{'start':-1},{'end':21},{'start':20},{'start':float('nan')},{'end':float('inf')},
                            {'samples':True},{'samples':1},{'samples':9},{'crop':[0,0,2,1]},{'target':''}])
def test_invalid_intervals_cannot_extract(project,kw):
    with pytest.raises(ValueError):packet(project,**kw)


def test_source_changes_during_extraction_do_not_save_packet(project,monkeypatch):
    original=agent_api.frame
    def changed(args):
        Path(project['assets'][0]['path']).write_bytes(str(args['seconds']).encode())
        return original(args)
    monkeypatch.setattr(agent_api,'frame',changed)
    with pytest.raises(ValueError,match='期间'):packet(project)
    assert not sr.state(project['id'])['packets']


def test_progressive_scope_mcp_native_image_delivery(project,monkeypatch):
    from agent_mcp import Bridge
    names={t['function']['name'] for t in agent_runner.tool_defs('inspect')}
    assert {'source_inspect','source_read','source_record'}<=names
    assert 'source_inspect' in agent_toolbox.GROUPS['picture'][1]
    value=packet(project)
    bridge=Bridge(auto_start=False);bridge.initialized=bridge.ready=True
    monkeypatch.setattr(bridge,'connect',lambda:None)
    monkeypatch.setattr(bridge,'request',lambda *a,**kw:copy.deepcopy(value))
    reply=bridge.handle({'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'source_inspect','arguments':{}}})['result']
    assert not reply['isError'] and len([v for v in reply['content'] if v['type']=='image'])==2
    assert 'source_frames' not in json.loads(reply['content'][-1]['text'])


@pytest.mark.parametrize('vision,limit,stopped,valid',[(True,None,False,True),(True,None,False,False),(False,None,False,True),(True,0,False,True),(True,None,True,True),(True,1,False,True)])
def test_runner_honors_budget_stop_and_invalid_model_is_not_retried(project,monkeypatch,tmp_path,vision,limit,stopped,valid):
    monkeypatch.setattr(agent_runner,'folder',lambda:tmp_path)
    monkeypatch.setattr(core,'api_key',lambda:'')
    calls=[]
    def model(*args,**kw):
        calls.append(args)
        args[0]['requests']+=1
        pac=json.loads(args[1][1]['content'][0]['text'])
        items=decisions(pac)
        if not valid:items.pop()
        return {'content':json.dumps({'items':items})}
    monkeypatch.setattr(agent_runner,'model_step',model)
    run={'id':core.uid(),'project_id':project['id'],'scope':'inspect','status':'running','observed_revision':1,
         'allow_vision':vision,'requests':0,'request_limit':limit,'events':[]}
    stop=threading.Event()
    if stopped:
        original=agent_api.frame
        monkeypatch.setattr(agent_api,'frame',lambda a:(stop.set(),original(a))[1])
    result=agent_runner.execute_step(run,{'function':{'name':'source_inspect','arguments':core.dump({
        'project_id':project['id'],'asset_id':'a','target':'查找自定义EQ页面'})}},None,stop)
    called=vision and limit!=0 and not stopped
    expected_calls=(2 if valid and limit!=1 else 1) if called else 0
    assert len(calls)==expected_calls and 'source_frames' not in result
    expected=('partial' if limit==1 else 'recorded') if valid and called else ('invalid' if called else 'extracted_only')
    assert result['review_status']==expected
    assert len(sr.state(project['id'])['reviews'])==int(called and valid and limit!=1)
    if limit==1:assert result['unreviewed_indexes']==[4,5,6,7]


def test_provider_failure_is_not_downgraded_to_bad_observation(project,monkeypatch,tmp_path):
    monkeypatch.setattr(agent_runner,'folder',lambda:tmp_path)
    monkeypatch.setattr(core,'api_key',lambda:'')
    def fail(*args,**kw):raise ValueError('provider quota exhausted')
    monkeypatch.setattr(agent_runner,'model_step',fail)
    run={'id':core.uid(),'project_id':project['id'],'scope':'inspect','status':'running','observed_revision':1,
         'allow_vision':True,'requests':0,'request_limit':None,'events':[]}
    with pytest.raises(ValueError,match='quota'):
        agent_runner.execute_step(run,{'function':{'name':'source_inspect','arguments':core.dump({
            'project_id':project['id'],'asset_id':'a','target':'自定义EQ调节页面'})}},None,threading.Event())
    assert not sr.state(project['id'])['reviews']
