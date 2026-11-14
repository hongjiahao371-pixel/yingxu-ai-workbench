import copy
import pytest
from PIL import Image
from backend import core,finishing_retime as rt,agent_api,agent_runner,sound_design as sd


@pytest.fixture
def pair(tmp_path,monkeypatch):
    core.init()
    path=tmp_path/'product.png';Image.new('RGB',(1920,1080),'gray').save(path)
    p=core.create_project('finished re-timing test',assets=[{'id':'a','kind':'image','name':'product','path':str(path),'duration':0,'width':1920,'height':1080,'fingerprint':core.fingerprint(path)}])
    p.update(audio_mode='narration',narration='original.wav',voice_duration=12,timing_estimated=False,
        captions=[{'start':0.,'end':3.,'text':'第一句'}, {'start':3.,'end':8.,'text':'已校正的第二句'}, {'start':8.,'end':12.,'text':'结尾'}],
        scenes=[{'id':'s1','asset_id':'a','source_in':0,'frames':90,'subtitle':'旧文字'},
                {'id':'s2','asset_id':'a','source_in':0,'frames':150,'labels':[{'primary':'产品','secondary':'参数','x':.5,'y':.2,'start':1.2,'end':4.8}]},
                {'id':'s3','asset_id':'a','source_in':0,'frames':120}],listening=[],audio_ranges=[[0,12]],
        voice_compilation={'id':'old','source_fingerprint':'raw','total_frames':360,'mapping':[
            {'take_id':'t1','sentence_id':'c1','source_start':0.,'source_end':3.,'start':0.,'end':3.,'speed':1,'gap_after':0},
            {'take_id':'t2','sentence_id':'c2','source_start':10.,'source_end':15.,'start':3.,'end':8.,'speed':1,'gap_after':0},
            {'take_id':'t3','sentence_id':'c3','source_start':20.,'source_end':24.,'start':8.,'end':12.,'speed':1,'gap_after':0}]})
    p['sound_design']={'origin':'agent_explicit','reference_required':False,'music_bindings':{},
        'cues':[{'scene_id':'s3','offset':.5,'type':'click','gain_db':-18,'reason':'切换','evidence_segments':[]}],
        'music':{'mode':'none'},'timeline_signature':sd.timeline_signature(p),'listening_signature':sd._h([])}
    core.save_project(p)
    q=copy.deepcopy(p);q.update(scenes=[],voice_duration=11,audio_ranges=[[0,11]])
    q['voice_compilation'].update(id='new',total_frames=330)
    q['voice_compilation']['mapping'][1].update(source_start=11.,end=7.)
    q['voice_compilation']['mapping'][2].update(start=7.,end=11.)
    q['captions']=[{'start':0.,'end':11.,'text':'重新识别会丢失旧错字修正'}]
    q.pop('sound_design')
    monkeypatch.setattr(rt.narration,'compilation_issues',lambda p:[])
    monkeypatch.setattr(rt.production_build,'preflight',lambda p:{'can_prepare':True,'issues':[]})
    return p,q


def test_retains_actual_shots_corrected_captions_and_sound(pair):
    old,new=pair;old_copy=copy.deepcopy(old);new_copy=copy.deepcopy(new)
    q,r=rt.prepare(new,old)
    assert old==old_copy and new==new_copy
    assert r['removed_frames']==30 and r['removed_original']==[10,11]
    assert [s['id'] for s in q['scenes']]==['s1','s2','s3']
    assert [s['frames'] for s in q['scenes']]==[90,120,120]
    assert q['scenes'][1]['labels'][0]['start']==pytest.approx(.2)
    assert q['scenes'][1]['labels'][0]['end']==pytest.approx(3.8)
    assert q['captions'][1]=={'start':3.,'end':7.,'text':'已校正的第二句'}
    assert q['captions'][2]['start']==7
    assert q['sound_design']['cues']==old['sound_design']['cues']
    assert sd.current_design(q) is not None
    assert q['voice_compilation']==new['voice_compilation']
    assert 'production' not in q


def test_retains_actual_production_grades_and_test_title(pair,monkeypatch):
    old,new=pair
    g={'profile':'neutral','rgb_gains':[1,.99,1.01],'brightness':.06,'midtone_delta':.02,'saturation':1.08,'denoise':True,'stabilization':'vidstab'}
    old['production']={'origin':'workbench','plan':{'assets':{'N1':{'grade':g}},'scenes':[
        {'scene_id':s['id'],'asset':'N1','kind':'listening' if i==2 else 'footage','title':'未开杜比音效'} for i,s in enumerate(old['scenes'])]}}
    monkeypatch.setattr(rt.production,'status',lambda *a:{'ready':True})
    q,_=rt.prepare(new,old)
    assert all(s['finishing_grade']==g and s['stabilize'] for s in q['scenes'])
    assert q['finishing_test_titles']=={'s3':'未开杜比音效'}


@pytest.mark.parametrize('defect',['existing_timeline','existing_production','order','tail','fractional','no_trim','locked','privacy','music_setting','source','changed_asset','cross_scene','deleted_label','deleted_caption','cue_in_cut','stale_mix'])
def test_incompatible_changes_rejected_without_mutation(pair,defect):
    old,new=pair
    if defect=='existing_timeline':new['scenes']=[{'id':'new'}]
    elif defect=='existing_production':new['production']={'origin':'workbench'}
    elif defect=='order':new['voice_compilation']['mapping'].reverse()
    elif defect=='tail':new['voice_compilation']['mapping'][1]['source_end']-=.2
    elif defect=='fractional':new['voice_compilation']['mapping'][1]['source_start']=11.01
    elif defect=='no_trim':new['voice_compilation']['mapping'][1]['source_start']=10
    elif defect=='locked':old['scenes'][0]['locked']=True
    elif defect=='privacy':old['scenes'][0]['redactions']={'regions':[{}]}
    elif defect=='music_setting':new['music_db']+=1
    elif defect=='source':new['voice_compilation']['source_fingerprint']='different'
    elif defect=='changed_asset':new['assets'][0]['excluded']=True
    elif defect=='cross_scene':old['scenes'][0]['frames']=105;old['scenes'][1]['frames']=135
    elif defect=='deleted_label':old['scenes'][1]['labels'][0].update(start=0,end=.5)
    elif defect=='deleted_caption':old['captions'][1]['end']=3.5
    elif defect=='cue_in_cut':old['sound_design']['cues'][0].update(scene_id='s2',offset=.2)
    else:old['sound_design']['timeline_signature']='stale'
    a,b=copy.deepcopy(old),copy.deepcopy(new)
    with pytest.raises(ValueError):rt.prepare(new,old)
    assert old==a and new==b


def test_listening_identity_and_complete_duration_required(pair):
    old,new=pair
    item={'start':8,'end':12,'asset_id':'a','source_in':2,'gain_db':0,'product':'SE'}
    old['listening']=[item];new['listening']=[{**item,'start':7,'end':11,'gain_db':3}]
    with pytest.raises(ValueError,match='试听来源'):rt.prepare(new,old)


def test_music_out_point_moves_but_source_continues(pair):
    old,new=pair
    old['sound_design']['music']={'mode':'segments','segments':[{'asset_id':'bgm','start':0,'end':12,'source_in':4,'gain_db':-8,'fade_in':1,'fade_out':2}]}
    q,_=rt.prepare(new,old)
    assert q['sound_design']['music']['segments'][0]=={'asset_id':'bgm','start':0,'end':11,'source_in':4,'gain_db':-8,'fade_in':1,'fade_out':2}


def test_api_dry_run_then_commit_and_stale_revision(pair,monkeypatch):
    old,new=pair;core.save_project(new)
    monkeypatch.setattr(rt.storyboard_retime,'source_version',lambda *args:(old,'history'))
    args={'project_id':new['id'],'expected_revision':new['revision'],'source_revision':0}
    before=core.get_project(new['id'])
    result=rt.retime(args);assert result['dry_run'] and core.get_project(new['id'])==before
    result=rt.retime(dict(args,dry_run=False));assert result['revision']==1
    assert len(core.get_project(new['id'])['scenes'])==3
    with pytest.raises(ValueError,match='版本冲突'):rt.retime(dict(args,dry_run=False))


def test_only_full_scope_and_no_external_version_path(pair):
    for scope in ('inspect','labels','color','audio'):
        assert 'finishing_retime' not in {t['function']['name'] for t in agent_runner.tool_defs(scope)}
    assert 'finishing_retime' in {t['function']['name'] for t in agent_runner.tool_defs('full')}
    args={'project_id':pair[0]['id'],'expected_revision':0,'source_revision':0,'path':'foreign.json'}
    with pytest.raises(ValueError):agent_api.validate_arguments('finishing_retime',args)
    with pytest.raises(ValueError,match='当前项目'):
        agent_runner.policy({'scope':'full','project_id':'other'},'finishing_retime',{k:v for k,v in args.items() if k!='path'})
