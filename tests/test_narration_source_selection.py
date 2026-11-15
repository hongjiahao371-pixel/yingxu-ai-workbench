"""Source references resolve real clocks; stale/fabricated selections never commit."""
import copy
import numpy as np
import pytest,soundfile as sf
from backend import core,narration,agent_api
from test_narration import voice,Task

def request(p,ops,**extra):
    page=agent_api.execute('narration_read',{'project_id':p['id'],'section':'transcript_overview'},None)
    return {'project_id':p['id'],'expected_revision':page['revision'],
            **{k:page[k] for k in ('source_fingerprint','transcript_signature')},'operations':ops,**extra}

def op(ids=('c00001',),**kw):
    return {'op':'upsert_source_take','take_id':'good','sentence_id':'group1','segment_ids':list(ids),'gap_after':0,'after_take_id':'',**kw}

def execute(body):return agent_api.execute('narration_patch',body,None)

def test_bound_ids_compile_real_pcm_and_retain_bt_tail(voice):
    p,raw=voice;body=request(p,[op()],finalize=True)
    preview=execute(dict(body,dry_run=True));assert preview['draft']['source_bound_take_count']==1
    assert not core.get_project(p['id']).get('narration_draft')
    saved=execute(body);q=core.get_project(p['id']);take=q['narration_draft']['takes'][0]
    assert take['source_start']==1.1 and take['source_end']==2.9
    sources=agent_api.execute('narration_read',{'project_id':p['id'],'section':'draft_sources'},None)
    assert sources['items'][0]['raw_text'].endswith('MR4BT')
    assert sources['items'][0]['transcript_signature']==body['transcript_signature']
    narration.compile_voice(p['id'],Task(),saved['revision']);q=core.get_project(p['id'])
    actual,sr=sf.read(q['voice_compilation']['path'],dtype='float32',always_2d=True)
    np.testing.assert_array_equal(actual[:,0],raw[52800:139200]);assert sr==48000

@pytest.mark.parametrize('bad',[
    {'segment_ids':['missing']},{'segment_ids':['c00002','c00001']},
    {'segment_ids':['c00000','c00002']},{'segment_ids':['c00001','c00001']},
    {'source_end':2.7},{'text':'字幕不能偷偷替换音频'}])
def test_bad_refs_or_invented_clock_atomic_rejection(voice,bad):
    p,_=voice;before=core.get_project(p['id'])
    with pytest.raises(ValueError):execute(request(p,[op(),op(take_id='bad',sentence_id='bad',**bad)]))
    assert core.get_project(p['id'])==before

@pytest.mark.parametrize('field',['source_fingerprint','transcript_signature'])
def test_stale_source_receipt_rejected_before_first_selection(voice,field):
    p,_=voice;body=request(p,[op()]);body[field]='outdated'
    with pytest.raises(ValueError,match='过期'):execute(body)
    assert not core.get_project(p['id']).get('narration_draft')

def test_caption_reason_provenance_survives_finalize_manual_replace_clears(voice):
    p,_=voice;execute(request(p,[op(text='第一组先看到 MR4 和 MR4BT',reason='型号空格排版校正；未听审')]))
    execute(request(p,[],finalize=True));q=core.get_project(p['id'])
    assert q['narration_draft']['source_selections']['good']['raw_text']=='第一组先看到MR4和MR4BT'
    take=copy.deepcopy(q['narration_draft']['takes'][0]);take['source_start']=1
    execute(request(p,[{'op':'upsert_take','take':take}]))
    q=core.get_project(p['id']);assert not q['narration_draft'].get('source_selections')
    assert not q['narration_draft']['ready_to_compile']

def test_consecutive_group_and_removal_preserve_independent_bindings(voice):
    p,_=voice;execute(request(p,[op(ids=('c00001','c00002'))]))
    q=core.get_project(p['id']);assert q['narration_draft']['takes'][0]['source_end']==4.9
    execute(request(p,[op(ids=('c00000',),take_id='intro',sentence_id='intro',after_take_id='')]))
    execute(request(p,[{'op':'remove_take','take_id':'good'}]))
    sources=agent_api.execute('narration_read',{'project_id':p['id'],'section':'draft_sources'},None)
    assert [s['take_id'] for s in sources['items']]==['intro']

def test_insertion_requires_position_and_reports_source_jump(voice):
    p,_=voice;late=op(ids=('c00002',),take_id='late',sentence_id='late')
    missing=dict(late);missing.pop('after_take_id')
    with pytest.raises(ValueError):execute(request(p,[missing]))
    execute(request(p,[late]))
    r=execute(request(p,[op(after_take_id='late')]))
    jumps=[w for w in r['warnings'] if w['code']=='source_order_reversal']
    assert jumps[0]['previous_take_id']=='late' and jumps[0]['take_id']=='good'
    q=core.get_project(p['id']);assert [t['take_id'] for t in q['narration_draft']['takes']]==['late','good']


def test_source_take_replacement_requires_current_position(voice):
    import copy
    p,_=voice
    execute(request(p,[op(ids=('c00002',),take_id='late',sentence_id='late'),op(after_take_id='late')]))
    before=copy.deepcopy(core.get_project(p['id']))
    with pytest.raises(ValueError,match='move_take'):execute(request(p,[op(after_take_id='')]))
    assert core.get_project(p['id'])==before
    execute(request(p,[op(after_take_id='late',reason='保持顺序复核原句')]))
    assert [t['take_id'] for t in core.get_project(p['id'])['narration_draft']['takes']]==['late','good']
