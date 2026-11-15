import base64,copy,io,json
from pathlib import Path
import numpy as np
import pytest,soundfile as sf
from backend import core,agent_api,sound_design as sd,render,production_build as build,agent_runner as ar
from test_agent_runner import response,wait
from test_workbench import Dummy,client


@pytest.fixture
def p(tmp_path):
    p=core.create_project('Sound tools',voice_duration=16,music_db=0)
    t=np.arange(16*48000)/48000
    for name,freq in [('voice',300),('musicA',600),('musicB',900),('test',1200)]:
        file=tmp_path/(name+'.wav');sf.write(file,np.column_stack([.1*np.sin(2*np.pi*freq*t)]*2),48000,subtype='FLOAT')
        if name=='voice':p['narration']=str(file)
        else:p['assets'].append({'id':name,'path':str(file),'kind':'audio','name':name,'duration':16})
    p['audio_ranges']=[[0,16]]
    p['scenes']=[{'id':key,'frames':frames,'title':'','text':'','asset_id':'picture','source_in':0} for key,frames in [('a',90),('listen',300),('b',90)]]
    p['listening']=[{'asset_id':'test','source_in':1,'start':3,'end':13,'product':'test','gain_db':0}]
    core.save_project(p);return p


def plan(p,**kw):
    return {'project_id':p['id'],'expected_revision':p['revision'],'cues':[{'scene_id':'a','offset':.5,'type':'pop','gain_db':-12,'reason':'重点出现'}],
            'music':{'mode':'segments','segments':[{'asset_id':'musicA','start':0,'end':3},{'asset_id':'musicB','start':13,'end':16,'source_in':2}]},**kw}


def call(name,args):return agent_api.execute(name,args,None)


def test_explicit_plan_atomic_dry_run_stale_and_locked(p):
    assert call('sound_plan',plan(p,dry_run=True))['can_apply'];assert core.get_project(p['id'])['revision']==0
    invalid=plan(p);invalid['music']['segments'][1]['asset_id']='missing'
    with pytest.raises(ValueError):call('sound_plan',invalid)
    assert core.get_project(p['id'])['revision']==0
    result=call('sound_plan',plan(p));q=core.get_project(p['id'])
    assert q['revision']==1 and result['music_segments']==2 and sd.current_design(q) and not q['auto_sfx']
    assert q['narration']==p['narration'] and q['listening']==p['listening']
    with pytest.raises(ValueError):call('sound_plan',plan(p))
    q['listening'][0]['source_in']=2;assert sd.current_design(q) is None
    q=core.get_project(p['id']);q['production']={'origin':'workbench'};core.save_project(q)
    with pytest.raises(ValueError,match='production_release'):call('sound_plan',plan(q))


def test_suspend_edit_picture_restore_preserves_cues_and_music(p):
    call('sound_plan',plan(p));q=core.get_project(p['id']);old=copy.deepcopy(q['sound_design'])
    args=dict(project_id=p['id'],expected_revision=q['revision'],action='suspend',cues=[])
    assert call('sound_plan',dict(args,dry_run=True))['suspended'] and core.get_project(p['id'])==q
    call('sound_plan',args);s=core.get_project(p['id'])
    assert not s.get('sound_design') and s['suspended_sound_design']==old
    assert call('sound_read',dict(project_id=p['id']))['suspended_design']==old
    s['scenes'][0]['source_in']=5;s['scenes'][0]['asset_id']='new-picture';core.save_project(s)
    call('sound_plan',dict(project_id=p['id'],expected_revision=s['revision'],action='restore',cues=[]))
    restored=core.get_project(p['id'])
    assert sd.current_design(restored) and not restored.get('suspended_sound_design')
    assert restored['sound_design']['cues']==old['cues'] and restored['sound_design']['music']==old['music']


def test_restore_revalidates_cue_ids_and_does_not_overwrite_new_plan(p):
    call('sound_plan',plan(p));q=core.get_project(p['id'])
    call('sound_plan',dict(project_id=p['id'],expected_revision=q['revision'],action='suspend',cues=[]))
    s=core.get_project(p['id']);s['scenes'][0]['id']='changed';core.save_project(s);before=copy.deepcopy(s)
    with pytest.raises(ValueError):call('sound_plan',dict(project_id=p['id'],expected_revision=s['revision'],action='restore',cues=[]))
    assert core.get_project(p['id'])==before
    with pytest.raises(ValueError,match='同时'):call('sound_plan',dict(project_id=p['id'],expected_revision=s['revision'],action='suspend',cues=[],music={'mode':'none'}))


def test_display_caption_correction_preserves_valid_sound_and_audio_samples(p,tmp_path):
    from backend import caption_refine as cr
    p['captions']=[dict(start=0,end=2,text='五感悬浮')];core.save_project(p)
    call('sound_plan',plan(p));q=core.get_project(p['id']);before=copy.deepcopy(q)
    first=tmp_path/'before';first.mkdir();render.audio_mix(q,Dummy(),first)
    cr.refine(dict(project_id=p['id'],expected_revision=q['revision'],dry_run=False,reflow=False,replacements=[dict(index=0,expected_text='五感悬浮',text='无感悬浮')]))
    after=core.get_project(p['id']);assert sd.current_design(after)
    second=tmp_path/'after';second.mkdir();render.audio_mix(after,Dummy(),second)
    assert (first/'mix.wav').read_bytes()==(second/'mix.wav').read_bytes()
    assert after['sound_design']['cues']==before['sound_design']['cues'] and after['sound_design']['music']==before['sound_design']['music']


def test_caption_edit_does_not_resurrect_unrelated_stale_sound(p):
    from backend import caption_refine as cr
    p['captions']=[dict(start=0,end=2,text='旧字幕')];core.save_project(p)
    call('sound_plan',plan(p));q=core.get_project(p['id']);q['scenes'][0]['asset_id']='changed';core.save_project(q)
    assert not sd.current_design(q)
    changed,_=cr.build(q,dict(reflow=False,replacements=[dict(index=0,expected_text='旧字幕',text='新字幕')]))
    assert not sd.current_design(changed) and changed['sound_design']==q['sound_design']


@pytest.mark.parametrize('change',[{'start':2,'end':5},{'source_in':15},{'fade_in':4},{'gain_db':True},{'end':float('nan')}])
def test_invalid_segments(p,change):
    args=plan(p);args['music']['segments'][1].update(change)
    with pytest.raises(ValueError):call('sound_plan',args)
    assert core.get_project(p['id'])['revision']==0


def test_music_length_error_identifies_failed_segment_and_preserves_saved_plan(p):
    call('sound_plan',plan(p));saved=core.get_project(p['id'])
    invalid=plan(saved);invalid['music']['segments'][1]['source_in']=15
    with pytest.raises(ValueError,match='长度不足') as caught:call('sound_plan',invalid)
    message=str(caught.value)
    assert '配乐片段 2' in message and 'musicB' in message
    assert '需要 3.000 秒' in message and '入点 15.000 秒' in message
    assert '剩余 1.000 秒' in message and '本批声音方案未保存' in message
    assert core.get_project(p['id'])==saved


def test_cue_tail_cannot_enter_listening(p):
    for key,offset in [('a',2.95),('listen',0),('listen',9.99)]:
        with pytest.raises(ValueError,match='试听'):call('sound_plan',plan(p,cues=[{'scene_id':key,'offset':offset,'type':'chime','gain_db':-12}]))


def test_real_segment_mix_placements_and_untouched_recording(p,tmp_path):
    call('sound_plan',plan(p));q=core.get_project(p['id']);dest=tmp_path/'mix';dest.mkdir()
    output=render.audio_mix(q,Dummy(),dest)
    voice,sr=sf.read(dest/'stem_voice.wav');music,_=sf.read(dest/'stem_music.wav');effects,_=sf.read(dest/'stem_sfx.wav')
    for stem in (voice,music,effects):assert not np.any(stem[3*sr:13*sr])
    # Music ducking is .35 at voice activity; frequencies must follow selected assets.
    for time,freq in [(1,600),(14,900)]:
        sample=music[time*sr:(time+1)*sr,0];bins=abs(np.fft.rfft(sample));assert np.argmax(bins)==freq
        assert np.max(abs(sample))==pytest.approx(.035,abs=1e-5)
    assert np.any(effects[int(.5*sr):int(.7*sr)]) and not np.any(effects[:int(.5*sr)]) and not np.any(effects[int(.7*sr):])
    mix,_=sf.read(output);original,_=sf.read(next(a['path'] for a in p['assets'] if a['id']=='test'))
    assert np.max(abs(mix[3*sr+144:13*sr-144]-original[sr+144:11*sr-144]))<2e-7
    check=json.loads((dest/'audio_checks.json').read_text('utf8'));assert check['other_stems_silent']


def test_none_selected_and_changed_audio_source(p,tmp_path):
    p['music']=p['assets'][0]['path'];core.save_project(p)
    call('sound_plan',plan(p,cues=[],music={'mode':'none'}));q=core.get_project(p['id'])
    folder=tmp_path/'silent';folder.mkdir();render.audio_mix(q,Dummy(),folder)
    assert not np.any(sf.read(folder/'stem_music.wav')[0]) and not np.any(sf.read(folder/'stem_sfx.wav')[0])
    call('sound_plan',plan(q));q=core.get_project(p['id']);assert sd.current_design(q)
    Path(q['assets'][0]['path']).write_bytes(b'changed');assert sd.current_design(q) is None
    with pytest.raises(ValueError,match='过期'):render.audio_mix(q,Dummy(),folder)


def test_audio_evidence_levels_and_bounded_sources(p):
    data=call('sound_audition',{'project_id':p['id'],'source':'asset','asset_id':'musicA','start':1,'seconds':.2,'gain_db':-6})
    samples,sr=sf.read(io.BytesIO(base64.b64decode(data['audio']['data'])))
    assert len(samples)==9600 and sr==48000
    assert data['peak_dbfs']==pytest.approx(-26,abs=.001) and data['rms_dbfs']==pytest.approx(-29.01,abs=.001)
    for kind in sd.KINDS:
        assert call('sound_audition',{'project_id':p['id'],'source':'effect','effect':kind})['audio']['mimeType']=='audio/wav'
    for extra in ({'asset_id':'missing'},{'start':16},{'seconds':31},{'source':'reference'}):
        with pytest.raises(ValueError):call('sound_audition',{'project_id':p['id'],'source':'asset','asset_id':'musicA',**extra})
    assert call('sound_read',{'project_id':p['id'],'section':'reference_summary'})['available'] is False
    assert call('sound_read',{'project_id':p['id'],'section':'assets','limit':1})['next_offset']==1


def test_agent_audio_scope_and_actual_replay_link(p,monkeypatch):
    monkeypatch.setattr(core,'provider_config',lambda:{'model':'test','base_url':'https://example.invalid','timeout':1})
    calls=[response('sound_plan',plan(p)),response('sound_audition',{'project_id':p['id'],'source':'effect','effect':'pop'},'audio'),{'content':'请回听实际效果。'}]
    monkeypatch.setattr(ar,'request_model',lambda *a:(calls.pop(0),{}))
    run=ar.start(p['id'],{'instruction':'按动作安排音效','scope':'audio','request_limit':3},None);result=wait(run['id'])
    assert result['status']=='review' and core.get_project(p['id'])['revision']==1
    event=next(e for e in result['events'] if e['kind']=='audio')
    assert client.get(event['url']).content[:4]==b'RIFF'
    assert '不具备音频听辨证据' in result['messages'][-2]['content']
    assert all('UklGR' not in m.get('content','') for m in result['messages'])
    for scope in ('inspect','labels','color'):
        with pytest.raises(ValueError):ar.policy({'scope':scope,'project_id':p['id']},'sound_plan',plan(p))
    assert 'production_release' in {t['function']['name'] for t in ar.tool_defs('audio')}
