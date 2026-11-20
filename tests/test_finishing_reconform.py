import copy
import pytest
from test_finishing_retime import pair
from backend import finishing_reconform as rc,agent_api,agent_runner,sound_design as sd

GROUPS=[{'old_take_id':'t2','new_take_ids':['t2']}]

def setup(pair):
    old,new=copy.deepcopy(pair)
    new['voice_compilation']['mapping'][1].update(source_start=11.01,source_review_id='verified',reason='complete second reading',end=6.99)
    new['voice_compilation']['mapping'][2].update(start=6.99,end=10.99)
    new['captions']=[{'start':3,'end':6.99,'text':'新原音正确字句'}]
    return old,new

def test_sample_clock_not_rounded_and_corrected_unchanged_text_survives(pair):
    old,new=setup(pair);before=copy.deepcopy(new)
    q,r=rc.prepare(new,old,GROUPS)
    assert q['voice_compilation']==before['voice_compilation']
    assert q['captions'][1]['text']=='新原音正确字句'
    assert q['captions'][2]['start']==6.99
    assert sum(s['frames'] for s in q['scenes'])==330
    assert q['sound_design']['cues'][0]['offset']==pytest.approx(.49)
    assert sd.current_design(q) is not None
    assert new==before

def test_missing_prefix_restored_as_two_real_selections(pair):
    old,new=setup(pair)
    m=new['voice_compilation']['mapping'];m[1].update(source_start=10,source_end=12,end=5)
    second={**m[1],'take_id':'t2b','sentence_id':'c2b','source_start':30,'source_end':33.2,'start':5,'end':8.2}
    m.insert(2,second);m[3].update(start=8.2,end=12.2)
    new.update(voice_duration=12.2,captions=[{'start':3,'end':5,'text':'补回漏句'},{'start':5,'end':8.2,'text':'完整后半句'}])
    new['voice_compilation']['total_frames']=366
    q,r=rc.prepare(new,old,[{'old_take_id':'t2','new_take_ids':['t2','t2b']}])
    assert [s['frames'] for s in q['scenes']]==[90,156,120]
    assert [c['text'] for c in q['captions']]==['第一句','补回漏句','完整后半句','结尾']
    assert q['voice_compilation']['mapping']==m

def test_existing_audio_can_follow_new_evidenced_prefix(pair):
    old,new=setup(pair);m=new['voice_compilation']['mapping']
    m[1].update(source_start=30,source_end=30.2,end=3.2,take_id='intro')
    retained={**old['voice_compilation']['mapping'][1],'start':3.2,'end':8.2}
    m.insert(2,retained);m[3].update(start=8.2,end=12.2)
    new.update(voice_duration=12.2,captions=[{'start':3,'end':8.2,'text':'前缀和保留原句'}]);new['voice_compilation']['total_frames']=366
    q,_=rc.prepare(new,old,[{'old_take_id':'t2','new_take_ids':['intro','t2']}])
    assert q['voice_compilation']['mapping'][2]['source_start']==10

def test_listening_frame_padding_is_not_applied_to_audio(pair):
    old,new=setup(pair)
    old['voice_duration']=22;new['voice_duration']=21
    old['voice_compilation']['total_frames']=660;new['voice_compilation']['total_frames']=630
    old['scenes'].append({'id':'test','asset_id':'a','source_in':0,'frames':300})
    item={'start':12.,'end':22.,'asset_id':'a','source_in':1,'gain_db':0,'product':'SE'}
    old['listening']=[item];new['listening']=[{**item,'start':11.,'end':21.}]
    old['sound_design']['timeline_signature']=sd.timeline_signature(old);old['sound_design']['listening_signature']=sd._h(old['listening'])
    q,_=rc.prepare(new,old,GROUPS)
    assert q['scenes'][-1]['frames']==300
    assert q['voice_compilation']['mapping'][-1]['end']==10.99
    assert q['listening'][0]['end']-q['listening'][0]['start']==10

@pytest.mark.parametrize('defect',['unlisted','group_order','no_evidence','changed_gain','locked','missing_caption','source_changed','existing_scenes'])
def test_refuses_unaccounted_changes_atomically(pair,defect):
    old,new=setup(pair);groups=copy.deepcopy(GROUPS)
    if defect=='unlisted':new['voice_compilation']['mapping'][2]['source_start']+=.1
    elif defect=='group_order':groups[0]['new_take_ids']=['t3','t2']
    elif defect=='no_evidence':new['voice_compilation']['mapping'][1].pop('source_review_id')
    elif defect=='changed_gain':old['listening']=[{'start':8,'end':12,'gain_db':0}];new['listening']=[{'start':7,'end':11,'gain_db':2}]
    elif defect=='locked':old['visual_protection']={'a':1}
    elif defect=='missing_caption':new['captions']=[]
    elif defect=='source_changed':new['voice_compilation']['source_fingerprint']='other'
    else:new['scenes']=[{'id':'other'}]
    a,b=copy.deepcopy(old),copy.deepcopy(new)
    with pytest.raises(ValueError):rc.prepare(new,old,groups)
    assert old==a and new==b

def test_tool_is_full_scope_only():
    for scope in ('inspect','audio','labels','color'):
        assert 'finishing_reconform' not in {t['function']['name'] for t in agent_runner.tool_defs(scope)}
    assert 'finishing_reconform' in {t['function']['name'] for t in agent_runner.tool_defs('full')}
    with pytest.raises(ValueError):agent_api.validate_arguments('finishing_reconform',{'project_id':'p','expected_revision':1,'source_revision':0,'groups':[]})


def test_split_sentence_cannot_leave_audition_between_halves(pair):
    old,new=setup(pair);m=new['voice_compilation']['mapping']
    m[1].update(source_start=10,source_end=12,end=5)
    m.insert(2,{**m[1],'take_id':'t2b','source_start':30,'source_end':32,'start':15,'end':17})
    new['listening']=[{'start':5,'end':15}]
    with pytest.raises(ValueError,match='试听插在修订口播组中间.*t2b'):
        rc.clock_map(old,new,[{'old_take_id':'t2','new_take_ids':['t2','t2b']}])

def test_collapsed_phrase_flagged_without_deleting_audio():
    from backend.narration_local_review import timing_candidates
    from backend.narration_source_checks import findings
    caps=[{'start':0,'end':1,'text':'打开杜比音效','words':[{'start':0,'end':.5,'text':'打开'},*[{'start':.5,'end':.5,'text':t} for t in '杜比音效']]}]
    before=copy.deepcopy(caps)
    assert timing_candidates(caps)[0]['kind']=='collapsed_word_timing_candidate'
    t={'take_id':'x','source_start':0,'source_end':1,'start':0,'end':1}
    assert findings([t],caps)[0]['kind']=='source_collapsed_word_timing_candidate'
    assert caps==before


def gain_pair(pair):
    old=copy.deepcopy(pair[0]);old['voice_duration']=22
    old['voice_compilation']['total_frames']=660
    old['scenes'].append({'id':'test','asset_id':'a','source_in':0,'frames':300})
    old['listening']=[{'start':12.,'end':22.,'asset_id':'a','source_in':1,'gain_db':0,'product':'Q2'}]
    old['sound_design']['timeline_signature']=sd.timeline_signature(old)
    old['sound_design']['listening_signature']=sd._h(old['listening'])
    new=copy.deepcopy(old);new['scenes']=[];new.pop('sound_design')
    new['voice_compilation']['id']='recompiled';new['listening'][0]['gain_db']=-3.71
    gains=[{'index':0,'before_db':0,'after_db':-3.71,'reason':'measured integrated loudness attenuation; preserve signal/noise ratio'}]
    return old,new,gains


def test_explicit_compiled_gain_change_preserves_entire_finished_clock(pair):
    old,new,gains=gain_pair(pair)
    q,r=rc.prepare(new,old,[],gains)
    assert q['voice_compilation']==new['voice_compilation']
    assert q['captions']==old['captions']
    assert [s['frames'] for s in q['scenes']]==[s['frames'] for s in old['scenes']]
    label=q['scenes'][1]['labels'][0];prior=old['scenes'][1]['labels'][0]
    assert {k:v for k,v in label.items() if k not in ('start','end')}=={k:v for k,v in prior.items() if k not in ('start','end')}
    assert label['start']==pytest.approx(prior['start']) and label['end']==pytest.approx(prior['end'])
    assert q['sound_design']['cues']==old['sound_design']['cues']
    assert sd.current_design(q) is not None
    assert r['listening_gains']==gains and q['listening'][0]['gain_db']==-3.71


def test_music_retime_keeps_contiguous_tracks_within_actual_audio(tmp_path):
    import numpy as np
    import soundfile as sf

    wav = tmp_path / 'music.wav'
    sf.write(wav, np.zeros(5*48000, dtype=np.float32), 48000)
    project = {
        'assets': [{'id': 'track', 'kind': 'audio', 'path': str(wav)}],
        'scenes': [{'frames': 285}], 'fps': 30,
    }
    first = {'asset_id': 'track', 'start': 0, 'end': 4, 'source_in': 0,
             'gain_db': -18, 'fade_in': .2, 'fade_out': .3}
    second = dict(first, start=4, end=7, source_in=.5)
    mapped = {0: 0, 4: 5.5, 7: 9.5}
    result, adjustments = rc.retime_music(project, [first,second], mapped.__getitem__)
    assert [(r['start'], r['end']) for r in result]==[(0,5),(5,9.5)]
    assert all(r['source_in'] == prior['source_in'] for r, prior in zip(result,[first,second]))
    assert len(adjustments)==2


@pytest.mark.parametrize('defect',['missing','wrong_before','wrong_after','duplicate','source','duration','speech'])
def test_gain_reconform_cannot_hide_other_edits(pair,defect):
    old,new,gains=gain_pair(pair)
    if defect=='missing':gains=[]
    elif defect=='wrong_before':gains[0]['before_db']=1
    elif defect=='wrong_after':gains[0]['after_db']=-4
    elif defect=='duplicate':gains*=2
    elif defect=='source':new['listening'][0]['source_in']+=1
    elif defect=='duration':new['listening'][0]['end']-=1
    elif defect=='speech':new['voice_compilation']['mapping'][0]['source_end']-=.1
    snapshot=copy.deepcopy(new)
    with pytest.raises(ValueError):rc.prepare(new,old,[],gains)
    assert new==snapshot
