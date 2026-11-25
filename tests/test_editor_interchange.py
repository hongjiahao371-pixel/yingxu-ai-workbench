import copy,json
from pathlib import Path
import numpy as np
import pytest,soundfile as sf
import opentimelineio as otio
from defusedxml import ElementTree as ET
from backend import core,media,agent_api,editor_interchange as bridge,project_transfer
from backend.intelligence import make_scene

class Task:
    id='interchange-test';process=None
    def check(self):pass
    def update(self,*args):pass

@pytest.fixture
def project(tmp_path):
    core.init()
    video=tmp_path/'产品 测试 & 片源.mp4'
    media.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','color=c=blue:s=320x180:r=24:d=6','-c:v','libx264','-pix_fmt','yuv420p',video])
    voice=tmp_path/'录音.wav';wave=np.repeat([.1,.2,.3],48000);sf.write(voice,np.column_stack([wave,wave]),48000,subtype='FLOAT')
    p=core.create_project('中文交接 & 双机',audio_mode='mixed',mix_path=str(voice),auto_sfx=False,width=1920,height=1080)
    p['assets']=[{'id':'v','name':video.name,'kind':'video','path':str(video),'tags':[],**media.probe(video)}]
    p['scenes']=[make_scene({'frames':60,'text':''},'v',1.25),make_scene({'frames':30,'text':''},'v',4)]
    p['captions']=[{'start':0,'end':1.5,'text':'原片与字幕'},{'start':1.5,'end':3,'text':'第二句'}];core.save_project(p)
    return p

@pytest.mark.parametrize('target',['premiere','resolve','jianying','otio'])
def test_export_import_real_media_and_cuts(project,target):
    p=project;before=copy.deepcopy(p)
    out=bridge.export_project(p['id'],Task(),0,target)
    assert Path(out['path']).is_file() and out['roundtrip_verified'] and not out['application_verified']
    assert Path(out['caption_file']).read_text('utf-8-sig').count('-->')==2
    args={'project_id':p['id'],'path':out['path'],'captions_path':out['caption_file']}
    report=bridge.inspect_import(args)
    assert report['can_import'],report['issues']
    assert report['fps']==30 and report['frames']==90 and report['width']==1920
    assert [v['source_in'] for v in report['video']]==pytest.approx([1.25,4],abs=1/30 if target in ('premiere','resolve') else 1e-6)
    imported=bridge.import_project({**args,'inspection_token':report['inspection_token']},Task())
    q=core.get_project(imported['project_id']);assert q['id']!=p['id']
    assert [s['frames'] for s in q['scenes']]==[60,30]
    assert q['captions']==p['captions'] and q['auto_sfx'] is False
    samples,sr=sf.read(q['mix_path']);assert sr==48000 and len(samples)==144000
    assert np.allclose(samples[:48000],.1,atol=1e-6)
    assert np.allclose(samples[96000:],.3,atol=1e-6)
    assert core.get_project(p['id'])==before
    if target in ('premiere','resolve'):
        root=ET.parse(out['path']);assert root.getroot().tag=='xmeml'
        assert root.findtext('.//sequence/media/video/format/samplecharacteristics/width')=='1920'

def write_otio(path,video,audio):
    rt=otio.opentime.RationalTime;tr=otio.opentime.TimeRange
    t=otio.schema.Timeline(name='external',global_start_time=rt(0,30))
    v=otio.schema.Track(kind='Video');v.append(otio.schema.Gap(source_range=tr(rt(0,30),rt(30,30))))
    v.append(otio.schema.Clip(media_reference=otio.schema.ExternalReference(target_url=video.as_uri()),source_range=tr(rt(60,30),rt(60,30))));t.tracks.append(v)
    for start,source,duration in ((0,0,30),(60,30,30)):
        a=otio.schema.Track(kind='Audio')
        if start:a.append(otio.schema.Gap(source_range=tr(rt(0,30),rt(start,30))))
        a.append(otio.schema.Clip(media_reference=otio.schema.ExternalReference(target_url=audio.as_uri()),source_range=tr(rt(source,30),rt(duration,30))));t.tracks.append(a)
    otio.adapters.write_to_file(t,str(path));return t

def test_external_gaps_audio_offsets_and_overlap_are_real(project,tmp_path):
    path=tmp_path/'external.otio';p=project;t=write_otio(path,Path(p['assets'][0]['path']),Path(p['mix_path']))
    args={'path':str(path)};r=bridge.inspect_import(args);assert r['can_import']
    result=bridge.import_project({**args,'inspection_token':r['inspection_token']},Task());q=core.get_project(result['project_id'])
    assert [s['frames'] for s in q['scenes']]==[30,60]
    audio,sr=sf.read(q['mix_path']);assert np.allclose(audio[:sr],.1,atol=1e-6) and np.allclose(audio[sr:2*sr],0) and np.allclose(audio[2*sr:],.2,atol=1e-6)
    t.tracks.append(t.tracks[0].deepcopy());otio.adapters.write_to_file(t,str(path))
    bad=bridge.inspect_import({'path':str(path),'ignore_effects':True});assert not bad['can_import'] and any(i['code']=='overlap' for i in bad['issues'])

def test_reject_changed_inspection_missing_media_ambiguous_relink(project,tmp_path):
    out=bridge.export_project(project['id'],Task(),0,'resolve');args={'path':out['path']};r=bridge.inspect_import(args)
    with pytest.raises(ValueError,match='重新检查'):bridge.import_project({**args,'inspection_token':r['inspection_token'],'ignore_effects':True},Task())
    video=Path(project['assets'][0]['path']);video.rename(video.with_suffix('.moved'))
    missing=bridge.inspect_import(args);assert not missing['can_import']
    for name in ('a','b'):
        dest=tmp_path/name;dest.mkdir();(dest/video.name).write_bytes(video.with_suffix('.moved').read_bytes())
    ambiguous=bridge.inspect_import({**args,'search_roots':[str(tmp_path/'a'),str(tmp_path/'b')]})
    assert any(f['status']=='ambiguous' for f in ambiguous['files']) and not ambiguous['can_import']
    ready=bridge.inspect_import({**args,'search_roots':[str(tmp_path/'a')]});assert ready['can_import']

def test_effects_require_explicit_cuts_only_and_speed_still_blocks(project,tmp_path):
    path=tmp_path/'effect.otio';t=write_otio(path,Path(project['assets'][0]['path']),Path(project['mix_path']))
    t.tracks[0][1].effects.append(otio.schema.Effect(name='grade'));otio.adapters.write_to_file(t,str(path))
    assert not bridge.inspect_import({'path':str(path)})['can_import']
    assert bridge.inspect_import({'path':str(path),'ignore_effects':True})['can_import']
    t.tracks[0][1].effects.append(otio.schema.LinearTimeWarp(time_scalar=2));otio.adapters.write_to_file(t,str(path))
    assert not bridge.inspect_import({'path':str(path),'ignore_effects':True})['can_import']

@pytest.mark.parametrize('content',[b'<!DOCTYPE xmeml [<!ENTITY xxe SYSTEM "file:///private">]><xmeml>&xxe;</xmeml>',b'<fcpxml/>'])
def test_xml_not_execute_entities_or_wrong_flavor(tmp_path,content):
    path=tmp_path/'bad.xml';path.write_bytes(content)
    with pytest.raises(Exception):bridge.inspect_import({'path':str(path)})

def test_native_and_encrypted_projects_have_actionable_errors(tmp_path):
    for name in ('edit.prproj','edit.drp'):
        path=tmp_path/name;path.write_text('native')
        with pytest.raises(ValueError,match='Final Cut Pro 7'):bridge.inspect_import({'path':str(path)})
    path=tmp_path/'draft_content.json';path.write_bytes(b'ENCRYPTED-content')
    with pytest.raises(ValueError,match='加密'):bridge.inspect_import({'path':str(path)})

def test_finished_requires_current_full_export_and_no_misleading_native_extensions(project):
    with pytest.raises(ValueError,match='完整成片'):bridge.export_project(project['id'],Task(),0,'premiere','finished')
    with pytest.raises(ValueError,match='模式无效'):bridge.export_project(project['id'],Task(),0,'prproj')
    schemas={t['name']:t for t in agent_api.TOOLS}
    assert {'editor_handoff','editor_import','editor_formats'}<=schemas.keys()
    assert 'prproj' not in schemas['editor_handoff']['inputSchema']['properties']['target']['enum']

def test_ntsc_not_silently_conformed(project,tmp_path):
    path=tmp_path/'ntsc.otio';t=write_otio(path,Path(project['assets'][0]['path']),Path(project['mix_path']))
    t.global_start_time=otio.opentime.RationalTime(0,30000/1001);otio.adapters.write_to_file(t,str(path))
    r=bridge.inspect_import({'path':str(path)});assert not r['can_import'] and any(i['code']=='fps' for i in r['issues'])

def test_independent_fcp7_fixture_preserves_source_timecode_and_tail_gap(project,tmp_path):
    # Authored independently of the exporter: 01:00:00:00 source timecode,
    # 24 fps source on a 30 fps sequence; clip starts after a one-second gap.
    from xml.sax.saxutils import escape
    file=tmp_path/'adobe-like.xml';uri=escape(Path(project['assets'][0]['path']).as_uri())
    file.write_text(f'''<?xml version="1.0"?><!DOCTYPE xmeml><xmeml version="4"><sequence id="sequence-1">
    <name>External sequence</name><duration>120</duration><rate><timebase>30</timebase><ntsc>FALSE</ntsc></rate>
    <media><video><format><samplecharacteristics><width>1280</width><height>720</height></samplecharacteristics></format><track>
    <clipitem id="clip-1"><name>Independent clip</name><rate><timebase>24</timebase><ntsc>FALSE</ntsc></rate><start>30</start><end>90</end><in>24</in><out>72</out>
    <file id="source"><name>Source</name><pathurl>{uri}</pathurl><rate><timebase>24</timebase><ntsc>FALSE</ntsc></rate><duration>144</duration>
    <timecode><rate><timebase>24</timebase><ntsc>FALSE</ntsc></rate><string>01:00:00:00</string><frame>86400</frame><displayformat>NDF</displayformat></timecode><media><video/></media></file>
    </clipitem></track></video><audio/></media></sequence></xmeml>''',encoding='utf8')
    r=bridge.inspect_import({'path':str(file)})
    assert r['can_import'],r['issues']
    assert r['width']==1280 and r['height']==720
    assert r['video'][0]['source_in']==1 and r['video'][0]['start']==1 and r['video'][0]['duration']==2
    assert r['frames']==120
    result=bridge.import_project({'path':str(file),'inspection_token':r['inspection_token']},Task());q=core.get_project(result['project_id'])
    assert [s['frames'] for s in q['scenes']]==[30,60,30]

def test_real_finished_handoff_uses_baked_frames_and_no_duplicate_captions(project):
    from backend import render
    p=project;p['width']=640;p['height']=360;core.save_project(p)
    rendered=render.render_project(p['id'],Task());p=core.get_project(p['id'])
    for target in ('premiere','jianying'):
        out=bridge.export_project(p['id'],Task(),p['revision'],target,'finished')
        r=bridge.inspect_import({'path':out['path']})
        assert r['can_import'],r['issues']
        assert r['captions']==[] and out['captions_baked']
        assert [v['source_in'] for v in r['video']]==[0,2]
        assert all(v['path']==str(Path(rendered['path']).resolve()) for v in r['video'])
    Path(rendered['path']).write_bytes(b'changed')
    with pytest.raises(ValueError,match='成片内容已变化'):bridge.export_project(p['id'],Task(),p['revision'],'resolve','finished')

def test_import_api_inspect_then_background_copy_and_schema_checks(project):
    import time
    from fastapi.testclient import TestClient
    from backend.server import app
    from backend import runtime
    out=bridge.export_project(project['id'],Task(),0,'premiere');args={'project_id':project['id'],'path':out['path']}
    with TestClient(app) as client:
        headers={'X-Workbench':'1'}
        def call(name,arguments):return client.post('/api/agent/call',headers=headers,json={'name':name,'arguments':arguments})
        checked=call('editor_import',args);assert checked.status_code==200,checked.text
        r=checked.json();assert r['can_import']
        assert call('editor_formats',{}).json()['application_verified'] is False
        job=call('editor_import',{**args,'dry_run':False,'inspection_token':r['inspection_token']}).json()
        deadline=time.monotonic()+25
        while time.monotonic()<deadline:
            status=call('job_status',{'job_id':job['job_id']}).json()
            if status['status'] in ('done','error'):break
            time.sleep(.05)
        assert status['status']=='done',status
        result=status['result'];assert result['project_id']!=project['id']
        assert core.get_project(project['id'])==project
        bad=client.post('/api/projects/'+project['id']+'/jobs',headers=headers,json={'kind':'editor_handoff','expected_revision':0,'target':'prproj'})
        assert bad.status_code==400


def imported(path):
    args={'path':str(path)};check=bridge.inspect_import(args)
    assert check['can_import'],check['issues']
    result=bridge.import_project({**args,'inspection_token':check['inspection_token']},Task())
    return core.get_project(result['project_id'])


@pytest.mark.parametrize('target',['premiere','resolve','jianying','otio'])
def test_editable_audio_gaps_overlap_and_repeated_roundtrips(project,tmp_path,target):
    p=project;path=tmp_path/'audio-edits.otio'
    timeline=write_otio(path,Path(p['assets'][0]['path']),Path(p['mix_path']))
    # A third track overlaps the first two, with distinct source offsets.
    rt=otio.opentime.RationalTime;tr=otio.opentime.TimeRange
    track=otio.schema.Track(name='背景音',kind='Audio')
    track.append(otio.schema.Gap(source_range=tr(rt(0,30),rt(15,30))))
    track.append(otio.schema.Clip(name='叠加音频',media_reference=otio.schema.ExternalReference(target_url=Path(p['mix_path']).as_uri()),source_range=tr(rt(30,30),rt(60,30))))
    timeline.tracks.append(track);otio.adapters.write_to_file(timeline,str(path))
    q=imported(path);before=copy.deepcopy(q)
    reference,sr=sf.read(q['mix_path']);assert sr==48000
    for turn in range(2):
        out=bridge.export_project(q['id'],Task(),q['revision'],target,audio_layout='original')
        assert out['audio_tracks']==3 and out['audio_clips']==3
        assert not out['application_verified'] and Path(out['reference_mix']).exists()
        q=imported(out['path']);actual,sr=sf.read(q['mix_path'])
        assert actual.shape==reference.shape and np.allclose(actual,reference,atol=2e-7)
    assert core.get_project(before['id'])==before


@pytest.mark.parametrize('target',['premiere','resolve','jianying','otio'])
def test_workbench_stems_keep_listening_clear_and_reference_outside_timeline(project,tmp_path,target):
    p=project;p.update(audio_mode='narration',narration=p['mix_path'],auto_sfx=True)
    music=tmp_path/'背景音乐.wav';sf.write(music,np.ones((144000,2),np.float32)*.04,48000,subtype='FLOAT')
    p['music']=str(music);p['scenes'][0]['title']='出场'
    listening=tmp_path/'试听.wav';sf.write(listening,np.tile([.02,-.03],(144000,1)),48000,subtype='FLOAT')
    p['assets'].append({'id':'test-audio','name':'试听原录音','path':str(listening),'kind':'audio',**media.probe(listening)})
    p['listening']=[{'asset_id':'test-audio','start':1,'end':2,'source_in':0,'gain_db':0}]
    core.save_project(p)
    out=bridge.export_project(p['id'],Task(),p['revision'],target,audio_layout='stems')
    assert out['audio_tracks']==4 and not out['mastering_applied_to_tracks']
    assert any('母带' in w for w in out['warnings'])
    check=bridge.inspect_import({'path':out['path']});assert check['can_import'],check['issues']
    assert all(Path(a['path'])!=Path(out['reference_mix']) for a in check['audio'])
    folder=Path(out['folder']);stems=[sf.read(folder/f'stem_{role}.wav',dtype='float32')[0] for role in ('voice','music','sfx','listening')]
    assert all(not np.any(stem[48000:96000]) for stem in stems[:3])
    assert np.max(np.abs(stems[3][:48000]))==0 and np.max(np.abs(stems[3][96000:]))==0
    q=imported(out['path']);actual,_=sf.read(q['mix_path'],dtype='float32')
    assert np.allclose(actual,sum(stems),atol=2e-7)


@pytest.mark.parametrize('change',['ranges','duration','mix_bytes','clip_bytes','audio_mode'])
def test_original_audio_recipe_rejects_stale_sound(project,tmp_path,change):
    out=bridge.export_project(project['id'],Task(),0,'otio');q=imported(out['path'])
    if change=='ranges':q['audio_ranges']=[[1,3]]
    elif change=='duration':q['scenes'][0]['frames']-=1
    elif change=='audio_mode':q['audio_mode']='narration'
    elif change=='mix_bytes':Path(q['mix_path']).write_bytes(b'changed')
    else:Path(q['interchange']['editable_audio']['clips'][0]['path']).write_bytes(b'changed')
    core.save_project(q)
    with pytest.raises(ValueError,match='变化|失效'):
        bridge.export_project(q['id'],Task(),q['revision'],'otio',audio_layout='original')


def test_original_audio_after_visual_edit_and_portable_migration(project,tmp_path):
    out=bridge.export_project(project['id'],Task(),0,'otio');q=imported(out['path'])
    q['scenes'][0]['exposure']=.1;core.save_project(q)
    package=project_transfer.package(q['id'],Task(),q['revision'])
    moved=project_transfer.import_package({'folder':package['folder'],'dry_run':False})
    q2=core.get_project(moved['project_id'])
    assert q2['mix_path']!=q['mix_path']
    exported=bridge.export_project(q2['id'],Task(),q2['revision'],'premiere',audio_layout='original')
    q3=imported(exported['path']);a,_=sf.read(q['mix_path']);b,_=sf.read(q3['mix_path'])
    assert np.allclose(a,b,atol=2e-7)


def test_subframe_audio_not_silently_rounded_for_xml(project,tmp_path):
    path=tmp_path/'subframe.otio';t=write_otio(path,Path(project['assets'][0]['path']),Path(project['mix_path']))
    t.tracks[1].insert(0,otio.schema.Gap(source_range=otio.opentime.TimeRange(otio.opentime.RationalTime(0,48000),otio.opentime.RationalTime(37,48000))))
    otio.adapters.write_to_file(t,str(path));q=imported(path)
    with pytest.raises(ValueError,match='非整帧'):
        bridge.export_project(q['id'],Task(),q['revision'],'premiere',audio_layout='original')
    for target in ('otio','jianying'):
        out=bridge.export_project(q['id'],Task(),q['revision'],target,audio_layout='original')
        other=imported(out['path']);a,_=sf.read(q['mix_path']);b,_=sf.read(other['mix_path'])
        assert np.allclose(a,b,atol=2e-7)


def test_mixed_audio_cannot_be_faked_into_stems(project):
    with pytest.raises(ValueError,match='不能分离'):
        bridge.export_project(project['id'],Task(),0,'jianying',audio_layout='stems')
    with pytest.raises(ValueError,match='没有保留'):
        bridge.export_project(project['id'],Task(),0,'resolve',audio_layout='original')


def test_audio_tail_past_last_video_frame_is_not_silently_truncated(project,tmp_path):
    path=tmp_path/'audio-tail.otio';t=write_otio(path,Path(project['assets'][0]['path']),Path(project['mix_path']))
    t.tracks[2].insert(0,otio.schema.Gap(source_range=otio.opentime.TimeRange(otio.opentime.RationalTime(0,48000),otio.opentime.RationalTime(37,48000))))
    otio.adapters.write_to_file(t,str(path))
    r=bridge.inspect_import({'path':str(path)})
    assert not r['can_import'] and any(i['code']=='audio_tail' for i in r['issues'])
