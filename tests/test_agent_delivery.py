"""Scripted model responses exercise real tools; not an autonomous model score."""
from pathlib import Path
import copy,json
import pytest
from backend import core,agent_runner as ar,agent_history,delivery,production
from backend.server import start_job
from test_agent_runner import project,response,wait,start,op,client


@pytest.mark.parametrize('scope',['labels','color'])
def test_limited_edit_scope_can_render_complete_current_film(project,monkeypatch,scope):
    p=project;replies=[response('run_job',{'project_id':p['id'],'kind':'render'}),{'content':'当前整片已导出，画面与声音未验收。'}]
    monkeypatch.setattr(ar,'request_model',lambda *a:(replies.pop(0),{}))
    r=wait(start(p,scope=scope)['id']);q=core.get_project(p['id'])
    assert r['status']=='review' and q['exports'][-1]['kind']=='完整成片'
    assert q['revision']==0 and q['scenes']==p['scenes']
    for invalid in ('narration_compile','production_prepare','plan'):
        with pytest.raises(ValueError):ar.policy(r,'run_job',{'project_id':p['id'],'kind':invalid})


def test_scripted_agent_revises_renders_checks_and_copies_real_file(project,tmp_path,monkeypatch):
    p=project;dest=tmp_path/'approved'/'成片';phase=-1;seen=[]
    def model(config,messages,tools,vision):
        nonlocal phase
        phase+=1;seen.append(copy.deepcopy(tools))
        if phase==0:return response('agent_capabilities',{'tool_groups':['picture','transfer']}),{}
        if phase==1:return response('project_edit',{'project_id':p['id'],'expected_revision':0,'scope':'labels','operations':[op(p)]}),{}
        if phase==2:return response('run_job',{'project_id':p['id'],'kind':'render'}),{}
        e=core.get_project(p['id'])['exports'][-1]
        if phase==3:return response('delivery_check',{'project_id':p['id'],'export_id':e['id']}),{}
        if phase==4:return response('deliver_export',{'project_id':p['id'],'export_id':e['id'],'destination':str(dest)}),{}
        return {'content':'当前修订已导出和复制；仍需实际画面与声音审阅。'},{}
    monkeypatch.setattr(ar,'request_model',model)
    r=wait(start(p,delivery_directory=str(dest),request_limit=6)['id']);q=core.get_project(p['id'])
    assert r['status']=='review' and r['workflow']['stage']=='copied' and q['revision']==1
    assert r['delivery_directory']==str(dest.resolve())
    d=r['workflow']['deliveries'][0];assert Path(d['path']).parent==dest and Path(d['path']).is_file()
    assert production.sha(d['path'])==q['exports'][-1]['sha256']
    assert q['music_db']==p['music_db'] and q['narration']==p['narration']
    assert not any(x['function']['name']=='deliver_export' for x in seen[0])
    tool=next(x['function'] for x in seen[1] if x['function']['name']=='deliver_export')
    assert tool['parameters']['properties']['destination']['enum']==[str(dest.resolve())]
    assert d['check']['full_visual_review'] is False and d['check']['full_audio_review'] is False


def test_model_cannot_choose_delivery_location_or_escape_scope(project,tmp_path):
    p=project;dest=tmp_path/'approved';r={'project_id':p['id'],'scope':'labels','delivery_directory':str(dest.resolve())}
    args={'project_id':p['id'],'export_id':'test','destination':str(dest)}
    ar.policy(r,'deliver_export',args)
    for wrong in (tmp_path/'other',dest/'subfolder',dest/'..'/'other'):
        with pytest.raises(ValueError,match='指定'):ar.policy(r,'deliver_export',dict(args,destination=str(wrong)))
    with pytest.raises(ValueError,match='不允许'):ar.policy(dict(r,delivery_directory=''),'deliver_export',args)
    with pytest.raises(ValueError,match='不允许'):ar.policy(dict(r,scope='inspect'),'deliver_export',args)
    assert not dest.exists()


def test_bad_delivery_target_rejected_before_first_model_request(project,tmp_path,monkeypatch):
    called=[];monkeypatch.setattr(ar,'request_model',lambda *a:called.append(1))
    file=tmp_path/'file.txt';file.write_text('keep','utf8')
    for directory,scope in [('relative/path','full'),(None,'full'),(str(file),'full'),(str(tmp_path/'out'),'inspect')]:
        result=client.post(f'/api/projects/{project["id"]}/agent-runs',json={'instruction':'导出视频','scope':scope,'delivery_directory':directory})
        assert result.status_code==400,result.text
    assert called==[] and file.read_text('utf8')=='keep' and not (tmp_path/'out').exists()


def test_resume_preserves_directory_and_only_user_payload_changes_it(project,tmp_path,monkeypatch):
    monkeypatch.setattr(ar,'request_model',lambda *a:({'content':'尚需实际交付。'},{}))
    first=tmp_path/'first';r=wait(start(project,delivery_directory=str(first))['id'])
    r=wait(ar.resume(r['id'],{'additional_requests':1},start_job)['id'])
    assert r['delivery_directory']==str(first.resolve())
    second=tmp_path/'second';r=wait(ar.resume(r['id'],{'additional_requests':1,'delivery_directory':str(second)},start_job)['id'])
    assert r['delivery_directory']==str(second.resolve())
    assert json.dumps(str(second),ensure_ascii=False) in agent_history.requirements(r)[-1]['text']
    # A local checkpoint retains the current bound directory, not an older one.
    r['messages'].append({'role':'assistant','content':'x'*100000});assert agent_history.checkpoint(r)
    assert json.loads(r['messages'][1]['content'])['delivery_directory']==str(second.resolve())
    r=wait(ar.resume(r['id'],{'additional_requests':1,'delivery_directory':''},start_job)['id'])
    assert r['delivery_directory']==''


def test_internal_delivery_keeps_current_export_and_open_issue_gates(project,tmp_path,monkeypatch):
    p=project;dest=tmp_path/'blocked';phase=0
    def model(*args):
        nonlocal phase
        phase+=1
        if phase==1:return response('run_job',{'project_id':p['id'],'kind':'render'}),{}
        e=core.get_project(p['id'])['exports'][-1]
        if phase==2:return response('review_update',{'project_id':p['id'],'expected_revision':0,'expected_review_revision':delivery.state(p['id'])['revision'],
             'action':'report','export_id':e['id'],'category':'audio','start':0,'end':1,'note':'这段声音需要回听'}),{}
        if phase==3:return response('deliver_export',{'project_id':p['id'],'export_id':e['id'],'destination':str(dest)}),{}
        return {'content':'存在待回听问题，没有交付。'},{}
    monkeypatch.setattr(ar,'request_model',model)
    r=wait(start(p,delivery_directory=str(dest))['id'])
    assert not dest.exists() and not r['workflow']['deliveries']
    assert any(e['kind']=='tool_error' and '暂不能交付' in e['text'] for e in r['events'])
