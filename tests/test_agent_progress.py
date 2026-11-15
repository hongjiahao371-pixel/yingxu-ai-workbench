import copy,json
import pytest
from backend import core,agent_api,agent_progress as ap,agent_history as ah,agent_runner as ar,narration,narration_local_review as local,delivery

@pytest.fixture
def p(tmp_path,monkeypatch):
    core.init()  # Also runnable alone, without another test importing the server.
    monkeypatch.setattr(core,'api_key',lambda:'')
    source=tmp_path/'voice.wav';source.write_bytes(b'original-source-for-binding')
    image=tmp_path/'image.png';image.write_bytes(b'source-image-for-binding')
    caps=[{'id':'c00000','start':0.,'end':4.,'text':'一句话','words':[{'start':1.,'end':3.,'text':'一句话'}]}]
    p=core.create_project('Progress',narration=str(source),source_transcript={'fingerprint':core.fingerprint(source),'captions':caps},
        assets=[{'id':'asset1','path':str(image),'kind':'image','name':'image'}],
        narration_draft={'id':'draft1','source_fingerprint':core.fingerprint(source),'transcript_signature':narration.digest(caps),'inserts':[],'warnings':[],'ready_to_compile':False,'takes':[{'take_id':'t1','sentence_id':'s1','source_start':1.,'source_end':3.,'text':'一句话','reason':'原文'}]})
    return p

def args(p,**overrides):
    return dict(project_id=p['id'],expected_revision=p['revision'],key='one-phrase',phase='narration',status='decided',
                decision='保留当前选段，继续下一项',basis='局部识别仅提供文字与剪点候选，尚未实际回听。',take_ids=['t1'],**overrides)

def note(p,**overrides):
    a=args(p);a.update(overrides);return agent_api.execute('progress_record',a,None)

def review(p):
    rid=core.uid();audio=local.folder(p['id'])/(rid+'.wav');audio.parent.mkdir(parents=True,exist_ok=True);audio.write_bytes(b'local-audio')
    data={'id':rid,'project_id':p['id'],'start':0.,'end':4.,'binding':local.binding(p),'audio_fingerprint':core.fingerprint(audio),
          'captions':[{'start':1.,'end':3.,'text':'一句话','words':[{'start':1.,'end':3.,'text':'一句话'}]}]}
    core.write_json(local.folder(p['id'])/(rid+'.json'),data);return rid

def test_persists_without_mutating_project_or_acceptance(p):
    before=core.get_project(p['id']);wf=delivery.workflow_read({'project_id':p['id']})
    value=note(p);assert value['entry']['current'] is True
    assert core.get_project(p['id'])==before
    assert delivery.workflow_read({'project_id':p['id']})==wf
    assert ap.read({'project_id':p['id']})['items'][0]['decision']==value['entry']['decision']
    assert len(list((ap.folder(p['id'])/'history').glob('*.json')))==1

def test_only_affected_take_changes_invalidate_note(p):
    note(p);p['revision']+=1;p['narration_draft']['takes'].append({'take_id':'other','source_start':4,'source_end':5});core.save_project(p)
    assert ap.read({'project_id':p['id']})['items'][0]['current'] is True
    p['narration_draft']['takes'][0]['source_start']=1.1;core.save_project(p)
    assert ap.read({'project_id':p['id']})['items'][0]['current'] is False

def test_source_changes_invalidate_note(p):
    note(p)
    from pathlib import Path
    Path(p['narration']).write_bytes(b'changed-original')
    assert ap.read({'project_id':p['id']})['items'][0]['binding_status']=='stale'

def test_evidence_is_real_current_and_bound_to_take(p):
    with pytest.raises(ValueError,match='不存在'):note(p,source_review_ids=[core.uid()])
    rid=review(p);assert note(p,source_review_ids=[rid])['entry']['current']
    audio=local.folder(p['id'])/(rid+'.wav');audio.write_bytes(b'changed')
    assert not ap.read({'project_id':p['id']})['items'][0]['current']

def test_unrelated_review_rejected(p):
    rid=review(p);p['narration_draft']['takes'][0].update(source_start=6,source_end=8);core.save_project(p)
    with pytest.raises(ValueError,match='未关联'):note(p,source_review_ids=[rid])

def test_stale_revision_foreign_owner_and_invalid_subjects_rejected(p):
    with pytest.raises(ValueError,match='版本'):note(p,expected_revision=9)
    with pytest.raises(ValueError,match='不存在'):note(p,take_ids=['not-here'])
    core.AGENT_PROJECTS[p['id']]='other-run'
    try:
        with pytest.raises(ValueError):note(p)
    finally:core.AGENT_PROJECTS.pop(p['id'])
    assert ap.read({'project_id':p['id']})['total']==0

def test_asset_binding_and_plans_are_not_false_completion(p):
    planned=note(p,status='planned',take_ids=[])
    assert planned['entry']['current'] is None
    with pytest.raises(ValueError,match='必须关联'):note(p,take_ids=[])
    value=note(p,take_ids=[],asset_ids=['asset1']);assert value['entry']['current']
    p['assets'][0]['log_profile']='dlog2';core.save_project(p)
    assert not ap.read({'project_id':p['id']})['items'][0]['current']

def test_updates_preserve_audit_and_filtering(p):
    first=note(p);second=note(p,decision='新证据下改为待回听',status='needs_review')
    assert first['entry']['id']!=second['entry']['id']
    note(p,key='listen-next',phase='listening',status='planned',take_ids=[])
    assert ap.read({'project_id':p['id'],'phase':'narration'})['total']==1
    assert ap.read({'project_id':p['id'],'key':'listen-next'})['items'][0]['current'] is None
    assert ap.read({'project_id':p['id'],'limit':1})['next_offset']==1
    assert len(list((ap.folder(p['id'])/'history').glob('*.json')))==3

def test_permissions_and_schema(p):
    r={'project_id':p['id'],'id':core.uid(),'scope':'full'}
    ar.policy(r,'progress_record',args(p))
    r['scope']='inspect';ar.policy(r,'progress_read',{'project_id':p['id']})
    with pytest.raises(ValueError):ar.policy(r,'progress_record',args(p))
    bad=args(p);bad['decision']='x'*801
    with pytest.raises(ValueError):agent_api.validate_arguments('progress_record',bad)

def test_checkpoint_retains_decision_even_when_recent_groups_evicted(p):
    note(p)
    r={'id':core.uid(),'project_id':p['id'],'scope':'full','instruction':'完成整片','status':'stopped','requests':1,'request_limit':None,
       'created':core.now(),'observed_revision':p['revision'],'pending':[],'inflight':None,'messages':[{'role':'system','content':'规则'},{'role':'user','content':'完成整片'},{'role':'assistant','content':'x'*100000}]}
    assert ah.checkpoint(r)
    fact=json.loads(r['messages'][1]['content']);entry=fact['actual_state']['work_decisions']['items'][0]
    assert entry['key']=='one-phrase' and entry['current'] and entry['decision']=='保留当前选段，继续下一项'
    assert r['requests']==1

def test_compact_patch_keeps_full_journal_and_does_not_claim_warnings_fixed(p):
    r={'id':core.uid(),'project_id':p['id'],'observed_revision':0,'history_steps':[]}
    value={'revision':1,'changed_take_ids':['t1'],'draft':{'take_count':1},'warnings':[{'words':'原音字音'*5000}],'warning_next_offset':20}
    call={'id':'call1','function':{'name':'narration_patch','arguments':'{}'}}
    index=ah.record_step(r,call,value);inline=json.loads(ah.result_message(r,index,value))
    assert len(core.dump(inline))<1500 and inline['warning_page_count']==1 and inline['warnings_more']
    assert '不表示已经解决' in inline['warning_note']
    raw=json.loads((ah.folder(r['id'])/'step_000000.json').read_text('utf8'))
    assert raw['result']==value and inline['full_result']['arguments']['step']==0

def test_legacy_result_reconstruction_unchanged(p):
    r={'id':core.uid(),'project_id':p['id'],'history_steps':[{'tool':'narration_patch'}]}
    value={'revision':0,'warnings':[{'text':'legacy'}]}
    assert json.loads(ah.result_message(r,0,value))==value
