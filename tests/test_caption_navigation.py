import copy
import pytest
from backend import core,agent_api,agent_project_read as reader
from backend.agent_read_progress import advice

@pytest.fixture
def project():
    core.init();p=core.create_project('字幕分页')
    p['captions']=[{'start':i*2,'end':i*2+1.5,'text':f'第{i}段显示字幕',
                    'words':[{'text':'原字','start':i*2,'end':i*2+.1}]*300} for i in range(220)]
    p['voice_compilation']={'mapping':[{'take_id':f't{i}','start':i*2,'end':i*2+1.6} for i in range(220)]}
    core.save_project(p);return p

def test_overview_preserves_text_index_and_source_take_without_word_payload(project):
    out=agent_api.execute('project_read',{'project_id':project['id'],'section':'caption_overview','offset':20,'limit':20},None)
    assert len(out['items'])==20 and out['next_offset']==40
    assert out['items'][0]=={'index':20,'start':40,'end':41.5,'text':'第20段显示字幕','take_ids':['t20']}
    assert len(core.dump(out))<5000 and 'words' not in out['items'][0]
    assert core.get_project(project['id'])==project

def test_filtered_page_indices_still_point_to_original_captions(project):
    out=agent_api.execute('project_read',{'project_id':project['id'],'section':'caption_overview','query':'第21','limit':2},None)
    assert [r['index'] for r in out['items']]==[21,210] and out['next_offset']==2
    rest=reader.caption_overview(project,{'query':'第21','offset':2,'limit':20})
    assert [r['index'] for r in rest['items']]==list(range(211,220))

def test_caption_overview_rejects_asset_only_filters(project):
    with pytest.raises(ValueError):agent_api.execute('project_read',{'project_id':project['id'],'section':'caption_overview','kind':'video'},None)

def test_changed_display_text_is_returned_without_stale_cache(project):
    project['captions'][0]['text']='完整校正文字';core.save_project(project)
    assert reader.caption_overview(project,{'limit':1})['items'][0]['text']=='完整校正文字'

def test_repeat_advice_does_not_change_project_result_or_request_limit():
    r={'scope':'full','observed_revision':1,'request_limit':None};result={'revision':1,'items':[]};original=copy.deepcopy(result)
    a={'section':'caption_overview','offset':0,'limit':20}
    assert advice(r,'project_read',a,result) is None
    assert advice(r,'project_read',dict(a,limit=100),result) is None
    assert advice(r,'project_read',a,result)['same_page_reads']==3
    assert r['request_limit'] is None and result==original
    assert advice(r,'project_read',dict(a,offset=20),result) is None
    assert advice(r,'project_read',a,dict(result,revision=2)) is None

@pytest.mark.parametrize('scope',['inspect','labels','audio','color'])
def test_other_scopes_never_receive_edit_pressure(scope):
    r={'scope':scope}
    for _ in range(8):assert advice(r,'content_audit',{}, {'revision':0}) is None
    assert 'caption_read_progress' not in r

def test_errors_and_unrelated_reads_do_not_count_as_same_caption_page():
    r={'scope':'full'}
    for _ in range(8):
        assert advice(r,'project_read',{'section':'assets'},{'revision':0}) is None
        assert advice(r,'content_audit',{}, {'error':'failure'}) is None
    assert 'caption_read_progress' not in r

def test_read_advice_state_is_bounded_and_serializable():
    r={'scope':'full'}
    for i in range(300):advice(r,'content_audit',{'offset':i},{'revision':1})
    assert len(r['caption_read_progress']['pages'])==64
    assert core.dump(r)
