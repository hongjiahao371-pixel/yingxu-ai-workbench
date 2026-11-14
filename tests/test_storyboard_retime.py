import copy
import json
from pathlib import Path
import pytest
import threading
from PIL import Image
from backend import core, storyboard as sb, storyboard_retime as rt, agent_api, agent_runner


@pytest.fixture
def project(tmp_path):
    assets=[]
    for key in 'abcd':
        path=tmp_path/(key+'.png');Image.new('RGB',(320,180),'grey').save(path)
        assets.append({'id':key,'path':str(path),'name':key,'kind':'image',
                       'duration':0,'fingerprint':core.fingerprint(path)})
    p=core.create_project('retime isolated test',assets=assets)
    mapping=[{'take_id':k,'source_start':i*10.,'source_end':i*10.+3,
              'start':i*3.,'end':i*3.+3} for i,k in enumerate('abcd')]
    p.update(voice_duration=12,voice_compilation={'id':'old','source_fingerprint':'same-original','mapping':mapping},
             captions=[{'start':i*3.,'end':i*3.+3,'text':'台词'+k} for i,k in enumerate('abcd')])
    core.save_project(p)
    sb.save_plan({'project_id':p['id'],'expected_revision':0,
                 'assignments':[{'unit_id':u['id'],'asset_id':k,'source_in':0,'reason':'已观察的对应画面'}
                                for u,k in zip(sb.units(p),'abcd')]})
    return core.get_project(p['id'])


def recompile(old, indices=(0,2,3), edited_text=None):
    q=copy.deepcopy(old);q['scenes']=[];mapping=[];captions=[]
    for i,index in enumerate(indices):
        take=copy.deepcopy(old['voice_compilation']['mapping'][index])
        take.update(start=i*3.,end=i*3.+3);mapping.append(take)
        cap=copy.deepcopy(old['captions'][index]);cap.update(start=i*3.,end=i*3.+3)
        if edited_text and index in edited_text:cap['text']=edited_text[index]
        captions.append(cap)
    q.update(voice_duration=len(indices)*3,captions=captions,
             voice_compilation={'id':'new','source_fingerprint':'same-original','mapping':mapping})
    core.commit_change(old,q,'重新编译测试口播')
    return core.get_project(q['id'])


def call(p, revision=1, **kw):
    return rt.retime({'project_id':p['id'],'expected_revision':p['revision'],
                      'source_revision':revision,**kw})


def test_dry_run_then_save_matches_original_audio_not_shifted_row_numbers(project):
    p=recompile(project)
    before=copy.deepcopy(p)
    r=call(p)
    assert r['dry_run'] and r['retained']==3 and r['missing_count']==0
    assert [x['old_unit_id'] for x in r['matches']]==['u0001','u0003','u0004']
    assert core.get_project(p['id'])==before
    r=call(p,dry_run=False);q=core.get_project(p['id'])
    assert r['revision']==3 and not q['scenes']
    assert [a['asset_id'] for a in q['storyboard']['assignments'].values()]==list('acd')
    for key in ('voice_compilation','captions','listening','assets','voice_duration'):
        assert q.get(key)==before.get(key)
    assert sb.read({'project_id':p['id']})['can_apply']


def test_changed_text_or_source_interval_remains_unassigned(project):
    p=recompile(project,edited_text={2:'新论点不能静默配旧画面'})
    p['voice_compilation']['mapping'][2]['source_start']+=.2;core.save_project(p)
    r=call(p,dry_run=False)
    assert r['retained']==1 and r['missing_count']==2
    assert not r['can_apply']
    assert list(core.get_project(p['id'])['storyboard']['assignments'])==['u0001']


def test_missing_original_identity_and_foreign_version_are_rejected(project):
    p=recompile(project);before=copy.deepcopy(p)
    with pytest.raises(ValueError,match='唯一存在'):call(p,999)
    assert core.get_project(p['id'])==before
    version=p['versions'][-1]
    f=core.project_dir(p['id'])/'versions'/(version['id']+'.json')
    saved=json.loads(f.read_text('utf8'));saved['id']='other-project';core.write_json(f,saved)
    with pytest.raises(ValueError,match='不属于'):call(p)


@pytest.mark.parametrize('change',['fingerprint','fps','estimated','production','scenes'])
def test_incompatible_state_fails_without_mutation(project,change):
    p=recompile(project)
    if change=='fingerprint':p['voice_compilation']['source_fingerprint']='changed-raw-audio'
    elif change=='fps':p['fps']=24
    elif change=='estimated':p['timing_estimated']=True
    elif change=='production':p['production']={'plan':{}}
    else:p['scenes']=[{'id':'new-work'}]
    core.save_project(p);before=copy.deepcopy(p)
    with pytest.raises(ValueError):call(p,dry_run=False)
    assert core.get_project(p['id'])==before


def test_changed_or_excluded_visual_source_is_not_reused(project):
    p=recompile(project)
    p['assets'][2]['excluded']=True;core.save_project(p)
    Image.new('RGB',(321,180),'red').save(p['assets'][0]['path'])
    r=call(p,dry_run=False)
    assert r['retained']==1 and r['matches'][0]['asset_id']=='d'
    assert r['rejected_examples'] and r['missing_count']==2


def test_current_draft_and_stale_revision_are_not_overwritten(project):
    p=recompile(project);call(p,dry_run=False);q=core.get_project(p['id'])
    with pytest.raises(ValueError,match='版本冲突'):call(p,dry_run=False)
    with pytest.raises(ValueError,match='不能覆盖'):call(q,dry_run=False)


def test_old_finishing_or_locked_layers_are_not_discarded(project):
    project['scenes']=[{'id':'old-scene','labels':[{'primary':'保留这个标识'}]}]
    core.save_project(project);p=recompile(project)
    with pytest.raises(ValueError,match='不能丢失'):call(p,dry_run=False)


def test_ambiguous_same_original_audio_is_not_matched_by_index(project):
    project['captions'][1]['text']=project['captions'][0]['text']
    project['voice_compilation']['mapping'][1].update(source_start=0.,source_end=3.)
    project['storyboard']['basis']=sb.basis(project);core.save_project(project)
    p=recompile(project,indices=(0,2,3))
    r=call(p,dry_run=False)
    assert r['retained']==2 and r['missing_examples'][0]['unit_id']=='u0001'


def test_listening_identity_requires_gain_mode_source_and_duration():
    old={'kind':'listening','frames':300,'listening':{'start':3,'end':13,'asset_id':'rec','source_in':5,'gain_db':0,'title':'未开杜比音效'}}
    new=copy.deepcopy(old);new['listening'].update(start=1,end=11)
    assert rt.equivalent({},new,{},old)
    for key,value in [('gain_db',3),('source_in',6),('title','已开杜比音效'),('asset_id','other')]:
        wrong=copy.deepcopy(new);wrong['listening'][key]=value
        assert not rt.equivalent({},wrong,{},old)
    new['frames']=299;assert not rt.equivalent({},new,{},old)


def test_tool_scope_and_no_arbitrary_path_or_project_override(project):
    for scope in ('inspect','labels','color','audio'):
        assert 'storyboard_retime' not in {t['function']['name'] for t in agent_runner.tool_defs(scope)}
    assert 'storyboard_retime' in {t['function']['name'] for t in agent_runner.tool_defs('full')}
    with pytest.raises(ValueError):
        agent_api.validate_arguments('storyboard_retime',{'project_id':project['id'],'expected_revision':1,'source_revision':0,'path':'elsewhere.json'})
    with pytest.raises(ValueError,match='当前项目'):
        agent_runner.policy({'scope':'full','project_id':project['id']},'storyboard_retime',{'project_id':'foreign','expected_revision':1,'source_revision':0})


def test_internal_agent_can_save_incomplete_retimed_draft(project):
    p=recompile(project,edited_text={2:'这个修改段落必须重新选片'})
    run={'id':core.uid(),'project_id':p['id'],'scope':'full','observed_revision':p['revision']}
    call={'id':'retime-partial','function':{'name':'storyboard_retime','arguments':json.dumps({
        'project_id':p['id'],'expected_revision':p['revision'],'source_revision':1,'dry_run':False})}}
    r=agent_runner.execute_step(run,call,None,threading.Event())
    assert r['retained']==2 and r['missing_count']==1 and not r['can_apply']
    q=core.get_project(p['id'])
    assert run['observed_revision']==q['revision']==3
    assert len(q['storyboard']['assignments'])==2 and not q['scenes']


def test_internal_partial_retime_dry_run_and_stop_never_mutate(project):
    p=recompile(project,edited_text={2:'修改的文本'})
    run={'id':core.uid(),'project_id':p['id'],'scope':'full','observed_revision':p['revision']}
    call={'id':'retime-dry','function':{'name':'storyboard_retime','arguments':json.dumps({
        'project_id':p['id'],'expected_revision':p['revision'],'source_revision':1,'dry_run':True})}}
    r=agent_runner.execute_step(run,call,None,threading.Event())
    assert r['retained']==2 and r['dry_run'] and core.get_project(p['id'])==p
    stopped=threading.Event();stopped.set()
    with pytest.raises(ValueError,match='停止'):agent_runner.execute_step(run,call,None,stopped)
    assert core.get_project(p['id'])==p


def test_stale_saved_assignments_are_not_reported_as_current_progress(project):
    p=recompile(project)
    summary=sb.read({'project_id':p['id']})
    assert summary['stale'] and summary['assigned']==0
    assert summary['saved_assignment_count']==4 and len(summary['missing'])==3
    rows=sb.read({'project_id':p['id'],'section':'units'})['items']
    assert all(row['assignment'] is None for row in rows)
    assert len(core.get_project(p['id'])['storyboard']['assignments'])==4
