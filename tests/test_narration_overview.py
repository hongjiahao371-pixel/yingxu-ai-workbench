import copy,json
import pytest
from backend import core,narration,agent_api,agent_history as ah,agent_runner as ar
from test_narration import voice
from test_agent_history import run,call


def test_full_long_overview_is_bounded_lossless_and_word_details_remain(voice):
    p,_=voice
    caps=[]
    for i in range(429):
        start=i*.01;end=start+.009;text=f'第{i}句，'+('完整文字和型号MR4BT，'*10)
        caps.append({'start':start,'end':end,'text':text,
                     'words':[{'start':start,'end':end,'text':text} for _ in range(20)]})
    p['source_transcript']=narration.source_record(p['narration'],caps);core.save_project(p)
    before=core.get_project(p['id']);items=[];offset=0
    while True:
        page=agent_api.execute('narration_read',{'project_id':p['id'],'section':'transcript_overview','offset':offset,'limit':100},None)
        assert len(core.dump(page))<=14000
        assert page['offset']==offset and 'words' not in core.dump(page)
        assert page['items'] and page['items'][0]['index']==offset
        items.extend(page['items'])
        if page['next_offset'] is None:break
        assert page['next_offset']>offset
        offset=page['next_offset']
    assert len(items)==429 and [i['index'] for i in items]==list(range(429))
    assert [i['text'] for i in items]==[c['text'] for c in caps]
    detail=agent_api.execute('narration_read',{'project_id':p['id'],'section':'transcript','offset':155,'limit':1},None)
    assert detail['items'][0]==before['source_transcript']['captions'][155]
    assert core.get_project(p['id'])==before
    assert not narration.read({'project_id':p['id'],'section':'transcript_overview','offset':500})['items']


def test_oversized_single_sentence_never_truncated_or_stalls(voice,monkeypatch):
    p,_=voice;monkeypatch.setattr(core,'api_key',lambda:'')
    p['source_transcript']['captions'][0]['text']='完整文字'*5000;core.save_project(p)
    args={'project_id':p['id'],'section':'transcript_overview','limit':100}
    page=agent_api.execute('narration_read',args,None)
    assert len(page['items'])==1 and page['next_offset']==1
    assert page['items'][0]['text']==p['source_transcript']['captions'][0]['text']
    r=run(p);step=ah.record_step(r,call('narration_read',args),page)
    assert json.loads(ah.result_message(r,step,page))['archived']
    assert 'narration_overview_progress' not in r
    page2=narration.read({**args,'offset':1});assert len(page2['items'])==2 and page2['next_offset'] is None


def test_checkpoint_tracks_delivered_ranges_but_invalidates_changed_source(voice,monkeypatch):
    p,_=voice;monkeypatch.setattr(core,'api_key',lambda:'');r=run(p)
    def read_at(offset,limit):
        args={'project_id':p['id'],'section':'transcript_overview','offset':offset,'limit':limit}
        page=agent_api.execute('narration_read',args,None)
        ah.record_step(r,call('narration_read',args,len(r.get('history_steps',[]))),page)
        return page
    read_at(1,1);progress=ah.current_overview_progress(r,p)
    assert progress['ranges']==[[1,2]] and progress['next_unread_offset']==0
    read_at(0,2);read_at(1,1)
    progress=ah.current_overview_progress(r,p)
    assert progress['delivered_count']==2 and progress['next_unread_offset']==2
    read_at(2,1);r['messages'].append({'role':'assistant','content':'x'*100000})
    assert ah.checkpoint(r)
    fact=json.loads(r['messages'][1]['content'])
    saved=fact['actual_state']['narration_overview_progress']
    assert saved['delivered_count']==3 and saved['next_unread_offset'] is None and saved['current']
    ar.save(r)
    assert ah.read({'project_id':p['id'],'run_id':r['id']})['narration_overview_progress']==saved
    assert not fact['actual_state']['recent_narration_takes']  # Reading is not editing.
    changed=copy.deepcopy(p);changed['source_transcript']['captions'][0]['text']='新识别';core.save_project(changed)
    assert not ah.current_overview_progress(r,changed)['current']
    read_at(0,1)
    assert ah.current_overview_progress(r,changed)['delivered_count']==1
    before=copy.deepcopy(r)
    ah.remember_overview(r,{'section':'transcript_overview'},{'error':'failed'})
    assert r==before


def test_overview_is_read_only_in_all_agent_scopes(voice):
    p,_=voice;spec=next(t for t in agent_api.TOOLS if t['name']=='narration_read')
    assert 'transcript_overview' in spec['inputSchema']['properties']['section']['enum']
    for scope in ('inspect','labels','color','audio','full'):
        r=run(p);r['scope']=scope
        ar.policy(r,'narration_read',{'project_id':p['id'],'section':'transcript_overview'})
    with pytest.raises(ValueError):
        agent_api.execute('narration_read',{'project_id':p['id'],'section':'transcript_overview','limit':0},None)
