import copy
import pytest
from backend import core,narration,narration_checks,agent_api
from test_narration import voice,args,Task


def test_duplicate_text_cannot_hide_behind_different_sentence_ids(voice):
    p,_=voice;a=args(p);a['inserts']=[]
    a['takes'][0]['text']='第一组先看到 ＭＲ４ 和 MR4BT。'
    a['takes'][1]['text']='第一组先看到mr4和mr4bt!'
    before=copy.deepcopy(core.get_project(p['id']))
    with pytest.raises(ValueError,match='文字重复'):narration.save_plan(a)
    assert core.get_project(p['id'])==before
    a['takes'][1]['intentional_repeat']=True
    with pytest.raises(ValueError,match='理由'):narration.save_plan(a)
    a['takes'][1]['reason']='用户要求在结尾再次强调'
    result=narration.save_plan(a)
    assert len(result['plan']['takes'])==2
    check=narration.read({'project_id':p['id'],'section':'audit'})
    assert check['counts']['intentional_repeats']==1 and check['counts']['duplicate_selections']==0
    assert [s['start'] for s in check['items'][0]['source_segments']]==[1,3]


def test_exact_duplicate_asr_without_overrides_is_blocked(voice):
    p,_=voice;caps=p['source_transcript']['captions']
    caps[2]['text']=caps[1]['text'];core.save_project(p)
    with pytest.raises(ValueError,match='文字重复'):narration.save_plan(args(p))


def test_coverage_matches_across_cues_and_flags_unmatched_without_claiming_omission():
    captions=[{'start':0,'end':1,'text':'四款耳机的发声'},
              {'start':1,'end':2,'text':'单元尺寸都是12mm'},
              {'start':2,'end':3,'text':'而且打开APP里的杜比空间音效之后'}]
    rows=narration_checks.coverage('四款耳机的发声单元尺寸都是１２ｍｍ。\n而且把 APP里的杜比空间音效打开之后\n完全未提及的其他测试',captions)
    assert rows[0]['matches']==[{'start':0,'end':2}]
    assert rows[1]['status']=='text_not_matched' and rows[1]['candidates']
    assert rows[2]['status']=='text_not_matched' and not rows[2]['candidates']
    assert '不能直接判定' in rows[1]['explanation']


def test_audit_uses_new_draft_separately_from_current_compilation(voice):
    p,_=voice;p['script']='第一组先看到MR4和MR4BT。接下来是连接方式的升级。四款耳机的发声单元尺寸都是12mm';core.save_project(p)
    saved=narration.save_plan(args(p));narration.compile_voice(p['id'],Task(),saved['revision'])
    r=narration.read({'project_id':p['id'],'section':'audit','limit':1})
    assert r['basis']=='compiled' and r['counts']=={'script_lines':3,'text_matched':2,'text_to_check':1,'duplicate_selections':0,'intentional_repeats':0,'source_candidates':0}
    assert r['next_offset']==1
    assert r['items'][0]['matches'][0]['source_segments']==[{'take_id':'correct','start':1.1,'end':2.9}]
    current=core.get_project(p['id']);a=args(current);a['takes']=a['takes'][:1];a['inserts']=[];narration.save_plan(a)
    r=narration.read({'project_id':p['id'],'section':'audit','offset':1,'limit':1})
    assert r['basis']=='draft' and r['counts']['text_matched']==1 and r['items'][0]['status']=='text_not_matched'
    compiled=narration.read({'project_id':p['id'],'section':'audit','basis':'compiled'})
    assert compiled['basis']=='compiled' and compiled['counts']['text_matched']==2


def test_stale_source_does_not_report_current_coverage(voice):
    p,_=voice;narration.save_plan(args(p));q=core.get_project(p['id'])
    q['source_transcript']['captions'][0]['text']='重新识别的字幕';core.save_project(q)
    r=narration.read({'project_id':p['id'],'section':'audit','basis':'draft'})
    assert not r['available'] and not r['items'] and '已变化' in r['reason']


def test_stale_compilation_cannot_silently_fall_back_to_draft(voice):
    p,_=voice;saved=narration.save_plan(args(p));narration.compile_voice(p['id'],Task(),saved['revision'])
    q=core.get_project(p['id']);q['voice_duration']+=1;core.save_project(q)
    r=narration.read({'project_id':p['id'],'section':'audit','basis':'compiled'})
    assert not r['available'] and not r['items'] and r['basis']=='compiled'
    assert narration.read({'project_id':p['id'],'section':'audit','basis':'draft'})['available']


def test_source_mapping_never_plays_deleted_retakes_between_matches():
    mapping=[{'take_id':'one','start':0,'end':2,'source_start':10,'source_end':12},
             {'take_id':'two','start':2.5,'end':5,'source_start':30,'source_end':32.5}]
    assert narration_checks.source_segments(mapping,1,4)==[
        {'take_id':'one','start':11,'end':12},{'take_id':'two','start':30,'end':31.5}]


def test_read_schema_accepts_audit_and_empty_project_reports_no_evidence():
    p=core.create_project('无选段的检查')
    r=agent_api.execute('narration_read',{'project_id':p['id'],'section':'audit','basis':'draft','offset':0,'limit':12},None)
    assert not r['available'] and r['total']==0
    with pytest.raises(ValueError):agent_api.execute('narration_read',{'project_id':p['id'],'section':'audit','basis':'invented'},None)
