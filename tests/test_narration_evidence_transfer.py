import copy,json,shutil
from pathlib import Path
import pytest
from backend import core,narration,project_transfer as transfer,edit_evaluations as ev
from backend import narration_local_review as local,narration_evidence_transfer as evidence
from test_narration import voice,Task
from test_narration_local_review import make_review


@pytest.fixture
def reviewed(voice,monkeypatch):
    p,_=voice;r=make_review(p,monkeypatch)
    plan=narration.save_plan({'project_id':p['id'],'expected_revision':p['revision'],
        'takes':[{'take_id':'one','sentence_id':'sentence','source_start':1.2,'source_end':1.9,
                  'source_review_id':r['id'],'reason':'使用已保存局部复查的完整字音'}]})
    narration.compile_voice(p['id'],Task(),plan['revision'])
    return core.get_project(p['id']),r['id']


def test_portable_source_review_survives_moved_files_and_can_recompile(reviewed,tmp_path):
    p,rid=reviewed;before=copy.deepcopy(p);old_report=copy.deepcopy(local.load(p,rid))
    package=transfer.package(p['id'],Task(),p['revision'],True)
    moved=tmp_path/'moved';shutil.copytree(package['folder'],moved)
    # The imported project must use the package, not find the original evidence.
    shutil.move(str(local.folder(p['id'])),tmp_path/'old_reviews')
    Path(p['narration']).rename(tmp_path/'source-renamed.wav')
    dry=transfer.import_package({'folder':str(moved)})
    assert dry['can_import'] and dry['source_review_count']==1
    out=transfer.import_package({'folder':str(moved),'dry_run':False});q=core.get_project(out['project_id'])
    r=local.load(q,rid)
    assert r['captions']==old_report['captions'] and r['project_id']==q['id']
    assert r['migration']['source_project_id']==p['id']
    assert r['binding']==local.binding(q) and r['audio_fingerprint']==core.fingerprint(local.folder(q['id'])/(rid+'.wav'))
    assert q['voice_takes']==p['voice_takes'] and q['captions']==p['captions']
    assert not narration.compilation_issues(q)
    narration.compile_voice(q['id'],Task(),q['revision'])
    assert core.get_project(p['id'])==before


def test_evaluation_trial_preserves_local_asr_not_acceptance(reviewed):
    p,rid=reviewed;initial_revision=p['revision'];q=copy.deepcopy(p);q['name']='目标版本';core.commit_change(p,q,'测试目标')
    case=ev.capture({'project_id':p['id'],'expected_revision':q['revision'],'from_revision':initial_revision,
                     'approved':True,'instruction':'保留完整字音','name':'复查证据迁移'})
    result=ev.trial({'case_id':case['id']});trial=core.get_project(result['project_id'])
    assert local.load(trial,rid)['captions']==local.load(q,rid)['captions']
    assert trial['exports']==[] and not result['model_called']
    narration.compile_voice(trial['id'],Task(),trial['revision'])


@pytest.mark.parametrize('change',['missing','digest','foreign_project','stale_binding','unsafe_id','invalid_row','invalid_report','invalid_reference'])
def test_bad_evidence_rejected_before_import_writes(reviewed,tmp_path,change):
    p,rid=reviewed;result=transfer.package(p['id'],Task(),p['revision'],True)
    path=Path(result['folder'])/'project.yingxu.json';data=json.loads(path.read_text('utf8'))
    if change=='missing':data.pop('source_reviews')
    elif change=='unsafe_id':data['source_reviews'][0]['id']='../../outside'
    elif change=='invalid_row':data['source_reviews'][0]=None
    elif change=='invalid_report':data['source_reviews'][0]['report']=None
    elif change=='invalid_reference':data['project']['voice_takes'][0]['source_review_id']=['invalid']
    else:
        row=data['source_reviews'][0]
        if change=='digest':row['report']['captions'][0]['text']='篡改'
        if change=='foreign_project':row['report']['project_id']='another'
        if change=='stale_binding':row['report']['binding']['transcript_signature']='old'
        if change!='digest':row['report_digest']=narration.digest(row['report'])
    core.write_json(path,data)
    before=set((core.DATA/'projects').iterdir())
    assert not transfer.import_package({'folder':str(path.parent)})['can_import']
    with pytest.raises(ValueError):transfer.import_package({'folder':str(path.parent),'dry_run':False})
    assert set((core.DATA/'projects').iterdir())==before


def test_stale_source_report_cannot_be_packaged(reviewed):
    p,rid=reviewed;p['source_transcript']['captions'][0]['text']='changed';core.save_project(p)
    with pytest.raises(ValueError,match='来源已变化'):transfer.manifest(p)


def test_changed_review_audio_cannot_be_restored(reviewed,tmp_path):
    p,rid=reviewed;data=transfer.manifest(p);rows,mapping=transfer.resolve(data,tmp_path,[])
    q=transfer.rebound(data,mapping);q['id']=core.uid()
    Path(data['source_reviews'][0]['audio_source']).write_bytes(b'changed')
    with pytest.raises(ValueError,match='内容已变化'):evidence.prepare(data,q,mapping)
