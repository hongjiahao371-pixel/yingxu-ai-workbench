import copy
import pytest
from PIL import Image
from backend import core,finishing_reorder as fr,agent_api,agent_runner,sound_design as sd

@pytest.fixture
def pair(tmp_path,monkeypatch):
    core.init();path=tmp_path/'product.png';Image.new('RGB',(1920,1080),'gray').save(path)
    p=core.create_project('whole take reorder',narration='original.wav',voice_duration=12,audio_ranges=[[0,12]],
        assets=[{'id':'a','kind':'image','name':'product','path':str(path),'duration':0,'width':1920,'height':1080,'fingerprint':core.fingerprint(path)}],
        captions=[{'start':0,'end':3,'text':'已校正第一句'},{'start':3,'end':8,'text':'第二句'},{'start':8,'end':12,'text':'第三句'}],
        scenes=[{'id':'s1','asset_id':'a','source_in':0,'frames':90,'exposure':.3},
                {'id':'s2','asset_id':'a','source_in':0,'frames':150,'labels':[{'primary':'产品','secondary':'参数','x':.5,'y':.2,'start':1,'end':4}]},
                {'id':'s3','asset_id':'a','source_in':0,'frames':120}],listening=[],
        voice_compilation={'id':'old','source_fingerprint':'raw','total_frames':360,'mapping':[
            {'take_id':'t1','sentence_id':'c1','source_start':0,'source_end':3,'start':0,'end':3,'speed':1,'gap_after':0},
            {'take_id':'t2','sentence_id':'c2','source_start':10,'source_end':15,'start':3,'end':8,'speed':1,'gap_after':0},
            {'take_id':'t3','sentence_id':'c3','source_start':20,'source_end':24,'start':8,'end':12,'speed':1,'gap_after':0}]})
    p['sound_design']={'origin':'agent_explicit','reference_required':False,'music_bindings':{},
        'cues':[{'scene_id':'s3','offset':.5,'type':'click','gain_db':-18,'reason':'切换','evidence_segments':[]}],
        'music':{'mode':'none'},'timeline_signature':sd.timeline_signature(p),'listening_signature':sd._h([])}
    q=copy.deepcopy(p);q.update(scenes=[],captions=[]);q.pop('sound_design')
    q['voice_compilation'].update(id='new',mapping=[q['voice_compilation']['mapping'][i] for i in (2,0,1)])
    for t,(start,end) in zip(q['voice_compilation']['mapping'],[(0,4),(4,7),(7,12)]):t.update(start=start,end=end)
    monkeypatch.setattr(fr.narration,'compilation_issues',lambda p:[])
    monkeypatch.setattr(fr.production_build,'preflight',lambda p:{'can_prepare':True,'issues':[]})
    return p,q

def test_reorder_keeps_source_layers_and_exact_caption_clock(pair):
    old,new=pair;before=copy.deepcopy((old,new));q,r=fr.prepare(new,old)
    assert (old,new)==before
    assert [s['id'] for s in q['scenes']]==['s3','s1','s2']
    assert q['scenes'][1]['exposure']==.3 and q['scenes'][2]['labels']==old['scenes'][1]['labels']
    assert [(c['start'],c['end'],c['text']) for c in q['captions']]==[(0,4,'第三句'),(4,7,'已校正第一句'),(7,12,'第二句')]
    assert q['sound_design']['cues']==old['sound_design']['cues'] and sd.current_design(q)
    assert q['voice_compilation']==new['voice_compilation'] and r['frame_adjustments']==[]

def test_cross_take_scene_split_preserves_source_in_and_total_frames(pair):
    old,new=pair
    old['scenes']=[{'id':'long','asset_id':'a','source_in':0,'frames':360}];old.pop('sound_design')
    q,r=fr.prepare(new,old)
    assert [s['frames'] for s in q['scenes']]==[120,240]
    assert len({s['id'] for s in q['scenes']})==2
    assert all(s['source_in']==0 for s in q['scenes']) # static images have no media offset
    assert r['pieces'][0]['old_start']==240 and r['pieces'][1]['old_start']==0

def test_label_belongs_to_only_one_fragment_after_split(pair):
    old,new=pair;old.pop('sound_design')
    old['scenes']=[{'id':'long','asset_id':'a','source_in':0,'frames':360,'labels':[{'primary':'只出现一次','start':1,'end':2}]}]
    q,_=fr.prepare(new,old)
    assert q['scenes'][0]['labels']==[] and len(q['scenes'][1]['labels'])==1

def test_new_flash_fragment_is_rejected(pair):
    old,new=pair;old.pop('sound_design')
    old['scenes']=[{'id':'long','asset_id':'a','source_in':0,'frames':241},{'id':'rest','asset_id':'a','source_in':0,'frames':119}]
    with pytest.raises(ValueError,match='碎镜头'):fr.prepare(new,old)

def test_word_timing_moves_at_sample_clock_without_rewriting(pair):
    old,new=pair;old['captions'][0]['words']=[{'start':.121,'end':1.234,'text':'原始字音'}]
    old['sound_design']['timeline_signature']=sd.timeline_signature(old)
    q,_=fr.prepare(new,old)
    assert q['captions'][1]['words'][0]['start']==pytest.approx(4.121)

@pytest.mark.parametrize('defect',['new_scene','production','trim','text','source','missing_take','same_order','locked','privacy','protected','asset','stale_mix','label_cut','caption_cross','cue_tail','settings','suppression'])
def test_unsupported_change_is_atomic_and_explicit(pair,defect):
    old,new=pair
    if defect=='new_scene':new['scenes']=[{'id':'x'}]
    elif defect=='production':new['production']={'origin':'workbench'}
    elif defect=='trim':new['voice_compilation']['mapping'][0]['source_start']+=.1
    elif defect=='text':new['voice_compilation']['mapping'][0]['text']='改字'
    elif defect=='source':new['voice_compilation']['source_fingerprint']='changed'
    elif defect=='missing_take':new['voice_compilation']['mapping'].pop()
    elif defect=='same_order':new['voice_compilation']['mapping']=copy.deepcopy(old['voice_compilation']['mapping'])
    elif defect=='locked':old['scenes'][0]['locked']=True
    elif defect=='privacy':old['scenes'][0]['redactions']={'regions':[{}]}
    elif defect=='protected':old['visual_protection']={'s1':{}}
    elif defect=='asset':new['assets'][0]['excluded']=True
    elif defect=='stale_mix':old['sound_design']['timeline_signature']='old'
    elif defect=='label_cut':
        old.pop('sound_design');old['scenes']=[{'id':'whole','asset_id':'a','source_in':0,'frames':360,'labels':[{'start':1,'end':11}]}]
    elif defect=='caption_cross':old['captions'][0]['end']=4
    elif defect=='cue_tail':old['sound_design']['cues'][0].update(offset=3.99)
    elif defect=='settings':new['music_db']+=1
    else:old['caption_suppression']=[[1,2]]
    before=copy.deepcopy((old,new))
    with pytest.raises(ValueError):fr.prepare(new,old)
    assert (old,new)==before

def test_music_is_not_chopped_and_reordered_with_dialogue(pair):
    old,new=pair
    old['sound_design']['music']={'mode':'segments','segments':[{'asset_id':'bgm','start':0,'end':12,'source_in':10,'gain_db':-18,'fade_in':1,'fade_out':2}]}
    q,_=fr.prepare(new,old)
    assert q['sound_design']['music']==old['sound_design']['music']

def test_listening_identity_and_duration_preserved(pair):
    old,new=pair
    old.pop('sound_design');old['voice_duration']=22;old['voice_compilation']['total_frames']=660
    old['voice_compilation']['mapping'][2].update(start=18,end=22)
    test={'start':8,'end':18,'asset_id':'a','source_in':2,'gain_db':0,'product':'SE'}
    old['listening']=[test];old['captions'][2].update(start=18,end=22)
    old['scenes'].insert(2,{'id':'test','asset_id':'a','source_in':0,'frames':300})
    new['voice_duration']=22;new['voice_compilation']['total_frames']=660;new['listening']=[{**test,'start':12,'end':22}]
    q,r=fr.prepare(new,old)
    assert [s['id'] for s in q['scenes']]==['s3','s1','s2','test']
    assert q['listening']==new['listening'] and q['scenes'][-1]['frames']==300
    new['listening'][0]['gain_db']=3
    with pytest.raises(ValueError,match='试听音源'):fr.prepare(new,old)

def test_api_dry_run_scope_and_revision(pair,monkeypatch):
    old,new=pair;core.save_project(new)
    monkeypatch.setattr(fr,'source_version',lambda *args:(old,'history'))
    args={'project_id':new['id'],'expected_revision':new['revision'],'source_revision':0}
    before=core.get_project(new['id']);r=fr.reorder(args)
    assert r['dry_run'] and core.get_project(new['id'])==before
    r=agent_api.execute('finishing_reorder',dict(args,dry_run=False),None)
    assert r['revision']==1 and len(core.get_project(new['id'])['scenes'])==3
    with pytest.raises(ValueError,match='版本冲突'):fr.reorder(args)
    for scope in ('inspect','labels','audio','color'):
        assert 'finishing_reorder' not in {t['function']['name'] for t in agent_runner.tool_defs(scope)}
    assert 'finishing_reorder' in {t['function']['name'] for t in agent_runner.tool_defs('full')}

def test_native_compile_repair_and_render_preserves_audio_and_picture_order(tmp_path):
    import numpy as np
    import soundfile as sf
    import cv2
    from backend import narration,production_build,render
    from test_narration import Task
    core.init();source=tmp_path/'voice.wav'
    pcm=np.random.default_rng(7).normal(0,.03,6*48000).astype('float32');sf.write(source,pcm,48000,subtype='FLOAT')
    caps=[{'start':i*2,'end':i*2+1.8,'text':t} for i,t in enumerate(['这是第一款产品的实际说明','这是第二款产品的实际说明','这是最后一款产品的说明'])]
    p=core.create_project('实际改序渲染',narration=str(source),voice_duration=6,script='\n'.join(c['text'] for c in caps),auto_sfx=False)
    p['source_transcript']=narration.source_record(source,caps)
    for i,color in enumerate(('red','green','blue')):
        path=tmp_path/(color+'.png');Image.new('RGB',(1920,1080),color).save(path)
        p['assets'].append({'id':f'a{i}','kind':'image','name':color,'path':str(path),'duration':0,'width':1920,'height':1080,'fingerprint':core.fingerprint(path)})
    core.save_project(p)
    takes=[{'take_id':f't{i}','sentence_id':f'line{i}','source_start':i*2,'source_end':i*2+1.8,'gap_after':0} for i in (2,0,1)]
    narration.save_plan({'project_id':p['id'],'expected_revision':0,'takes':takes,'inserts':[]})
    narration.compile_voice(p['id'],Task(),1);old=core.get_project(p['id'])
    old['scenes']=[{'id':f's{i}','asset_id':f'a{i}','source_in':0,'frames':54} for i in (2,0,1)];core.save_project(old)
    prior_audio,_=sf.read(old['voice_compilation']['path'],dtype='float32',always_2d=True)
    args={'project_id':p['id'],'expected_revision':old['revision'],'operations':[{'op':'move_take','take_id':'t2','after_take_id':'t1'}],'reset_timeline':True,'finalize':True}
    result=narration.patch_plan(args);narration.compile_voice(p['id'],Task(),result['revision']);new=core.get_project(p['id'])
    q,report=fr.prepare(new,old);core.commit_change(new,q,'tested finishing reorder')
    after_audio,_=sf.read(q['voice_compilation']['path'],dtype='float32',always_2d=True)
    np.testing.assert_array_equal(after_audio,np.concatenate([prior_audio[86400:172800],prior_audio[172800:259200],prior_audio[:86400]]))
    assert [s['asset_id'] for s in q['scenes']]==['a0','a1','a2'] and report['frame_adjustments']==[]
    production_build.prepare(q['id'],Task(),q['revision'])
    exported=render.render_project(q['id'],Task())
    video=cv2.VideoCapture(exported['path'])
    try:
        for second,channel in ((.7,2),(2.5,1),(4.3,0)):
            video.set(cv2.CAP_PROP_POS_MSEC,second*1000);ok,frame=video.read();assert ok
            assert int(np.argmax(frame[200:400,200:400].mean(axis=(0,1))))==channel
    finally:video.release()
