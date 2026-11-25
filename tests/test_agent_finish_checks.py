import copy
import pytest
from backend import agent_finish_checks as fc, core, content_audit, sound_tools
from backend.agent_continuation import nudge
from test_agent_runner import project


def read(run, p, name, args, result):
    fc.remember(run, name, args, result, p)


def test_summary_and_filtered_pages_do_not_hide_unread_candidates(project):
    p=project
    p['script']='测试 X Clip 的外观。\n测试 X Clip 的声音。'
    p['captions']=[{'start':0,'end':1,'text':'测试 X Cllp 的外观'},{'start':1,'end':2,'text':'测试 X Cllp 的声音'}]
    core.save_project(p)
    run={}
    args={'project_id':p['id'],'section':'summary'}
    read(run,p,'content_audit',args,content_audit.read(args))
    report=fc.report(run,p,{})
    task=next(x for x in report['tasks'] if x['key']=='content')
    assert task['total']>=2 and task['read']==0 and not task['complete']
    args={'project_id':p['id'],'section':'issues','limit':1}
    read(run,p,'content_audit',args,content_audit.read(args))
    task=next(x for x in fc.report(run,p,{})['tasks'] if x['key']=='content')
    assert task['read']==1 and not task['complete']
    assert task['next']['arguments']['offset']==1
    args['limit']=100
    read(run,p,'content_audit',args,content_audit.read(args))
    task=next(x for x in fc.report(run,p,{})['tasks'] if x['key']=='content')
    assert task['complete']
    p['captions'][0]['text']='测试 X Clllp 的外观'
    core.save_project(p)
    task=next(x for x in fc.report(run,p,{})['tasks'] if x['key']=='content')
    assert not task['complete'] and task['read']==0


def test_empty_music_check_must_actually_be_read_and_does_not_force_music(project):
    p=project
    p['audio_mode']='mixed'
    core.save_project(p)
    run={}
    task=fc.report(run,p,{})['tasks'][0]
    assert task['key']=='music' and task['total']==0 and not task['complete']
    args={'project_id':p['id'],'section':'coverage'}
    read(run,p,'sound_read',args,sound_tools.read(args))
    assert fc.report(run,p,{})['complete']
    # Preparing/exporting changes revision without changing this check's inputs.
    p['revision']+=1
    assert fc.report(run,p,{})['complete']
    p['music_db']-=1
    assert not fc.report(run,p,{})['complete']


def test_archived_and_failed_results_are_not_claimed_as_delivered(project):
    p=project;run={};args={'project_id':p['id'],'section':'coverage'}
    result=sound_tools.read(args)
    read(run,p,'sound_read',args,{**result,'details':'x'*20000})
    read(run,p,'sound_read',args,{'error':'failed'})
    assert not run.get('diagnostic_reads')
    read(run,p,'sound_read',args,result)
    assert fc.report(run,p,{})['complete']


def test_draft_audit_and_alignment_do_not_count_as_final_timeline_check(project):
    for args in ({'basis':'draft'},{'section':'alignment'}):
        run={}
        read(run,project,'content_audit',args,{'signature':'test','items':[]})
        assert not run


def test_exported_run_continues_for_unread_pages_but_not_for_listening(project):
    project['audio_mode']='mixed'
    core.save_project(project)
    run={'scope':'full','completion_target':'export','request_limit':None}
    run['finish_checks']=fc.report(run,project,{})
    workflow={'stage':'technically_checked','next_steps':['实际声音仍需回听']}
    message=nudge(run,project,workflow)
    assert message and 'sound_read' in message['content']
    args={'project_id':project['id'],'section':'coverage'}
    read(run,project,'sound_read',args,sound_tools.read(args))
    run['finish_checks']=fc.report(run,project,{})
    assert run['finish_checks']['complete']
    assert nudge(run,project,workflow) is None
    assert run['finish_checks']['full_audio_review'] is False


def test_read_progress_resets_stall_but_repeat_page_does_not(project):
    run={'scope':'full','completion_target':'export','request_limit':None,
         'finish_checks':{'revision':project['revision'],'pending':[{'tool':'content_audit'}],
                          'tasks':[{'key':'content','complete':False,'read':0}]}}
    workflow={'stage':'exported','next_steps':[]}
    assert nudge(run,project,workflow)
    assert nudge(run,project,workflow)
    assert nudge(run,project,workflow) is None
    run['finish_checks']['tasks'][0]['read']=1
    assert nudge(run,project,workflow)
    assert not run.get('continuation_stalled')


def test_stale_or_wrong_export_scan_cannot_satisfy_check(project):
    run={}
    read(run,project,'export_scan_read',{'export_id':'old'},
         {'file_current':True,'project_current':False,'sha256':'old','items':[]})
    assert not run
    read(run,project,'export_scan_read',{'export_id':'old'},
         {'file_current':True,'project_current':True,'sha256':'old','version':'v1','items':[]})
    assert run['diagnostic_reads']['export_scan']['binding']!=fc.digest(['new','new','v1'])


def test_receipt_internal_ids_are_not_exposed_in_public_run():
    from backend.agent_runner import public
    assert public({'id':'x','diagnostic_reads':{'content':{'seen':['abc']}}})=={'id':'x'}


def test_archived_result_requires_every_character_and_keeps_original_binding(project):
    from backend import agent_history
    p=project;run={'id':'run'};args={'project_id':p['id'],'section':'coverage'}
    result={**sound_tools.read(args),'details':'x'*30000}
    fc.remember(run,'sound_read',args,result,p,step=3)
    assert not fc.report(run,p,{})['complete']
    task=fc.report(run,p,{})['tasks'][0]
    assert task['next']['arguments']['char_offset']==10000
    text=core.dump(agent_history.redact(result))
    def chunk(lo,hi):
        fc.remember(run,'agent_history_read',{'section':'result','step':3,'char_offset':lo},
            {'run_id':'run','text':text[lo:hi],'total_chars':len(text)},p)
    chunk(20000,len(text))
    assert not fc.report(run,p,{})['complete']
    chunk(10000,20000)
    assert fc.report(run,p,{})['complete']
    assert not run['diagnostic_archives']
    # Reading the tail of an old result after an edit cannot review the new edit.
    fc.remember(run,'sound_read',args,result,p,step=3)
    p=copy.deepcopy(p);p['music_db']-=2
    chunk(10000,len(text))
    assert not fc.report(run,p,{})['complete']


def test_current_narration_differences_and_gaps_are_separate(monkeypatch,project,tmp_path):
    from backend import narration_verification as nv, narration_coverage as nc
    p=project;p['voice_compilation']={'id':'compiled'}
    data={'issues':[{'kind':'asr_repeat_candidate','start':1,'text':'重复'}]}
    path=tmp_path/'recognition.json';core.write_json(path,data)
    monkeypatch.setattr(nv,'destination',lambda p:path)
    status={'current':True,'binding':{'compiled_id':'compiled'},'created':'one'}
    monkeypatch.setattr(nv,'read',lambda a:status)
    monkeypatch.setattr(nc,'candidates',lambda p,r:[{'kind':'gap','line_number':5}])
    run={}
    for section,rows in [('verification_issues',data['issues']),('verification_gaps',[{'kind':'gap','line_number':5}])]:
        fc.remember(run,'narration_read',{'section':section},{'current':True,'items':rows},p)
    tasks={x['key']:x for x in fc.report(run,p,{})['tasks']}
    assert tasks['verification_issues']['complete'] and tasks['verification_gaps']['complete']
    status['binding']={'compiled_id':'changed'}
    tasks={x['key']:x for x in fc.report(run,p,{})['tasks']}
    assert not tasks['verification_issues']['complete'] and not tasks['verification_gaps']['complete']
    status['current']=False
    assert any(t['key']=='narration_verify' for t in fc.report(run,p,{})['tasks'])


@pytest.mark.parametrize('ending',['provider_error','budget'])
def test_interrupted_after_edit_reports_current_unread_checks(project,monkeypatch,ending):
    from backend import agent_runner as ar
    from test_agent_runner import start,wait,response
    p=project;p['script']='先看 X Clip'
    p['captions'][0]['text']='先看 X Cllp';core.save_project(p)
    replies=[response('workflow_read',{'project_id':p['id']},'before'),
        response('captions_refine',{'project_id':p['id'],'expected_revision':0,
            'reflow':False,'dry_run':False,'replacements':[
                {'index':0,'expected_text':'先看 X Cllp','text':'先看 X Clip'}]},'edit')]
    def model(*args):
        if replies:return replies.pop(0),{}
        raise ValueError('模型服务返回 402：Token Plan 用量上限')
    monkeypatch.setattr(ar,'request_model',model)
    run=wait(start(p,scope='full',completion_target='export',
        request_limit=2 if ending=='budget' else None)['id'])
    current=core.get_project(p['id'])
    assert run['status']==('budget' if ending=='budget' else 'error')
    assert current['revision']==run['final_revision']==1
    assert current['captions'][0]['text']=='先看 X Clip'
    assert run['finish_checks']['revision']==1
    assert run['finish_checks']==fc.report(run,current,run['workflow'])
    assert not run['finish_checks']['complete']
    assert not run['finish_checks']['full_audio_review']
    assert run['requests']==(2 if ending=='budget' else 3)
