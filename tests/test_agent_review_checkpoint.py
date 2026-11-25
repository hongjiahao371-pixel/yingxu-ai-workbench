import copy,json
from backend import core,agent_history as ah,agent_finish_checks as fc,diagnostic_review as dr,delivery
from backend import agent_review_checkpoint as review,agent_runner as ar
from test_agent_history import project,run,call


def candidates(p):
    p['script']='测试 X Clip 的外观。\n测试 X Clip 的声音。'
    p['captions']=[{'start':0,'end':.5,'text':'测试 X Cllp 的外观'},
                   {'start':.5,'end':1,'text':'测试 X Cllp 的声音'}]
    core.save_project(p)
    return dr.read({'project_id':p['id'],'check':'content','limit':1})


def test_checkpoint_keeps_partial_read_and_current_decision_without_acceptance(project):
    p=project;page=candidates(p);r=run(p);r['completion_target']='export'
    fc.remember(r,'diagnostic_read',{},page,p)
    item=page['items'][0]
    dr.update({'project_id':p['id'],'expected_revision':0,'expected_review_revision':page['review_revision'],
        'snapshot':page['snapshot'],'items':[{'id':item['id'],'status':'deferred',
        'note':'需要核对原文与实际声音，当前不改变既有字幕。','evidence':'已读取当前字幕与文稿对照，未取得原音听辨依据。'}]})
    original=copy.deepcopy(p);receipts=copy.deepcopy(r['diagnostic_reads'])
    assert ah.checkpoint(r,force=True)
    state=json.loads(r['messages'][1]['content'])['actual_state']['finishing_review']
    task=next(t for t in state['current_checks']['tasks'] if t['key']=='content')
    assert task['read']==1 and task['next']['arguments']['offset']==1
    assert state['recorded_decisions'][0]['id']==item['id']
    assert state['recorded_decisions'][0]['status']=='deferred'
    assert state['pending_batch']['items'][0]['id']!=item['id']
    assert state['pending_batch']['review_revision']==1
    assert state['current_checks']['dispositions']['unresolved']>0
    assert not state['current_checks']['dispositions']['quality_accepted']
    assert r['diagnostic_reads']==receipts and r['requests']==2
    assert core.get_project(p['id'])==original
    assert ah.checkpoint(r,force=True)
    assert r['diagnostic_reads']==receipts


def test_stale_caption_basis_does_not_keep_old_read_or_decision(project):
    p=project;page=candidates(p);r=run(p)
    fc.remember(r,'diagnostic_read',{},page,p)
    dr.update({'project_id':p['id'],'expected_revision':0,'expected_review_revision':0,'snapshot':page['snapshot'],
        'items':[{'id':page['items'][0]['id'],'status':'deferred','note':'此候选保留待回听，不更改原剪点。','evidence':'现有字幕文字与口播识别可能不一致，需要实际回听。'}]})
    p['script']+='\n新的上下文需要重新核对。';p['revision']+=1;core.save_project(p)
    state=review.snapshot(r,p,delivery.workflow_read({'project_id':p['id']}))
    assert state['recorded_decisions_total']==0
    assert next(t for t in state['current_checks']['tasks'] if t['key']=='content')['read']==0


def frame_setup(p,tmp_path):
    video=tmp_path/'video.mp4';video.write_bytes(b'local export binding fixture')
    e={'id':'export','path':str(video),'revision':0,'kind':'完整成片','duration':1}
    p['exports']=[e];core.save_project(p);return e,video


def remember_frame(r,p,e,t,text='实际画面观察记录',observed=True):
    from backend.production import stamp
    ident=delivery.register_evidence(p,e,'frame',t,t,stamp(e['path']))
    result={'evidence_id':ident,'seconds':t,'visual_review':text}
    ah.record_step(r,call('inspect_frame',{'export_id':e['id'],'seconds':t,'question':'画面中的文字是什么'},len(r.get('history_steps',[]))),result)
    if observed:r.setdefault('visually_observed_evidence',[]).append(ident)
    return ident


def test_only_actual_model_observations_keep_current_frame_proof_and_full_journal(project,tmp_path):
    p=project;r=run(p);e,video=frame_setup(p,tmp_path)
    first=remember_frame(r,p,e,.2,'旧观察')
    remember_frame(r,p,e,.3,observed=False)
    remember_frame(r,p,e,.2,'新的观察'*300+'完整结尾')
    rows=review.observations(r,p,e)
    assert len(rows)==1 and rows[0]['evidence_id']==first
    assert rows[0]['observation_truncated'] and len(rows[0]['observation_excerpt'])==450
    ar.save(r);full=ah.read(rows[0]['full_observation']['arguments'])
    assert '完整结尾' in full['text']
    video.write_bytes(b'changed export file')
    assert not review.observations(r,p,e)


def test_observation_context_is_bounded_and_revision_changes_invalidate_it(project,tmp_path):
    p=project;r=run(p);e,_=frame_setup(p,tmp_path)
    for i in range(16):remember_frame(r,p,e,i/30)
    rows=review.observations(r,p,e)
    assert len(rows)==12 and rows[0]['seconds']==4/30 and rows[-1]['seconds']==15/30
    p['revision']+=1
    assert not review.observations(r,p,e)


def test_export_resume_sends_current_review_checkpoint_before_model(project,monkeypatch):
    from test_agent_runner import wait,response
    monkeypatch.setattr(ar,'request_model',lambda *a:(response('project_read',{'project_id':project['id']}),{}))
    r=wait(ar.start(project['id'],{'instruction':'检查完整导出','scope':'full','completion_target':'export','request_limit':1},None)['id'])
    assert r['status']=='budget';seen=[]
    def model(config,messages,tools,vision):
        facts=[json.loads(m['content']) for m in messages if m['role']=='user' and m['content'].startswith('{')]
        state=next(x['actual_state']['finishing_review'] for x in facts if x.get('kind')=='local_checkpoint')
        assert state['current_checks']['revision']==project['revision']
        assert not state['current_checks']['complete']
        seen.append(state);raise ValueError('stop after proving resume context')
    monkeypatch.setattr(ar,'request_model',model)
    current=wait(ar.resume(r['id'],{'additional_requests':1},None)['id'])
    assert len(seen)==1 and current['requests']==2
    assert core.get_project(project['id'])==project


def test_pending_batch_keeps_exact_current_candidates_with_update_bindings():
    rows=[{'id':str(i),'status':'unreviewed','check':'verification_issues',
           'candidate':{'expected_text':'带','recognized_text':'戴','start':i,'end':i+1}} for i in range(9)]
    data={'revision':4,'review_revision':8,'snapshot':'current','items':rows}
    batch=review.pending_batch({'id':'p'},data)
    assert batch['items']==rows[:5] and batch['remaining']==4
    assert (batch['revision'],batch['review_revision'],batch['snapshot'])==(4,8,'current')
    rows[0]['status']='deferred'
    assert review.pending_batch({'id':'p'},data)['items']==rows[1:6]


def test_oversized_pending_candidate_is_not_silently_truncated():
    row={'id':'large','status':'needs_recheck','candidate':{'text':'资料'*10000}}
    data={'revision':1,'review_revision':2,'snapshot':'bound','items':[row]}
    batch=review.pending_batch({'id':'p'},data)
    assert batch['items']==[] and batch['remaining']==1
    assert batch['full_batch_read']['arguments']=={'project_id':'p','status':'actionable','offset':0,'limit':5}
    assert data['items'][0]==row
