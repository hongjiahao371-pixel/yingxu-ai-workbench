import base64, copy, io, json
from pathlib import Path
import pytest
from PIL import Image
from backend import sequence_review as sr, core, production as pr, agent_api, agent_runner


@pytest.fixture
def project(tmp_path, monkeypatch):
    src=tmp_path/'source.mp4';src.write_bytes(b'source');out=tmp_path/'export.mp4';out.write_bytes(b'export')
    p={'id':'sequence-test','revision':1,'fps':30,'assets':[{'id':'a','path':str(src),'description':'待核对的型号线索'}],
       'scenes':[{'id':'s1','asset_id':'a','source_in':0,'frames':60},
                 {'id':'s2','asset_id':'a','source_in':.2,'frames':60}],
       'captions':[{'start':1,'end':3,'text':'前款介绍而后款切入'}], 'listening':[],
       'exports':[{'id':'e','path':str(out),'revision':1,'duration':4,'start':0,'kind':'完整成片','sha256':pr.sha(out)}]}
    monkeypatch.setattr(core,'get_project',lambda pid:p)
    monkeypatch.setattr(core,'project_dir',lambda pid:tmp_path)
    monkeypatch.setattr(sr.caption_regression,'words',lambda p:([
        {'text':'前款','start':1,'end':1.6},{'text':'后款','start':2.3,'end':2.8}],'实际ASR'))
    img=Image.new('RGB',(64,36),'blue');bio=io.BytesIO();img.save(bio,format='JPEG')
    monkeypatch.setattr(agent_api,'frame',lambda a:{'frame':{'type':'image','mimeType':'image/jpeg',
        'data':base64.b64encode(bio.getvalue()).decode()},'evidence_id':str(a['seconds'])})
    return p


def packet(p, ids=None): return sr.inspect({'project_id':p['id'],'scene_ids':ids or ['s1','s2']})


def decisions(pac):
    return [{'scene_id':i['scene_id'],'verdict':'suitable','observed':'实际看到蓝色耳机','narrative_fit':'产品特写承接体验评论','issues':[]} for i in pac['items']]


def test_words_do_not_leak_the_entire_overlapping_caption(project):
    rows=sr.shots(project)
    assert rows[0]['spoken_text']=='前款' and rows[1]['spoken_text']=='后款'
    assert rows[0]['frames']==60 and rows[0]['fps']==30
    assert rows[0]['overlapping_captions']==rows[1]['overlapping_captions']
    assert sr.continuity(rows)[0]['source_jump_seconds']==-1.8


def test_real_packet_extraction_is_not_review_and_coverage_is_not_approval(project):
    pac=packet(project,['s1']);assert sr.coverage(project)['reviewed']==0
    assert len(pac['sequence_frames'])==1 and len(pac['items'][0]['frames'])==3
    assert pac['items'][0]['frames'][0]['seconds']==pytest.approx(.06)
    assert pac['items'][0]['frames'][-1]['seconds']==pytest.approx(1.94)
    sr.record({'project_id':project['id'],'packet_id':pac['packet_id'],'items':decisions(pac)})
    cov=sr.coverage(project);assert cov['reviewed']==1 and not cov['complete'] and not cov['quality_approved']
    pac=packet(project,['s2']);assert pac['items'][0]['frames'][0]['role']=='previous'
    sr.record({'project_id':project['id'],'packet_id':pac['packet_id'],'items':decisions(pac)})
    cov=sr.coverage(project);assert cov['complete'] and not cov['quality_approved'] and not cov['full_audio_review']


@pytest.mark.parametrize('change',['revision','captions','source','export','words'])
def test_stale_packets_cannot_complete_a_new_review(project,monkeypatch,change):
    pac=packet(project)
    if change=='revision':project['revision']+=1
    if change=='captions':project['captions'][0]['text']='重新剪辑后的字幕'
    if change=='source':Path(project['assets'][0]['path']).write_bytes(b'changed source')
    if change=='export':Path(project['exports'][0]['path']).write_bytes(b'changed export')
    if change=='words':monkeypatch.setattr(sr.caption_regression,'words',lambda p:([],'new words'))
    with pytest.raises(ValueError):sr.record({'project_id':project['id'],'packet_id':pac['packet_id'],'items':decisions(pac)})
    assert not sr.coverage(project)['complete']


@pytest.mark.parametrize('bad',['missing','duplicate','unknown','wrong_frame','mismatch_without_evidence','empty_observation'])
def test_model_response_must_cover_exact_packet_with_specific_evidence(project,bad):
    pac=packet(project);items=decisions(pac)
    if bad=='missing':items.pop()
    if bad=='duplicate':items[1]=copy.deepcopy(items[0])
    if bad=='unknown':items[1]['scene_id']='invented'
    if bad=='wrong_frame':items[0]['issues']=[{'code':'continuity','frame_index':3,'detail':'引用不存在的第四帧'}]
    if bad=='mismatch_without_evidence':items[0]['verdict']='mismatch'
    if bad=='empty_observation':items[0]['observed']='通过'
    with pytest.raises(ValueError):sr.record({'project_id':project['id'],'packet_id':pac['packet_id'],'items':items})
    assert sr.coverage(project)['reviewed']==0


def test_preview_and_modified_export_cannot_supply_whole_film_coverage(project):
    project['exports'][0]['kind']='片段预览'
    with pytest.raises(ValueError):packet(project)
    project['exports'][0]['kind']='完整成片';Path(project['exports'][0]['path']).write_bytes(b'tampered')
    with pytest.raises(ValueError,match='哈希'):packet(project)


def test_agent_and_mcp_share_the_same_tools():
    names={t['function']['name'] for t in agent_runner.tool_defs('inspect')}
    assert {'sequence_read','sequence_inspect','sequence_record'}<=names
    agent_api.validate_arguments('sequence_inspect',{'project_id':'p','scene_ids':['a']})
    with pytest.raises(ValueError):agent_api.validate_arguments('sequence_inspect',{'project_id':'p','scene_ids':['a','a']})


def test_paragraph_context_keeps_the_pair_subject_across_cuts(project):
    project['voice_compilation']={'mapping':[{'start':0,'end':1,'text':'Q2和SE一起比较'},
        {'start':1,'end':2,'text':'前者佩戴'}, {'start':2,'end':4,'text':'后者佩戴'}]}
    assert sr.shots(project)[1]['narration_context'][0]['text']=='Q2和SE一起比较'


def test_listening_gap_carries_exact_insert_and_neighbors_without_inventing_speech(project,monkeypatch):
    monkeypatch.setattr(sr.caption_regression,'words',lambda p:([],'实际ASR'))
    project['voice_compilation']={'mapping':[
        {'start':-2,'end':0,'text':'先听未开杜比'},
        {'start':4,'end':6,'text':'下面介绍EQ'}]}
    project['listening']=[{'start':0,'end':2,'product':'SE 未开杜比','group':'杜比对比','asset_id':'dry'},
        {'start':2,'end':4,'product':'SE 开启杜比','group':'杜比对比','asset_id':'wet'}]
    first,second=sr.shots(project)
    assert first['spoken_text']==second['spoken_text']==''
    assert first['listening'] and second['listening']
    assert first['listening_context']==[project['listening'][0]]
    assert second['listening_context']==[project['listening'][1]]
    assert first['narration_context']==project['voice_compilation']['mapping']
    assert second['narration_context']==first['narration_context']


def test_mcp_sends_each_sequence_board_as_a_native_image(project,monkeypatch):
    from agent_mcp import Bridge
    value=packet(project)
    bridge=Bridge(auto_start=False);bridge.initialized=bridge.ready=True
    monkeypatch.setattr(bridge,'connect',lambda:None)
    monkeypatch.setattr(bridge,'request',lambda *a,**k:copy.deepcopy(value))
    reply=bridge.handle({'jsonrpc':'2.0','id':1,'method':'tools/call','params':{
        'name':'sequence_inspect','arguments':{'project_id':project['id'],'scene_ids':['s1','s2']}}})['result']
    assert not reply['isError']
    images=[v for v in reply['content'] if v['type']=='image']
    assert len(images)==2 and all(v['mimeType']=='image/jpeg' for v in images)
    metadata=json.loads(reply['content'][-1]['text'])
    assert 'sequence_frames' not in metadata and len(metadata['items'])==2
    assert sr.coverage(project)['reviewed']==0


@pytest.mark.parametrize('vision,limit,expected_calls',[(True,None,2),(False,None,0),(True,0,0)])
def test_incomplete_batch_is_not_repaired_by_position_or_silently_retried(project,monkeypatch,tmp_path,vision,limit,expected_calls):
    import threading
    monkeypatch.setattr(agent_runner,'folder',lambda:tmp_path)
    monkeypatch.setattr(core,'api_key',lambda:'')
    calls=[]
    def reply(*args,**kwargs):
        calls.append(args)
        # The provider repeats its first answer even for the next board.
        return {'content':json.dumps({'items':[{'scene_id':'s1','verdict':'suitable',
            'observed':'实际看到蓝色耳机','narrative_fit':'产品特写承接体验评论','issues':[]}]})}
    monkeypatch.setattr(agent_runner,'model_step',reply)
    run={'id':core.uid(),'project_id':project['id'],'scope':'inspect','status':'running',
         'observed_revision':project['revision'],'allow_vision':vision,'requests':0,'request_limit':limit,'events':[]}
    result=agent_runner.execute_step(run,{'function':{'name':'sequence_inspect','arguments':core.dump({
        'project_id':project['id'],'scene_ids':['s1','s2']})}},None,threading.Event())
    assert len(calls)==expected_calls and sr.coverage(project)['reviewed']==0
    assert 'sequence_frames' not in result and len(result['image_urls'])==2
    if expected_calls:
        assert result['review_status']=='invalid'
        assert [r['arguments']['scene_ids'] for r in result['next_batches']]==[['s1'],['s2']]
    else:
        assert result['review_status']=='extracted_only' and 'next_batches' not in result


@pytest.mark.parametrize('limit,stop_last,expected',[(None,False,2),(1,False,0),(None,True,0)])
def test_internal_review_uses_one_board_with_its_own_id_per_request(project,monkeypatch,tmp_path,limit,stop_last,expected):
    import threading
    monkeypatch.setattr(agent_runner,'folder',lambda:tmp_path)
    monkeypatch.setattr(core,'api_key',lambda:'')
    stop=threading.Event();calls=[]
    def reply(run,messages,**kwargs):
        content=messages[-1]['content']
        images=[v for v in content if v['type']=='image_url']
        assert len(images)==1
        payload=json.loads(content[0]['text']);assert len(payload['items'])==1
        item=payload['items'][0];calls.append(item['scene_id'])
        assert item['scene_id'] in ('s1','s2') and 'previous' in item
        run['requests']+=1
        if stop_last and len(calls)==2:stop.set()
        return {'content':json.dumps({'items':[{'scene_id':item['scene_id'],'verdict':'suitable',
            'observed':'实际看到蓝色耳机','narrative_fit':'产品特写承接体验评论','issues':[]}]})}
    monkeypatch.setattr(agent_runner,'model_step',reply)
    run={'id':core.uid(),'project_id':project['id'],'scope':'inspect','status':'running',
         'observed_revision':project['revision'],'allow_vision':True,'requests':0,'request_limit':limit,'events':[]}
    out=agent_runner.execute_step(run,{'function':{'name':'sequence_inspect','arguments':core.dump({
        'project_id':project['id'],'scene_ids':['s1','s2']})}},None,stop)
    assert calls==(['s1'] if limit==1 else ['s1','s2'])
    assert sr.coverage(project)['reviewed']==expected
    assert out['review_status']==('recorded' if expected else 'partial')
