import copy,json
from pathlib import Path
import pytest
from backend import core,agent_api,agent_runner as ar,agent_progress as ap,project_handoff as handoff,delivery

@pytest.fixture
def p(tmp_path,monkeypatch):
    core.init();monkeypatch.setattr(core,'api_key',lambda:'')
    src=tmp_path/'sample.png';src.write_bytes(b'real-source-fingerprint')
    return core.create_project('handoff-test',assets=[{'id':'a1','kind':'image','name':'sample','path':str(src)}])

def call(p,**args):return agent_api.execute('project_handoff',{'project_id':p['id'],**args},None)

def note(p,key='n1',status='decided'):
    return ap.record(dict(project_id=p['id'],expected_revision=p['revision'],key=key,phase='storyboard',status=status,
                         decision='已经核对该产品，尚未听审',basis='实际抽帧记录',asset_ids=['a1']))

def run(p,**extra):
    r={'id':core.uid(),'project_id':p['id'],'created':core.now(),'status':'review','scope':'labels','requests':24,
       'request_limit':None,'requirements':[{'index':0,'text':'只修改标识','source':'user','created':core.now()}],
       'requirements_pending':[0],'messages':[],'events':[],**extra}
    ar.save(r);return r

def test_new_project_is_navigable_and_no_auto_acceptance(p):
    r=call(p)
    assert r['revision']==p['revision'] and r['stage']=='editing'
    assert r['latest_run'] is None and not r['review']['full_audio_review']
    assert not r['review']['technical_copy_allowed'] and r['next_actions']
    assert not r['mutation_busy']

def test_valid_decisions_preserved_and_read_does_not_mutate(p):
    note(p);before=core.get_project(p['id']);state=copy.deepcopy(ap.state(p['id']));review=delivery.state(p['id'])
    r=call(p)
    assert r['decisions']['counts']=={'pending':0,'stale':0,'preserved':1}
    assert r['decisions']['preserved'][0]['read']['tool']=='progress_read'
    assert core.get_project(p['id'])==before and ap.state(p['id'])==state and delivery.state(p['id'])==review

def test_take_count_uses_committed_voice_not_draft_or_legacy(p,monkeypatch):
    current=core.get_project(p['id'])
    current.update(voice_takes=[{'take_id':'kept-1'},{'take_id':'kept-2'}],
                   takes=[{'take_id':'legacy'}],narration_draft={'id':'uncommitted','ready_to_compile':False,'takes':[{}, {}, {}]})
    original=core.get_project
    monkeypatch.setattr(core,'get_project',lambda pid:copy.deepcopy(current) if pid==p['id'] else original(pid))
    out=call(p)
    assert out['counts']['takes']==2
    assert len(current['narration_draft']['takes'])==3

def test_source_change_invalidates_decision(p):
    note(p);Path(p['assets'][0]['path']).write_bytes(b'changed-source')
    r=call(p);assert r['decisions']['counts']['stale']==1
    assert r['decisions']['pending'][0]['state']=='stale'
    assert call(p,section='decisions',state='preserved')['total']==0

def test_unbound_plans_and_review_needed_are_not_completed(p):
    note(p,status='needs_review')
    ap.record(dict(project_id=p['id'],expected_revision=0,key='plan',phase='export',status='planned',decision='下一步检查',basis='计划'))
    assert call(p)['decisions']['counts']=={'pending':2,'stale':0,'preserved':0}

def test_decisions_page_and_omission_counts(p):
    for i in range(15):note(p,key=f'n{i}',status='needs_review')
    r=call(p);assert len(r['decisions']['pending'])==4 and r['decisions']['pending_more']
    r=call(p,section='decisions',limit=12)
    assert r['total']==15 and r['next_offset']==12
    last=call(p,section='decisions',offset=12,limit=12)
    assert len(last['items'])==3 and last['next_offset'] is None

def test_requirements_redact_before_truncate_no_ack_or_resume(p,monkeypatch):
    key='private-api-key-which-must-not-appear'
    r=run(p,requirements=[{'index':0,'text':'x'*590+key+'继续'*20,'source':'user'}]);before=ar.read(r['id'])
    monkeypatch.setattr(core,'api_key',lambda:key)
    out=call(p,section='requirements',limit=1)
    assert out['items'][0]['excerpt']['truncated'] and key[:10] not in json.dumps(out)
    assert out['items'][0]['read']['arguments']['run_id']==r['id']
    summary=call(p);assert summary['latest_run']['request_limit'] is None
    assert summary['latest_run']['scope']=='labels' and '新' in summary['scope']
    assert ar.read(r['id'])==before

def test_latest_requirements_not_model_completion(p):
    run(p,requirements=[{'index':0,'text':'第一条','source':'user'},{'index':1,'text':'保持原配乐','source':'user'}],message='全片已经完美交付')
    r=call(p)
    assert r['latest_run']['latest_requirement']['text']=='保持原配乐'
    assert r['stage']=='editing' and '完美交付' not in json.dumps(r,ensure_ascii=False)
    page=call(p,section='requirements',offset=1,limit=1)
    assert page['items'][0]['index']==1 and page['next_offset'] is None

def test_copied_stage_does_not_hide_review_or_pending_decisions(p,monkeypatch):
    note(p,status='needs_review')
    wf=delivery.workflow_read({'project_id':p['id']})
    wf.update(stage='copied',delivery_check={'can_copy':True,'review_warnings':[{'text':'听审'}]},deliveries=[{'path':'output.mp4'}])
    monkeypatch.setattr(delivery,'workflow_read',lambda args:wf)
    r=call(p)
    assert r['review']['technical_copy_allowed'] and r['decisions']['counts']['pending']==1
    assert not r['review']['full_visual_review'] and not r['review']['full_audio_review']
    assert r['review']['warning_count']==1

def test_active_run_and_job_are_visible_no_mutation(p):
    owner=run(p)['id'];core.AGENT_PROJECTS[p['id']]=owner
    try:
        with core.connect() as db:db.execute("INSERT INTO jobs(id,project_id,kind,status,progress,created) VALUES (?,?,?,?,?,?)",('handoff-job',p['id'],'render','running',.2,core.now()))
        r=call(p)
        assert r['mutation_busy'] and r['active_run_id']==owner and r['active_jobs'][0]['id']=='handoff-job'
        with core.connect() as db:assert db.execute("SELECT status FROM jobs WHERE id='handoff-job'").fetchone()[0]=='running'
    finally:
        core.AGENT_PROJECTS.pop(p['id'])
        with core.connect() as db:db.execute("DELETE FROM jobs WHERE id='handoff-job'")

def test_schema_and_scope(p):
    with pytest.raises(ValueError):call(p,limit=100)
    with pytest.raises(ValueError):call(p,section='unknown')
    with pytest.raises(ValueError):call(p,run_id='foreign')
    ar.policy({'project_id':p['id'],'scope':'inspect'},'project_handoff',{'project_id':p['id']})
    with pytest.raises(ValueError):ar.policy({'project_id':'other','scope':'full'},'project_handoff',{'project_id':p['id']})

def test_issue_summary_has_exact_export_clock_and_full_read_pointer(p,monkeypatch):
    wf=delivery.workflow_read({'project_id':p['id']})
    wf['open_issues']=[{'id':str(i),'category':'audio','state':'needs_recheck','export_id':'old','start':526.,'end':529.74,'note':'音频待回听'} for i in range(7)]
    monkeypatch.setattr(delivery,'workflow_read',lambda args:wf)
    r=call(p)['review']
    assert r['open_issue_count']==7 and len(r['issues'])==5 and r['issues_more']
    assert r['issues'][0]['start']==526 and r['issues'][0]['export_id']=='old'
    assert r['read_issues']['arguments']['section']=='issues'


def test_resumed_older_active_task_has_priority_over_newer_history(p):
    older=run(p,created='2026-11-13 09:00:00',requirements=[{'index':0,'text':'正在执行的新反馈','source':'user'}])
    run(p,created='2026-11-14 10:00:00',requirements=[{'index':0,'text':'另一个历史任务','source':'user'}])
    core.AGENT_PROJECTS[p['id']]=older['id']
    try:
        r=call(p)
        assert r['latest_run']['id']==older['id']
        assert r['latest_run']['latest_requirement']['text']=='正在执行的新反馈'
    finally:core.AGENT_PROJECTS.pop(p['id'])
