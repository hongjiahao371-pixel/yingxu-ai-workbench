import copy,json
from pathlib import Path
import pytest
from PIL import Image
from backend import core,storyboard as sb,storyboard_focus as focus,agent_api,agent_overviews,agent_history as ah,agent_progress as ap,narration_focus
from test_storyboard import project,assignment,assign
from test_agent_progress import p,note


def test_next_continues_saved_work_without_mutating(project):
    assign(project,[assignment('u0001')]);before=core.get_project(project['id'])
    r=agent_api.execute('storyboard_read',{'project_id':project['id'],'section':'next'},None)
    assert r['assigned']==1 and r['remaining']==1 and r['items'][0]['id']=='u0002'
    assert core.get_project(project['id'])==before
    assign(before,[assignment('u0002','b')])
    assert not sb.read({'project_id':project['id'],'section':'next'})['items']


def test_next_revisits_changed_source_and_stale_timeline(project):
    assign(project);q=core.get_project(project['id'])
    Image.new('RGB',(701,399),'red').save(q['assets'][0]['path'])
    r=sb.read({'project_id':q['id'],'section':'next'})
    assert r['remaining']==2
    q['captions'][0]['text']='changed';core.save_project(q)
    r=sb.read({'project_id':q['id'],'section':'next'})
    assert r['stale'] and r['remaining']==2


def test_next_batch_never_loads_entire_film(project):
    rows=[dict(sb.units(project)[0],id=f'u{i:04}') for i in range(150)]
    r=focus.next_batch(project,rows,{'stale':False,'timeline_changed':False},100)
    assert len(r['items'])==8 and r['remaining']==150


@pytest.mark.parametrize('starts,expected', [([1,2],(4,2)),([1,8],(6,0))])
def test_reuse_measures_real_overlap_not_just_count(project,starts,expected):
    project['assets'][0].update(kind='video',duration=20);core.save_project(project)
    assign(project,[assignment('u0001',start=starts[0]),assignment('u0002',start=starts[1])])
    before=core.get_project(project['id'])
    r=sb.read({'project_id':project['id'],'section':'reuse'})['items'][0]
    assert (r['unique_source_seconds'],r['overlap_reuse_seconds'])==expected
    assert r['selected_seconds']==6 and r['uses']==2
    assert core.get_project(project['id'])==before


def test_static_images_have_no_fictional_source_seconds(project):
    assign(project);r=sb.read({'project_id':project['id'],'section':'reuse'})['items'][0]
    assert r['unique_source_seconds'] is None and r['overlap_reuse_seconds'] is None
    Image.new('RGB',(703,400),'red').save(project['assets'][0]['path'])
    result=sb.read({'project_id':project['id'],'section':'reuse'})
    assert not result['items'] and result['invalid_count']==2


def test_hundreds_of_reuses_are_bounded_without_losing_actual_totals(project):
    a=project['assets'][0];a.update(kind='video',duration=20)
    rows=[dict(sb.units(project)[0],id=f'u{i:04}',start=i*3,end=(i+1)*3) for i in range(500)]
    project['storyboard']={'assignments':{u['id']:{**assignment(u['id']), 'fingerprint':core.fingerprint(a['path'])} for u in rows}}
    r=focus.reuse(project,rows,{})
    assert len(core.dump(r))<11000
    item=r['items'][0]
    assert item['uses']==500 and item['overlap_reuse_seconds']==1497
    assert len(item['selections'])==12 and item['omitted_selections']==488


def test_visual_search_only_uses_fresh_observations_and_keeps_index(project):
    from backend import visual_observation
    sb.record_observation(project['id'],'b',0,'包装上可读型号 ABC，静止画面','test','run')
    assert agent_overviews.assets(project,{'query':'abc','has_observations':True})['total']==0
    view={'asset_id':'b','objects':[{'kind':'包装','appearance':'白色纸箱','visible_text':['ABC']}],'composition':'居中'}
    observed=visual_observation.parse(json.dumps({'views':[view]}),['b'])
    sb.record_observation(project['id'],'b',0,visual_observation.summary(observed),'test','run',structured=observed)
    result=agent_overviews.assets(project,{'query':'abc','has_observations':True})
    assert result['total']==1 and result['items'][0]['index']==1
    assert result['items'][0]['observation_count']==1
    assert agent_overviews.assets(project,{'has_observations':False})['items'][0]['id']=='a'
    Image.new('RGB',(703,400),'red').save(project['assets'][1]['path'])
    assert agent_overviews.assets(project,{'query':'abc'})['total']==0
    assert agent_overviews.assets(project,{'has_observations':False})['total']==2


def test_visual_filter_cannot_be_silently_ignored(project):
    with pytest.raises(ValueError):agent_api.execute('project_read',{'project_id':project['id'],'section':'assets','has_observations':True},None)
    with pytest.raises(ValueError):agent_overviews.assets(project,{'has_observations':'false'})


def test_listening_notes_invalidate_when_edit_changes_but_asset_does_not(p):
    note(p,phase='listening',take_ids=[],asset_ids=['asset1'])
    assert ap.read({'project_id':p['id']})['items'][0]['current']
    p['narration_draft']['inserts']=[{'after_take_id':'t1','asset_id':'asset1','source_in':2}];core.save_project(p)
    assert not ap.read({'project_id':p['id']})['items'][0]['current']


def test_checkpoint_contains_next_batch_and_bounded_indices(project,monkeypatch):
    # Only checkpoint presence is exercised; no fabricated media compilation is exported.
    project['voice_compilation']={'id':'test-only'};core.save_project(project)
    assign(project,[assignment('u0001')]);p=core.get_project(project['id'])
    reviews=[{'id':str(i)} for i in range(60)]
    monkeypatch.setattr(narration_focus,'review_index',lambda p:reviews)
    r={'id':core.uid(),'project_id':p['id'],'scope':'full','instruction':'完成整片','status':'stopped','requests':1,'request_limit':None,
       'created':core.now(),'observed_revision':p['revision'],'pending':[],'inflight':None,'messages':[{'role':'system','content':'规则'},{'role':'user','content':'完成整片'},{'role':'assistant','content':'x'*100000}]}
    assert ah.checkpoint(r)
    fact=json.loads(r['messages'][1]['content'])
    actual=fact['actual_state']
    assert actual['source_review_count']==60 and len(actual['available_source_reviews'])==12
    assert actual['storyboard_focus']['items'][0]['id']=='u0002'
    assert actual['storyboard_focus']['assigned']==1
