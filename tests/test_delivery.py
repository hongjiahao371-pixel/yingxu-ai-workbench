import copy
from pathlib import Path
import pytest
from PIL import Image
from backend import core,delivery,render,agent_api,agent_runner as ar,production
from backend.intelligence import make_scene

@pytest.fixture(scope='module',autouse=True)
def initialize_database():core.init()

class Task:
    process=None;id='delivery-test';pid='test'
    def check(self):pass
    def update(self,*args):pass

@pytest.fixture
def project(tmp_path,monkeypatch):
    image=tmp_path/'frame.png';Image.new('RGB',(320,180),(120,130,140)).save(image)
    p=core.create_project('Delivery test',width=320,height=180,voice_duration=1)
    p['assets']=[{'id':'a','kind':'image','path':str(image),'name':'frame','duration':0,'tags':[]}]
    p['scenes']=[make_scene({'frames':30,'text':'检查画面'},'a',0)]
    core.save_project(p);monkeypatch.setattr(render,'ENCODERS','libx264')
    e=render.render_project(p['id'],Task());return core.get_project(p['id']),e

def update(p,e,**args):
    return delivery.review_update({'project_id':p['id'],'export_id':e['id'],'expected_revision':core.get_project(p['id'])['revision'],
        'expected_review_revision':delivery.state(p['id'])['revision'],**args})

def check(p,e):return delivery.check({'project_id':p['id'],'export_id':e['id']})

def frame(p,e,t=.5):return agent_api.frame({'project_id':p['id'],'export_id':e['id'],'seconds':t})

def test_current_artifact_non_overwrite_receipt_and_mutated_copy(project,tmp_path):
    p,e=project
    assert delivery.workflow_read({'project_id':p['id']})['stage']=='exported'
    r=check(p,e);assert r['can_copy'] and r['file_verified'] and not r['full_visual_review'] and not r['full_audio_review']
    assert delivery.workflow_read({'project_id':p['id']})['stage']=='technically_checked'
    args={'project_id':p['id'],'export_id':e['id'],'destination':str(tmp_path/'成片')}
    a=delivery.deliver(args);b=delivery.deliver(args)
    assert a['path']!=b['path'] and a['sha256']==b['sha256']==production.sha(e['path'])
    assert Path(a['path']).with_suffix('.检查.json').is_file()
    assert delivery.workflow_read({'project_id':p['id']})['stage']=='copied'
    for x in (a,b):Path(x['path']).write_bytes(b'changed')
    assert delivery.workflow_read({'project_id':p['id']})['stage']=='technically_checked'
    assert core.get_project(p['id'])['revision']==p['revision']

def test_old_preview_changed_and_legacy_artifacts_are_blocked(project,tmp_path):
    p,e=project;before=Path(e['path']).read_bytes()
    q=copy.deepcopy(p);q['revision']+=1;core.save_project(q)
    assert any('不是当前' in x for x in check(q,e)['blockers'])
    with pytest.raises(ValueError,match='暂不能交付'):delivery.deliver({'project_id':p['id'],'export_id':e['id'],'destination':str(tmp_path/'blocked')})
    assert not (tmp_path/'blocked').exists()
    core.save_project(p);p['exports'][0]['kind']='片段预览';core.save_project(p)
    assert any('预览' in x for x in check(p,e)['blockers'])
    p['exports'][0]['kind']='完整成片';core.save_project(p)
    Path(e['path']).write_bytes(before+b'changed')
    assert any('哈希不同' in x for x in check(p,e)['blockers'])
    Path(e['path']).write_bytes(before);p['exports'][0].pop('sha256');core.save_project(p)
    assert any('缺少一致' in x for x in check(p,e)['blockers'])

def test_real_evidence_issue_scope_and_revision_recheck(project):
    p,e=project;issue=update(p,e,action='report',category='visual',start=.4,end=.6,note='这个时间检查标识位置')
    assert not check(p,e)['can_copy']
    with pytest.raises(ValueError,match='真实抽帧'):update(p,e,action='resolve',issue_id=issue['issue_id'],evidence_id='invented',note='没有依据')
    wrong=frame(p,e,.9)
    with pytest.raises(ValueError,match='覆盖问题时刻'):update(p,e,action='resolve',issue_id=issue['issue_id'],evidence_id=wrong['evidence_id'],note='看了无关位置')
    proof=frame(p,e)
    update(p,e,action='resolve',issue_id=issue['issue_id'],evidence_id=proof['evidence_id'],note='测试调用者检查了对应帧；非全片审阅')
    assert check(p,e)['can_copy']
    p=core.get_project(p['id']);p['revision']+=1;core.save_project(p)
    assert delivery.workflow_read({'project_id':p['id']})['open_issues'][0]['state']=='needs_recheck'

def test_audio_requires_real_audio_and_internal_agent_cannot_claim_hearing(project):
    from backend.sound_tools import audition
    p,e=project;i=update(p,e,action='report',category='audio',start=.2,end=.7,note='核对这里的声音')
    proof=frame(p,e)
    with pytest.raises(ValueError,match='实际音频'):update(p,e,action='resolve',issue_id=i['issue_id'],evidence_id=proof['evidence_id'],note='图片不能检查声音')
    audio=audition({'project_id':p['id'],'source':'export','export_id':e['id'],'start':.2,'seconds':.5})
    assert audio['peak_dbfs']<=-200  # A silent test export must remain silent.
    args={'project_id':p['id'],'expected_revision':p['revision'],'expected_review_revision':delivery.state(p['id'])['revision'],'action':'resolve','export_id':e['id'],'issue_id':i['issue_id'],'evidence_id':audio['evidence_id'],'note':'调用者回听此处，非全片听审'}
    with pytest.raises(ValueError,match='没有听觉感知'):ar.policy({'scope':'full','project_id':p['id']},'review_update',args)
    delivery.review_update(args);assert check(p,e)['can_copy']
    with pytest.raises(ValueError,match='已变化'):delivery.review_update(args)

def test_internal_visual_resolve_requires_actual_vision_observation(project):
    p,e=project;i=update(p,e,action='report',category='visual',start=0,end=1,note='核对这一帧')
    proof=frame(p,e);r={'scope':'full','project_id':p['id']}
    args={'project_id':p['id'],'expected_revision':p['revision'],'expected_review_revision':delivery.state(p['id'])['revision'],'action':'resolve','export_id':e['id'],'issue_id':i['issue_id'],'evidence_id':proof['evidence_id'],'note':'实际视觉模型检查后的记录'}
    with pytest.raises(ValueError,match='尚未解读'):ar.policy(r,'review_update',args)
    r['visually_observed_evidence']=[proof['evidence_id']];ar.policy(r,'review_update',args)

def test_copy_failure_removes_only_new_partial_file(project,tmp_path,monkeypatch):
    p,e=project;dest=tmp_path/'成片';dest.mkdir();old=dest/Path(e['path']).name;old.write_bytes(b'keep-existing')
    def fail(src,dst,*args):dst.write(b'partial');raise OSError('disk full')
    monkeypatch.setattr(delivery.shutil,'copyfileobj',fail)
    with pytest.raises(OSError,match='disk full'):delivery.deliver({'project_id':p['id'],'export_id':e['id'],'destination':str(dest)})
    assert list(dest.iterdir())==[old] and old.read_bytes()==b'keep-existing'
    assert not delivery.state(p['id'])['deliveries']

def test_different_preview_same_revision_maps_to_global_problem_time(project):
    p,e=project;i=update(p,e,action='report',category='visual',start=.4,end=.6,note='核对整片半秒处')
    preview=render.render_project(p['id'],Task(),start=.3,seconds=.5)
    wrong=frame(p,preview,.45)
    with pytest.raises(ValueError,match='覆盖问题时刻'):update(p,preview,action='resolve',issue_id=i['issue_id'],evidence_id=wrong['evidence_id'],note='预览零点不同，不能用错时刻')
    correct=frame(p,preview,.2)
    update(p,preview,action='resolve',issue_id=i['issue_id'],evidence_id=correct['evidence_id'],note='预览从0.3秒开始，预览内0.2秒对应整片0.5秒')
    assert check(p,e)['can_copy']


def test_renderer_fix_same_edit_revision_does_not_clear_old_bad_export(project,monkeypatch,tmp_path):
    from backend import runtime
    p,old=project
    issue=update(p,old,action='report',category='visual',start=0,end=.2,note='片头淡入反色')
    monkeypatch.setattr(runtime,'BUILD_ID','corrected-renderer-build')
    fixed=render.render_project(p['id'],Task())
    p=core.get_project(p['id']);assert fixed['revision']==old['revision']
    evidence=frame(p,fixed,.1)
    update(p,fixed,action='resolve',issue_id=issue['issue_id'],evidence_id=evidence['evidence_id'],note='新引擎重绘后检查了实际片头')
    assert check(p,fixed)['can_copy']
    assert not check(p,old)['can_copy']
    assert check(p,old)['open_issues'][0]['state']=='needs_recheck'
    with pytest.raises(ValueError,match='暂不能交付'):
        delivery.deliver({'project_id':p['id'],'export_id':old['id'],'destination':str(tmp_path/'old')})
    # Same-build previews still provide valid evidence for the full corrected export.
    preview=render.render_project(p['id'],Task(),start=0,seconds=.4)
    ev=frame(p,preview,.1)
    update(p,preview,action='resolve',issue_id=issue['issue_id'],evidence_id=ev['evidence_id'],note='当前引擎同一版本的片头预览复查')
    assert check(p,fixed)['can_copy'] and not check(p,old)['can_copy']
