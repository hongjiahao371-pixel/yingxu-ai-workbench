import copy,json,queue,socket,subprocess,sys,threading,time
from pathlib import Path
import numpy as np
import pytest,soundfile as sf,uvicorn
from PIL import Image
from backend import core,agent_api,agent_runner as ar,style_packs,edit_evaluations as ev
from backend.intelligence import make_scene
from backend.server import app,start_job

@pytest.fixture
def project(tmp_path):
    image=tmp_path/'product.png';Image.new('RGB',(640,360),(100,120,140)).save(image)
    audio=tmp_path/'mix.wav';sf.write(audio,np.sin(np.arange(96000)*.06)*.05,48000)
    p=core.create_project('Agent integration',voice_duration=2,audio_mode='mixed',mix_path=str(audio),auto_sfx=False,editing_profile='tech-review-v1')
    p['assets']=[dict(id='image',kind='image',path=str(image),name='产品',duration=0,width=640,height=360,tags=[])]
    p['scenes']=[make_scene({'frames':60,'text':'测试'},'image',0)]
    p['scenes'][0]['labels']=[dict(primary='产品',secondary='42 W',x=.5,y=.1)]
    core.save_project(p)
    yield p
    for rid,event in list(ar.ACTIVE.items()):event.set()
    until=time.time()+10
    while ar.ACTIVE and time.time()<until:time.sleep(.02)

def style_args(p,**extra):
    return dict(project_id=p['id'],expected_revision=p['revision'],pack_id='review-clean',scene_ids=[p['scenes'][0]['id']],parts=['labels'],**extra)

@pytest.mark.parametrize('scope,part',[('labels','labels'),('color','color'),('audio','sound'),('full','labels')])
def test_style_tools_enforce_scope_and_review_anchor(project,scope,part):
    r=dict(id='test',project_id=project['id'],scope=scope)
    args=style_args(project);args['parts']=[part]
    ar.policy(r,'style_pack_apply',args)
    if scope!='full':
        bad=dict(args,parts=[part,'sound' if part!='sound' else 'labels'])
        with pytest.raises(ValueError,match='范围'):ar.policy(r,'style_pack_apply',bad)
        tool=next(t['function'] for t in ar.tool_defs(scope) if t['function']['name']=='style_pack_apply')
        assert tool['parameters']['properties']['parts']['items']['enum']==[part]
    if scope in ('labels','color'):
        r['repair_scene_ids']=['different']
        with pytest.raises(ValueError,match='批注'):ar.policy(r,'style_pack_apply',args)

def test_discovery_matches_real_tools_without_granting_permissions(project):
    result=agent_api.execute('agent_capabilities',{},start_job)
    assert set(result['mcp_tools'])=={t['name'] for t in agent_api.TOOLS}
    for scope,tools in result['internal_scopes'].items():
        assert set(tools)=={t['function']['name'] for t in ar.tool_defs(scope)}
        for name in ('evaluation_capture','evaluation_trial','project_import_package','style_pack_capture'):
            assert name not in tools
    assert 'project_package' in result['internal_scopes']['full']
    r=dict(id='test',project_id=project['id'],scope='labels')
    for name in ('project_package','editor_handoff','evaluation_capture'):
        with pytest.raises(ValueError,match='不允许'):ar.policy(r,name,{'project_id':project['id']})
    with pytest.raises(ValueError,match='验收副本'):ar.policy(r,'evaluation_check',dict(project_id=project['id'],case_id='not-a-trial'))
    with pytest.raises(ValueError):ar.policy(dict(r,scope='inspect'),'style_pack_apply',style_args(project))

def tool_reply(name,args):
    return {'tool_calls':[{'id':core.uid(),'type':'function','function':{'name':name,'arguments':json.dumps(args)}}]}

def test_internal_loop_applies_previews_packages_handoff_and_evaluates(project,monkeypatch):
    style_packs.apply(style_args(project,dry_run=False));original=core.get_project(project['id'])
    case=ev.capture(dict(project_id=project['id'],expected_revision=1,from_revision=0,name='已确认样式',instruction='应用清爽双行标识，预览、打包并交接',approved=True,facets=['labels']))
    trial=ev.trial({'case_id':case['id']});pid=trial['project_id'];seen=[]
    monkeypatch.setattr(core,'provider_config',lambda:{'base_url':'https://example.invalid','model':'mock-editor','max_tokens':1000})
    monkeypatch.setattr(core,'api_key',lambda:'')
    actions=['agent_capabilities','dry_style','style_pack_apply','run_job','project_package','editor_handoff','evaluation_check','finish']
    def model(config,messages,tools,vision):
        seen[:] = copy.deepcopy(messages)
        name=actions.pop(0);p=core.get_project(pid);args=dict(project_id=pid,expected_revision=p['revision'])
        if name=='finish':return {'content':'实际预览和交接文件已生成，仍待审阅。'},{}
        if name=='agent_capabilities':args={'scope':'full','tool_groups':['style','transfer','review']}
        if name in ('dry_style','style_pack_apply'):args=style_args(p,dry_run=name=='dry_style');name='style_pack_apply'
        if name=='run_job':args.update(kind='timeline_preview',start=0,seconds=2)
        if name=='project_package':args['include_media']=True
        if name=='evaluation_check':args=dict(project_id=pid,case_id=case['id'])
        assert name in {t['function']['name'] for t in tools}
        return tool_reply(name,args),{}
    monkeypatch.setattr(ar,'request_model',model)
    run=ar.start(pid,dict(instruction=case['instruction'],scope='full',request_limit=12),start_job)
    until=time.time()+60
    while run['id'] in ar.ACTIVE and time.time()<until:time.sleep(.03)
    finished=ar.read(run['id']);assert finished['status']=='review',finished['message']
    assert finished['requests']==8 and not actions and finished['child_job'] is None
    assert core.get_project(project['id'])==original
    results=[json.loads(m['content']) for m in seen if m['role']=='tool']
    assert results[1]['dry_run'] and results[2]['changed']
    for row in results[3:6]:assert row.get('status')=='done',row
    package=results[4]['result'];handoff=results[5]['result']
    assert Path(package['folder'],'project.yingxu.json').is_file() and Path(handoff['path']).is_file()
    assert results[6]['automatic_match'] and '待核对' in results[6]['human_review']
    assert Path(core.get_project(pid)['exports'][-1]['path']).is_file()

def test_external_stdio_agent_roundtrip_against_actual_server(project):
    # The real bridge talks to a real isolated HTTP server, without a model service.
    sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,log_level='error',access_log=False,ws='none'))
    thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
    until=time.time()+5
    while not server.started and time.time()<until:time.sleep(.02)
    assert server.started
    proc=subprocess.Popen([sys.executable,'-X','utf8','agent_mcp.py','--url',f'http://127.0.0.1:{port}','--no-start'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf8')
    rows=queue.Queue();reader=threading.Thread(target=lambda:[rows.put(line) for line in proc.stdout],daemon=True);reader.start();counter=0
    def rpc(method,params=None,notify=False):
        nonlocal counter
        counter+=1;message=dict(jsonrpc='2.0',method=method,params=params or {})
        if not notify:message['id']=counter
        proc.stdin.write(json.dumps(message)+'\n');proc.stdin.flush()
        if notify:return
        result=json.loads(rows.get(timeout=30));assert result['id']==counter and 'error' not in result,result
        return result['result']
    def call(name,args):
        out=rpc('tools/call',{'name':name,'arguments':args});assert not out['isError'],out
        return json.loads(out['content'][-1]['text'])
    def completed(job):
        deadline=time.time()+30
        while time.time()<deadline:
            result=call('job_status',job)
            if result['status'] not in ('queued','running'):
                assert result['status']=='done',result.get('message')
                return result['result']
            time.sleep(.05)
        raise AssertionError('actual media job timed out')
    try:
        assert rpc('initialize',{'protocolVersion':'2025-06-18'})['serverInfo']['version'].startswith('0.19.')
        rpc('notifications/initialized',notify=True)
        names={t['name'] for t in rpc('tools/list')['tools']}
        assert names==set(call('agent_capabilities',{})['mcp_tools'])
        args=style_args(project,dry_run=True);assert call('style_pack_apply',args)['dry_run']
        changed=call('style_pack_apply',dict(args,dry_run=False));assert changed['revision']==1
        # Reusing the old revision fails through the transport, not just a unit call.
        failed=rpc('tools/call',{'name':'style_pack_apply','arguments':dict(args,dry_run=False)})
        assert failed['isError'] and core.get_project(project['id'])['revision']==1
        rendered=completed(call('run_job',dict(project_id=project['id'],expected_revision=1,kind='timeline_preview',start=0,seconds=2)))
        assert Path(rendered['path']).is_file()
        revision=call('timeline_read',{'project_id':project['id']})['revision']
        pack=completed(call('project_package',dict(project_id=project['id'],expected_revision=revision)))
        assert call('project_import_package',{'folder':pack['folder']})['can_import']
        handoff=completed(call('editor_handoff',dict(project_id=project['id'],expected_revision=revision)))
        assert handoff['roundtrip_verified'] and Path(handoff['path']).is_file()
    finally:
        proc.stdin.close()
        try:proc.wait(timeout=5)
        except subprocess.TimeoutExpired:proc.kill();proc.wait()
        server.should_exit=True;thread.join(timeout=5);sock.close()

@pytest.mark.parametrize('name,handler',[('project_package','package'),('editor_handoff','handoff')])
def test_agent_can_cancel_delegated_transfer_without_false_completion(project,monkeypatch,name,handler):
    from backend import project_transfer
    entered=threading.Event()
    def slow(pid,task,*args):
        entered.set()
        deadline=time.time()+10
        while time.time()<deadline:task.check();time.sleep(.02)
        raise AssertionError('cancellation did not reach the media task')
    monkeypatch.setattr(project_transfer,handler,slow)
    monkeypatch.setattr(core,'provider_config',lambda:{'base_url':'https://example.invalid','model':'mock-editor','max_tokens':1000})
    monkeypatch.setattr(core,'api_key',lambda:'')
    monkeypatch.setattr(ar,'request_model',lambda *a:(tool_reply(name,{'project_id':project['id'],'expected_revision':0}),{}))
    run=ar.start(project['id'],dict(instruction='生成交接文件',scope='full',request_limit=1),start_job)
    assert entered.wait(5)
    ar.stop_run(run['id']);until=time.time()+10
    while run['id'] in ar.ACTIVE and time.time()<until:time.sleep(.03)
    result=ar.read(run['id'])
    assert result['status']=='stopped' and result['child_job'] is None
    assert core.get_project(project['id'])==project
    jobs=core.job_list(project['id'])
    assert len(jobs)==1 and jobs[0]['status']=='cancelled' and not json.loads(jobs[0]['result'])
