"""Real candidate/refinement loop plus explicit evidence and stale-result guards."""
import copy
import json
import pytest
from backend import core, agent_api, agent_runner as ar, agent_finish_checks as fc
from backend import diagnostic_review as dr, delivery
from backend.agent_continuation import nudge
from test_agent_runner import project, response, wait, start


def caption_issue(p):
    p['script'] = '测试 X Clip 的外观。'
    p['captions'] = [{'start': 0, 'end': 2, 'text': '测试 X Cllp 的外观'}]
    p['audio_mode'] = 'mixed'
    core.save_project(p)
    return dr.read({'project_id': p['id']})


def args(p, page, status='needs_fix', items=None):
    item = page['items'][0]
    return {'project_id': p['id'], 'expected_revision': p['revision'],
            'expected_review_revision': page['review_revision'], 'snapshot': page['snapshot'],
            'items': items or [{'id': item['id'], 'status': status,
                'note': '此处型号拼写与文稿不一致，需要核对后修正。',
                'evidence': '当前字幕 X Cllp，文稿中对应型号是 X Clip。'}]}


def test_real_caption_fix_disappears_only_after_actual_edit(project):
    p=project;page=caption_issue(p);before=core.get_project(p['id'])
    assert page['summary']['actionable'] and not page['summary']['quality_accepted']
    result=agent_api.execute('diagnostic_update',args(p,page),None)
    assert result['summary']['counts']['needs_fix']==1
    assert core.get_project(p['id'])==before
    agent_api.execute('captions_refine',{'project_id':p['id'],'expected_revision':0,
        'reflow':False,'dry_run':False,'replacements':[{'index':0,
        'expected_text':p['captions'][0]['text'],'text':'测试 X Clip 的外观'}]},None)
    after=dr.read({'project_id':p['id']})
    history=dr.read({'project_id':p['id'],'section':'history'})
    assert after['summary']['actionable']==0
    assert history['items'][0]['status']=='no_longer_detected'
    assert not after['summary']['quality_accepted']
    assert core.get_project(p['id'])['scenes']==before['scenes']


def test_metadata_only_atomic_batch_and_duplicate_noop(project):
    p=project;page=caption_issue(p);valid=args(p,page)
    broken=copy.deepcopy(valid);broken['items'].append({**valid['items'][0],'id':'unknown'})
    with pytest.raises(ValueError,match='候选'):dr.update(broken)
    assert dr.state(p['id'])['revision']==0
    saved=dr.update(valid)
    assert saved['recorded']==1
    fresh=dr.read({'project_id':p['id']})
    duplicate=dr.update(args(p,fresh))
    assert duplicate['recorded']==0 and duplicate['review_revision']==1
    assert len(dr.state(p['id'])['records'])==1
    with pytest.raises(ValueError,match='记录已变化'):dr.update(valid)


def test_stale_snapshot_and_stale_disposition_require_recheck(project):
    p=project;page=caption_issue(p);dr.update(args(p,page,'deferred'))
    old=dr.read({'project_id':p['id']})
    # A script edit can keep the same candidate but invalidate its context.
    p['script']+='\n还需要比较两个产品的其他参数。'
    p['revision']+=1;core.save_project(p)
    stale=args(p,old)
    with pytest.raises(ValueError,match='依据已变化'):dr.update(stale)
    current=dr.read({'project_id':p['id']})
    assert current['items'][0]['status']=='needs_recheck'
    assert current['items'][0]['decision_current'] is False


def test_removed_check_is_not_a_silent_repair(project):
    p=project;page=caption_issue(p);dr.update(args(p,page))
    p['script']='';p['revision']+=1;core.save_project(p)
    report=dr.read({'project_id':p['id'],'section':'history'})
    assert report['items'][0]['status']=='awaiting_check'
    assert report['summary']['unresolved']==1
    assert not report['summary']['triage_complete']


def test_reading_all_candidates_cannot_end_without_dispositions(project):
    p=project;page=caption_issue(p);run={'scope':'full','completion_target':'export','request_limit':None}
    fc.remember(run,'diagnostic_read',{},page,p)
    sound=agent_api.execute('sound_read',{'project_id':p['id'],'section':'coverage'},None)
    fc.remember(run,'sound_read',{'section':'coverage'},sound,p)
    run['finish_checks']=fc.report(run,p,{})
    assert run['finish_checks']['complete']
    workflow={'stage':'exported','next_steps':[]}
    assert 'diagnostic_read' in nudge(run,p,workflow)['content']
    dr.update(args(p,page,'deferred'))
    run['finish_checks']=fc.report(run,p,{})
    assert nudge(run,p,workflow) is None
    assert run['finish_checks']['dispositions']['unresolved']==1
    assert not run['finish_checks']['dispositions']['quality_accepted']


def test_repeating_needs_fix_does_not_reset_stall_guard(project):
    p=project;page=caption_issue(p);dr.update(args(p,page))
    run={'scope':'full','completion_target':'export','request_limit':None,'finish_checks':fc.report({},p,{})}
    workflow={'stage':'exported','next_steps':[]}
    assert nudge(run,p,workflow) and nudge(run,p,workflow)
    dr.update(args(p,dr.read({'project_id':p['id']})))
    run['finish_checks']=fc.report({},p,{})
    assert nudge(run,p,workflow) is None


def mock_group(monkeypatch,key='verification_issues',row=None):
    row=row or {'kind':'asr_repeat_candidate','start':.5,'end':1,'text':'但但是'}
    groups=[{'key':key,'label':'核对候选','binding':'bound','ids':[fc.digest(row)],
             'rows':[row],'ready':True,'tool':'narration_read','args':{}}]
    monkeypatch.setattr(dr,'current_groups',lambda p:copy.deepcopy(groups))
    return groups


def test_audio_cannot_be_dismissed_or_marked_fixed(project,monkeypatch):
    mock_group(monkeypatch)
    page=dr.read({'project_id':project['id']})
    with pytest.raises(ValueError,match='不能仅凭文字'):dr.update(args(project,page,'not_an_error'))
    with pytest.raises(ValueError,match='不支持手写'):dr.update(args(project,page,'fixed'))
    result=dr.update(args(project,page,'deferred'))
    assert result['summary']['deferred']==1
    # Replacement ASR with identical text is still new evidence.
    groups=dr.current_groups(project);groups[0]['binding']='new-asr'
    monkeypatch.setattr(dr,'current_groups',lambda p:groups)
    assert dr.read({'project_id':project['id']})['items'][0]['status']=='needs_recheck'


def test_caption_wording_outside_edit_scope_is_not_an_error_dismissal(project,monkeypatch):
    mock_group(monkeypatch,'content',{'kind':'caption_text_candidate','text':'带它进地铁','script_text':'戴着它进地铁'})
    page=dr.read({'project_id':project['id']});request=args(project,page,'not_an_error')
    request['items'][0].update(note='不涉及型号名，本轮不修改。',evidence='当前字幕和文稿型号一致，仅中文措辞不同。')
    with pytest.raises(ValueError,match='不修改或超出本轮范围'):dr.update(request)
    assert dr.state(project['id'])['records']==[]
    request['items'][0]['status']='deferred'
    assert dr.update(request)['summary']['deferred']==1


def test_legacy_wording_dismissal_reopens_without_rewriting_history(project,monkeypatch):
    mock_group(monkeypatch,'content',{'kind':'caption_text_candidate','text':'加持力','script_text':'夹持力'})
    page=dr.read({'project_id':project['id']});dr.update(args(project,page,'deferred'))
    old=dr.state(project['id']);old['records'][0]['status']='not_an_error'
    core.write_json(dr.path(project['id']),old)
    current=dr.read({'project_id':project['id']})
    item=current['items'][0]
    assert item['status']=='needs_recheck' and not item['decision_current']
    assert '核对原音' in item['recheck_reason']
    assert current['summary']['unresolved']==1 and not current['summary']['triage_complete']
    assert dr.state(project['id'])==old
    result=dr.update(args(project,current,'deferred'))
    assert result['summary']['deferred']==1 and result['summary']['triage_complete']
    assert not result['summary']['quality_accepted']


def test_scan_requires_current_before_middle_after_frames(project,monkeypatch,tmp_path):
    row={'kind':'flash','start':1,'end':1+1/30}
    mock_group(monkeypatch,'export_scan',row)
    p=project;video=tmp_path/'export.mp4';video.write_bytes(b'fixture')
    p['exports']=[{'id':'export','kind':'完整成片','revision':0,'path':str(video)}];core.save_project(p)
    page=dr.read({'project_id':p['id']});request=args(p,page,'not_an_error')
    required=page['items'][0]['required_frame_seconds']
    from backend.production import stamp
    proofs=[{'id':str(i),'kind':'frame','start':t,'end':t,'export_id':'export',
             'export_revision':0,'stamp':stamp(video)} for i,t in enumerate(required)]
    monkeypatch.setattr(delivery,'state',lambda pid:{'evidence':proofs})
    request['items'][0]['evidence_ids']=['1']
    with pytest.raises(ValueError,match='前、中、后'):dr.update(request)
    request['items'][0]['evidence_ids']=['0','1','2']
    assert dr.update(request)['summary']['counts']['not_an_error']==1
    proofs[0]['stamp']={}
    with pytest.raises(ValueError,match='前、中、后'):dr.validate_evidence(p,page['items'][0],request['items'][0])


def test_internal_agent_cannot_claim_unobserved_visual_evidence(project,monkeypatch):
    mock_group(monkeypatch,'export_scan',{'kind':'flash','start':1,'end':1.0333})
    page=dr.read({'project_id':project['id']});request=args(project,page,'not_an_error')
    request['items'][0]['evidence_ids']=['not-observed']
    run={'project_id':project['id'],'scope':'full'}
    with pytest.raises(ValueError,match='实际解读'):ar.policy(run,'diagnostic_update',request)
    for scope in ('inspect','audio','labels','color'):
        with pytest.raises(ValueError,match='不允许'):ar.policy({**run,'scope':scope},'diagnostic_update',request)


def test_multigroup_queue_archive_needs_complete_delivery(project):
    p=project;caption_issue(p);p['audio_mode']='narration';core.save_project(p)
    page=dr.read({'project_id':p['id']});assert {x['check'] for x in page['items']}=={'content','music'}
    page['padding']='x'*30000
    run={'id':'test'};fc.remember(run,'diagnostic_read',{},page,p,step=7)
    assert not run.get('diagnostic_reads')
    data=core.dump(page)
    fc.remember(run,'agent_history_read',{'section':'result','step':7,'char_offset':10000},
        {'run_id':'test','text':data[10000:],'total_chars':len(data)},p)
    assert set(run['diagnostic_reads'])=={'content','music'}


def test_deferred_diagnostic_blocks_real_export_delivery(project,tmp_path,monkeypatch):
    p=project;phase=0
    def model(*_):
        nonlocal phase
        phase+=1
        if phase==1:return response('run_job',{'project_id':p['id'],'kind':'render'}),{}
        return {'content':'实际导出已创建，未做听审。'},{}
    monkeypatch.setattr(ar,'request_model',model)
    wait(start(p,scope='full',request_limit=2)['id'])
    p=core.get_project(p['id']);page=dr.read({'project_id':p['id']})
    assert page['items'][0]['check']=='music'
    request=args(p,page,'deferred')
    request['items'][0].update(note='这段配乐是否需要留白尚需核对。',evidence='当前两秒没有配乐，尚没有有意留白的明确依据。')
    dr.update(request)
    e=p['exports'][-1]
    check=delivery.check({'project_id':p['id'],'export_id':e['id']})
    assert check['file_verified'] and not check['can_copy']
    assert check['diagnostic_dispositions']['deferred']==1
    assert any('问题处理队列' in x for x in check['blockers'])


def test_switching_to_unknown_mix_does_not_clear_old_gap(project):
    p=project;page=dr.read({'project_id':p['id']})
    assert page['items'][0]['check']=='music'
    dr.update(args(p,page))
    p['audio_mode']='mixed';p['revision']+=1;core.save_project(p)
    data=dr.read({'project_id':p['id'],'section':'history'})
    assert data['summary']['checks_unavailable']==1
    assert data['summary']['awaiting_check']==1
    assert data['items'][0]['status']=='awaiting_check'


def test_visual_disposition_expires_for_new_same_revision_export(project,monkeypatch,tmp_path):
    mock_group(monkeypatch,'content',{'kind':'shot_product_candidate','start':0,'end':1,'text':'产品画面疑似不符'})
    p=project;video=tmp_path/'export.mp4';video.write_bytes(b'video')
    p['exports']=[{'id':'old','kind':'完整成片','revision':0,'path':str(video)}];core.save_project(p)
    page=dr.read({'project_id':p['id']});dr.update(args(p,page,'deferred'))
    p['exports'].append({**p['exports'][0],'id':'new'});core.save_project(p)
    data=dr.read({'project_id':p['id']})
    assert data['items'][0]['status']=='needs_recheck' and data['snapshot']!=page['snapshot']


def test_scripted_internal_agent_repairs_then_reports_unresolved_music(project,monkeypatch):
    """Scripted responses test orchestration, never actual model competence."""
    p=project;caption_issue(p);p['audio_mode']='narration';core.save_project(p)
    phase=0
    def model(config,messages,tools,vision):
        nonlocal phase
        phase+=1
        q=core.get_project(p['id']);pid={'project_id':p['id']}
        if phase==1:return response('diagnostic_read',pid),{}
        if phase in (2,6):
            page=json.loads(messages[-1]['content'])
            check='content' if phase==2 else 'music'
            target=next(x for x in page['items'] if x['check']==check)
            request=args(q,{**page,'items':[target]},'needs_fix' if phase==2 else 'deferred')
            if phase==6:
                request['items'][0].update(note='本轮仅返修型号字幕，配乐留白需另行确认。',evidence='当前两秒片段没有配乐，本轮没有指定应添加的音乐素材。')
            return response('diagnostic_update',request),{}
        if phase==3:return response('captions_refine',{**pid,'expected_revision':q['revision'],
            'reflow':False,'dry_run':False,'replacements':[{'index':0,'expected_text':q['captions'][0]['text'],
            'text':'测试 X Clip 的外观'}]}),{}
        if phase==4:return response('run_job',{**pid,'kind':'render'}),{}
        if phase==5:return response('diagnostic_read',pid),{}
        if phase==7:return response('content_audit',{**pid,'section':'issues'}),{}
        if phase==8:return response('export_scan_read',{**pid,'export_id':q['exports'][-1]['id']}),{}
        return {'content':'当前字幕已修改并导出，配乐留白仍待确认，未完成听审。'},{}
    monkeypatch.setattr(ar,'request_model',model)
    r=wait(start(p,scope='full',completion_target='export',request_limit=12)['id'])
    assert r['status']=='review' and phase==9,r['message']
    q=core.get_project(p['id']);assert q['captions'][0]['text']=='测试 X Clip 的外观'
    assert q['scenes']==p['scenes']
    assert r['finish_checks']['complete']
    assert r['finish_checks']['dispositions']['deferred']==1
    assert not r['workflow']['delivery_check']['can_copy']
    assert r['workflow']['delivery_check']['file_verified']
    assert '未解决' in r['message']
