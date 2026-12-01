import base64,copy,io,json,threading
from pathlib import Path
import pytest
from PIL import Image
from backend import core,shot_candidate as sc,source_review as sr,agent_api,agent_runner as ar,shot_repair


@pytest.fixture
def project(tmp_path,monkeypatch):
    f=tmp_path/'source.mp4';f.write_bytes(b'original')
    p={'id':'candidate-test','revision':4,'fps':30,'assets':[{'id':'a','kind':'video','path':str(f),'duration':20,'fps':30}],
       'scenes':[{'id':'s','asset_id':'a','frames':90,'source_in':5}], 'captions':[{'start':0,'end':3,'text':'展示课程页面'}]}
    monkeypatch.setattr(core,'get_project',lambda pid:p);monkeypatch.setattr(core,'project_dir',lambda pid:tmp_path)
    monkeypatch.setattr(sc.seq.caption_regression,'words',lambda p:([{'start':.1,'end':2.8,'text':'这里有运动课程'}],'实际剪后ASR'))
    monkeypatch.setattr(sc,'scan',lambda *a:{'frames_decoded':90,'first_pts':1.,'last_pts':3.966667,
        'selected':[{'seconds':s,'reasons':['in' if i==0 else 'out' if i==7 else 'quarter']} for i,s in enumerate([1,1.1,1.3,1.7,2,2.5,3,3.966667])]})
    monkeypatch.setattr(sc,'extract',lambda *a:Image.new('RGB',(640,360),'blue'))
    bio=io.BytesIO();Image.new('RGB',(64,36),'red').save(bio,format='JPEG')
    monkeypatch.setattr(agent_api,'frame',lambda a:{'frame':{'type':'image','mimeType':'image/jpeg','data':base64.b64encode(bio.getvalue()).decode()}})
    return p


def args(p,**kw):return dict(project_id=p['id'],expected_revision=p['revision'],scene_id='s',start_frame=0,end_frame=90,
                            asset_id='a',source_in=1,target='运动课程封面网格页面',**kw)


def items(packet):return [{'frame_index':f['index'],'status':'present','observed':'手机上显示多张运动课程封面','visible_text':'课程'} for f in packet['frames']]


def record(p,packet,**kw):return sc.record(dict(project_id=p['id'],packet_id=packet['packet_id'],items=items(packet),
    verdict='suitable',reason='候选首尾都能看到课程封面，与这段课程介绍对应，仍需实际预览确认。')|kw)


def test_exact_window_context_not_a_quality_approval(project):
    p=project;before=copy.deepcopy(p);packet=sc.inspect(args(p));assert p==before
    assert len(packet['source_frames'])==2 and packet['context']['spoken_text']=='这里有运动课程'
    assert packet['context']['source_end']==4 and not packet['quality_approved']
    with pytest.raises(ValueError,match='判断'):sc.require(p,args(p,candidate_packet_id=packet['packet_id']))
    record(p,packet);assert sc.require(p,args(p,candidate_packet_id=packet['packet_id']))==packet['packet_id']
    assert sc.read({'project_id':p['id']})['items'][0]['review']['verdict']=='suitable'
    assert not sc.read({'project_id':p['id']})['quality_approved']


@pytest.mark.parametrize('change',['revision','source','scene','captions','words','removed'])
def test_stale_checks_cannot_authorize_replacement(project,monkeypatch,change):
    p=project;packet=sc.inspect(args(p));record(p,packet)
    if change=='revision':p['revision']+=1
    elif change=='source':Path(p['assets'][0]['path']).write_bytes(b'changed source')
    elif change=='scene':p['scenes'][0]['source_in']=6
    elif change=='captions':p['captions'][0]['text']='别的口播'
    elif change=='words':monkeypatch.setattr(sc.seq.caption_regression,'words',lambda p:([],'没有识别'))
    elif change=='removed':p['assets']=[]
    assert not sc.current(p,packet)
    with pytest.raises(ValueError):sc.require(p,args(p,candidate_packet_id=packet['packet_id']))
    with pytest.raises(ValueError):record(p,packet)
    result=sc.read({'project_id':p['id']});assert result['stale_packets']==1 and not result['items']


@pytest.mark.parametrize('field,value',[('source_in',1.1),('end_frame',89),('start_frame',1),('asset_id','b'),('scene_id','other')])
def test_check_cannot_be_reused_for_a_different_range(project,field,value):
    packet=sc.inspect(args(project));record(project,packet);replacement=args(project,candidate_packet_id=packet['packet_id']);replacement[field]=value
    with pytest.raises(ValueError,match='不一致'):sc.require(project,replacement)


@pytest.mark.parametrize('status',['absent','uncertain'])
def test_missing_target_frame_cannot_be_approved(project,status):
    packet=sc.inspect(args(project));rows=items(packet);rows[1]['status']=status
    with pytest.raises(ValueError,match='目标'):record(project,packet,items=rows)
    assert not sc.state(project['id'])['reviews']
    record(project,packet,items=rows,verdict='mismatch')
    with pytest.raises(ValueError,match='可替换'):sc.require(project,args(project,candidate_packet_id=packet['packet_id']))


def test_no_asr_cannot_approve_using_caption_only(project,monkeypatch):
    monkeypatch.setattr(sc.seq.caption_regression,'words',lambda p:([],'没有识别'))
    packet=sc.inspect(args(project))
    assert packet['context']['captions'] and not packet['context']['words']
    with pytest.raises(ValueError,match='字音'):record(project,packet)
    record(project,packet,verdict='uncertain')


def test_neighbors_use_retained_scene_edges_and_are_not_target_requirements(project):
    a=args(project);a.update(start_frame=6,end_frame=84)
    packet=sc.inspect(a);ctx=packet['context']
    assert [(r['side'],round(r['seconds'],2)) for r in ctx['neighbors']]==[('before',5.16),('after',7.84)]
    assert len(packet['frames'])==10 and len(packet['source_frames'])==3
    rows=items(packet)
    for i in rows[8:]:i['status']='absent'
    record(project,packet,items=rows)


def test_duplicate_missing_invented_frame_not_allowed(project):
    packet=sc.inspect(args(project));rows=items(packet)
    for bad in (rows[:-1],[rows[0],*rows[:-1]],[*rows[:-1],dict(rows[-1],frame_index=77)]):
        with pytest.raises(ValueError):record(project,packet,items=bad)
    assert not sc.state(project['id'])['reviews']


def test_changed_during_extract_cannot_save(project,monkeypatch):
    def changed(*a):project['revision']+=1;return Image.new('RGB',(640,360),'blue')
    monkeypatch.setattr(sc,'extract',changed)
    with pytest.raises(ValueError,match='期间'):sc.inspect(args(project))
    assert not sc.state(project['id'])['packets']


def test_video_replace_cannot_bypass_candidate_check(project):
    p=project;p['auto_sfx']=False
    a=args(p);a.pop('target');a.update(labels=[],reason='替换课程画面')
    with pytest.raises(ValueError,match='候选检查'):shot_repair.prepare(p,a)


def test_absolute_timeline_frames_are_rejected_with_local_bounds(project):
    a=args(project);a.update(start_frame=22161,end_frame=22251)
    with pytest.raises(ValueError,match='共有90帧.*相对帧号'):sc.inspect(a)
    assert not sc.state(project['id'])['packets']


@pytest.mark.parametrize('limit,vision,invalid',[(None,True,False),(0,True,False),(1,True,False),(2,True,False),(None,False,False),(None,True,True)])
def test_internal_agent_budget_partial_invalid_no_retries(project,tmp_path,monkeypatch,limit,vision,invalid):
    monkeypatch.setattr(ar,'folder',lambda:tmp_path);monkeypatch.setattr(core,'api_key',lambda:'')
    calls=[]
    def model(run,messages,**kw):
        run['requests']+=1;calls.append(messages)
        if kw.get('vision'):
            pac=json.loads(messages[1]['content'][0]['text']);result={'items':items(pac)}
            if invalid:result['items'].pop()
        else:result={'verdict':'suitable','reason':'所有候选帧均为课程网格页面，与实际口播对应，首尾没有空白加载。'}
        return {'content':json.dumps(result)}
    monkeypatch.setattr(ar,'model_step',model)
    r={'id':core.uid(),'project_id':project['id'],'scope':'inspect','status':'running','observed_revision':4,
       'allow_vision':vision,'requests':0,'request_limit':limit,'events':[]}
    value=ar.execute_step(r,{'function':{'name':'shot_candidate_inspect','arguments':core.dump(args(project))}},None,threading.Event())
    expected='extracted_only' if not vision or limit==0 else 'invalid' if invalid else 'partial' if limit==1 else 'observed_only' if limit==2 else 'recorded'
    assert value['review_status']==expected
    assert len(sc.state(project['id'])['reviews'])==int(expected=='recorded')
    assert len(calls)==(0 if not vision else min(limit if limit is not None else 3,1 if invalid else 3))
    assert 'source_frames' not in value


def test_real_decode_selects_between_sample_flash_with_exact_pts(tmp_path):
    # A one-frame flash between quarter points must be selected and recovered.
    f=tmp_path/'flash.mp4'
    sc.media.run(['ffmpeg','-v','error','-f','lavfi','-i',"testsrc2=s=160x90:r=30:d=3,drawbox=x=0:y=0:w=iw:h=ih:color=white:t=fill:enable='eq(n,23)'",'-c:v','libx264','-y',str(f)])
    a={'path':str(f),'fps':30};r=sc.scan(a,.2,2.2,None)
    assert r['frames_decoded']==60 and r['first_pts']==pytest.approx(.2)
    assert any(abs(x['seconds']-23/30)<.0001 for x in r['selected'])
    im=sc.extract(a,23/30,None);assert float(sc.np.asarray(im.convert('L')).mean())>245
    # Variable PTS intervals remain actual timestamps, not frame_index / fps.
    v=tmp_path/'vfr.mp4'
    sc.media.run(['ffmpeg','-v','error','-i',str(f),'-vf',"select='not(eq(mod(n,3),1))'",'-fps_mode','vfr','-c:v','libx264','-y',str(v)])
    report=sc.scan({'path':str(v),'fps':30},.2,2.2,None)
    assert report['frames_decoded']==40 and report['largest_pts_gap']>.06


def test_model_failure_or_stop_does_not_save_approval(project,tmp_path,monkeypatch):
    monkeypatch.setattr(ar,'folder',lambda:tmp_path);monkeypatch.setattr(core,'api_key',lambda:'')
    stop=threading.Event()
    def model(run,messages,**kw):
        if kw.get('vision'):return {'content':json.dumps({'items':items(json.loads(messages[1]['content'][0]['text']))})}
        raise ValueError('provider unavailable')
    monkeypatch.setattr(ar,'model_step',model)
    r={'id':core.uid(),'project_id':project['id'],'scope':'inspect','status':'running','observed_revision':4,
       'allow_vision':True,'requests':0,'request_limit':None,'events':[]}
    call={'function':{'name':'shot_candidate_inspect','arguments':core.dump(args(project))}}
    with pytest.raises(ValueError,match='provider'):ar.execute_step(r,call,None,stop)
    assert not sc.state(project['id'])['reviews']
    def cancelled(run,messages,**kw):
        if kw.get('vision'):return model(run,messages,**kw)
        stop.set();return {'content':json.dumps({'verdict':'suitable','reason':'候选首尾都显示课程网格，和口播一致，可进入预检。'})}
    monkeypatch.setattr(ar,'model_step',cancelled)
    assert ar.execute_step(r,call,None,stop)['review_status']=='observed_only'
    assert not sc.state(project['id'])['reviews']


def test_native_mcp_packet_progressive_tools_and_scope(project,monkeypatch):
    from agent_mcp import Bridge
    from backend import agent_toolbox
    names={t['function']['name'] for t in ar.tool_defs('inspect')}
    assert {'shot_candidate_inspect','shot_candidate_record','shot_candidate_read'}<=names
    assert 'shot_replace_range' not in names
    assert 'shot_candidate_inspect' in agent_toolbox.GROUPS['picture'][1]
    value=sc.inspect(args(project));bridge=Bridge(auto_start=False);bridge.initialized=bridge.ready=True
    monkeypatch.setattr(bridge,'connect',lambda:None);monkeypatch.setattr(bridge,'request',lambda *a,**k:copy.deepcopy(value))
    r=bridge.handle({'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'shot_candidate_inspect','arguments':{}}})['result']
    assert len([i for i in r['content'] if i['type']=='image'])==2
    public=json.loads(r['content'][-1]['text']);assert 'source_frames' not in public and public['context']['words']
