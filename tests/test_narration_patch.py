"""Long draft authoring crosses persistence, tools, rendering gates and real PCM."""
import copy,json,threading
import numpy as np
import pytest,soundfile as sf
from backend import core,media,narration,agent_api,agent_runner as ar,agent_history as ah
from test_narration import voice,Task,args

def patch(p,operations,**extra):
    return agent_api.execute('narration_patch',{'project_id':p['id'],'expected_revision':core.get_project(p['id'])['revision'],
        'operations':operations,**extra},None)

def up(t,**kw):return {'op':'upsert_take','take':t,**kw}

def test_incremental_save_replace_reorder_preserves_other_listening(voice):
    p,_=voice;body=args(p);first,second=body['takes'];ins={k:v for k,v in body['inserts'][0].items() if k!='after_take_id'}
    patch(p,[up(first),{'op':'set_inserts','after_take_id':'correct','items':[ins]}])
    r=patch(p,[up(second)])
    assert r['draft']['take_count']==2 and r['draft']['insert_count']==1 and not r['draft']['ready_to_compile']
    with pytest.raises(ValueError,match='尚未完成'):narration.compile_voice(p['id'],Task(),r['revision'])
    assert any(i.get('code')=='narration_draft_incomplete' for i in media.validate_plan(core.get_project(p['id'])))
    second['gap_after']=.2
    patch(p,[up(second),{'op':'set_inserts','after_take_id':'next','items':[dict(ins,product='第二组')]}])
    assert [t['take_id'] for t in narration.read({'project_id':p['id'],'section':'draft_takes'})['items']]==['correct','next']
    r=patch(p,[{'op':'reorder_takes','take_ids':['next','correct']}],finalize=True)
    q=core.get_project(p['id']);assert q['narration_draft']['mapping'][0]['take_id']=='next'
    assert [x['product'] for x in q['narration_draft']['listening']]==['第二组','MR4BT']
    assert any(i.get('code')=='narration_draft_uncompiled' for i in media.validate_plan(q))
    narration.compile_voice(p['id'],Task(),r['revision']);q=core.get_project(p['id'])
    assert not any(i.get('code','').startswith('narration_draft') for i in media.validate_plan(q))
    r=patch(p,[{'op':'remove_take','take_id':'correct'}]);q=core.get_project(p['id'])
    assert r['draft']['take_count']==1 and r['draft']['insert_count']==1 and not r['draft']['ready_to_compile']
    assert q['voice_compilation']  # Previous review audio is retained, new export is blocked.
    patch(p,[{'op':'set_inserts','after_take_id':'next','items':[]}]);assert not core.get_project(p['id'])['narration_draft']['inserts']

def test_batch_validation_is_atomic_dry_run_and_revision_safe(voice):
    p,_=voice;first,second=args(p)['takes'];r=patch(p,[up(first)],dry_run=True)
    assert r['dry_run'] and not core.get_project(p['id']).get('narration_draft')
    patch(p,[up(first)]);before=core.get_project(p['id'])
    cases=[up(dict(second,sentence_id=first['sentence_id'])),up(dict(second,source_start=2.7)),
           up(dict(first,source_end=2.7)),up(second,after_take_id='missing'),
           {'op':'remove_take','take_id':'missing'},{'op':'reorder_takes','take_ids':['missing']},
           {'op':'set_inserts','after_take_id':'missing','items':[]},
           {'op':'remove_take','take_id':'correct','unexpected':True}]
    for invalid in cases:
        with pytest.raises(ValueError):patch(p,[up(dict(first,gap_after=.3)),invalid])
        assert core.get_project(p['id'])==before
    with pytest.raises(ValueError,match='版本'):agent_api.execute('narration_patch',{'project_id':p['id'],'expected_revision':0,'operations':[up(second)]},None)
    patch(p,[up(second,after_take_id='')]);q=core.get_project(p['id'])
    assert [t['take_id'] for t in q['narration_draft']['takes']]==['next','correct']
    with pytest.raises(ValueError,match='move_take'):patch(p,[up(first,after_take_id='')])
    patch(p,[{'op':'move_take','take_id':'correct','after_take_id':''}]);assert core.get_project(p['id'])['narration_draft']['takes'][0]['take_id']=='correct'


def test_recut_does_not_move_an_existing_sentence_to_opening(voice):
    p,_=voice;first,second=args(p)['takes'];patch(p,[up(first),up(second)])
    before=core.get_project(p['id'])
    # The real model supplied an empty placement while correcting a later take.
    with pytest.raises(ValueError,match='整批未保存'):
        patch(p,[up(dict(first,gap_after=.2)),up(dict(second,gap_after=.3),after_take_id='')])
    assert core.get_project(p['id'])==before
    patch(p,[up(dict(second,gap_after=.3))])
    draft=core.get_project(p['id'])['narration_draft']
    assert [t['take_id'] for t in draft['takes']]==['correct','next']
    assert draft['takes'][1]['gap_after']==.3
    patch(p,[{'op':'move_take','take_id':'next','after_take_id':''},up(dict(second,gap_after=.4),after_take_id='')])
    assert core.get_project(p['id'])['narration_draft']['takes'][0]['take_id']=='next'

@pytest.mark.parametrize('change',['transcript','source','production'])
def test_changed_source_or_prepared_project_cannot_merge_or_compile(voice,change):
    p,_=voice;first,second=args(p)['takes'];patch(p,[up(first)])
    q=core.get_project(p['id'])
    if change=='transcript':q['source_transcript']['captions'][0]['text']='changed'
    elif change=='source':sf.write(q['narration'],np.zeros(240000),48000,subtype='PCM_16')
    else:q['production']={'engine':'native'}
    core.save_project(q)
    with pytest.raises(ValueError):patch(p,[up(second)])
    assert core.get_project(p['id'])==q
    if change=='production':
        with pytest.raises(ValueError,match='production_release'):narration.save_plan(args(q))
        with pytest.raises(ValueError,match='production_release'):narration.compile_voice(p['id'],Task(),q['revision'])
    else:assert not narration.read({'project_id':p['id']})['draft_current']

def test_long_batches_survive_reload_and_compile_actual_130_takes(tmp_path):
    sr=48000;t=np.arange(30*sr)/sr;raw=(.08*np.sin(2*np.pi*211*t)).astype('float32')
    src=tmp_path/'long.wav';sf.write(src,raw,sr,subtype='FLOAT')
    p=core.create_project('130 takes',narration=str(src),voice_duration=30,audio_ranges=[[0,30]])
    caps=[{'start':i*.2+.02,'end':i*.2+.18,'text':f'这是第{i:03}句完整口播',
           'words':[{'start':i*.2+.02,'end':i*.2+.18,'text':f'这是第{i:03}句完整口播'}]} for i in range(130)]
    p['source_transcript']=narration.source_record(src,caps);p['script']='\n'.join(c['text'] for c in caps);core.save_project(p)
    for a in range(0,130,13):
        patch(p,[up({'take_id':f't{i}','sentence_id':f's{i}','source_start':i*.2,'source_end':(i+1)*.2,'gap_after':.1}) for i in range(a,a+13)])
    q=core.get_project(p['id']);assert len(q['versions'])>=10 and len(q['narration_draft']['takes'])==130
    summary=agent_api.execute('narration_read',{'project_id':p['id']},None)
    assert summary['draft']['take_count']==130 and len(core.dump(summary))<2200
    assert len(narration.read({'project_id':p['id']})['draft']['takes'])==130  # GUI compatibility.
    found=[];offset=0
    while True:
        page=agent_api.execute('narration_read',{'project_id':p['id'],'section':'draft_takes','offset':offset,'limit':17},None)
        found+=page['items']
        if page['next_offset'] is None:break
        offset=page['next_offset']
    assert [t['take_id'] for t in found]==[f't{i}' for i in range(130)]
    audit=narration.read({'project_id':p['id'],'section':'audit','basis':'draft','limit':100})
    assert audit['counts']['text_matched']==130
    r=patch(p,[],finalize=True);narration.compile_voice(p['id'],Task(),r['revision']);q=core.get_project(p['id'])
    audio,rate=sf.read(q['voice_compilation']['path'],dtype='float32',always_2d=True)
    assert rate==sr and len(audio)==39*sr
    for i in (0,64,129):
        np.testing.assert_array_equal(audio[round(i*.3*sr):round((i*.3+.2)*sr),0],raw[round(i*.2*sr):round((i*.2+.2)*sr)])
    assert agent_api.execute('narration_read',{'project_id':p['id']},None)['compiled']['mapping_count']==130
    assert len(agent_api.execute('narration_read',{'project_id':p['id'],'section':'cut_reviews','offset':120,'limit':20},None)['items'])==10
    assert len(core.dump(agent_api.execute('narration_read',{'project_id':p['id']},None)))<2500

def test_agent_scope_atomic_precheck_and_history_checkpoint(voice):
    p,_=voice;take=args(p)['takes'][0]
    for scope in ('inspect','labels','color','audio'):assert 'narration_patch' not in {t['function']['name'] for t in ar.tool_defs(scope)}
    assert 'narration_patch' in {t['function']['name'] for t in ar.tool_defs('full')}
    r={'id':core.uid(),'project_id':p['id'],'scope':'full','instruction':'分批处理全篇口播','status':'budget','requests':0,'request_limit':8,
       'created':core.now(),'observed_revision':0,'pending':[],'inflight':None,'messages':[{'role':'system','content':'test'},{'role':'user','content':'完整口播'}]}
    call={'id':'batch1','function':{'name':'narration_patch','arguments':json.dumps({'project_id':p['id'],'expected_revision':0,'operations':[up(take)]})}}
    result=ar.execute_step(r,call,None,threading.Event());assert result['revision']==1 and r['observed_revision']==1
    assert len(core.get_project(p['id'])['versions'])==1  # dry-run preflight did not save twice.
    r['messages'].append({'role':'assistant','content':'x'*100000});assert ah.checkpoint(r)
    fact=json.loads(r['messages'][1]['content'])['actual_state']
    assert fact['narration_draft']['take_count']==1 and not fact['narration_draft']['ready_to_compile'] and fact['narration_draft_current']
