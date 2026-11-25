"""Regressions from Premiere 25.3's actual XML readback on 2026-11-24.

The fixture is an unedited client export except for the three media URLs.
It is deliberately independent of our XML writer.
"""
from pathlib import Path
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
import numpy as np
import pytest
import soundfile as sf
from backend import core, media, editor_interchange as bridge
from backend.intelligence import make_scene


class Task:
    id = 'native-fcp-regression'
    process = None
    def check(self): pass
    def update(self, *args): pass


@pytest.fixture
def native(tmp_path):
    core.init()
    content = (Path(__file__).parent/'fixtures/premiere-25.3-stereo.xml').read_text('utf8')
    paths = []
    for fps in (24, 30):
        path = tmp_path/f'产品 {fps} & 100%.mp4'
        media.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                   f'color=c=blue:s=320x180:r={fps}:d=12', '-c:v', 'libx264',
                   '-pix_fmt', 'yuv420p', path])
        content = content.replace(f'SOURCE_{fps}_URI', escape(path.as_uri().replace('file:///', 'file://localhost/')))
        paths.append(path)
    wave = np.zeros((480000, 2), dtype=np.float32)
    wave[:192000, 0] = .1
    wave[192000:336000, 1] = .2
    wave[336000:] = [.12, .24]
    audio = tmp_path/'完整 混音.wav'
    sf.write(audio, wave, 48000, subtype='FLOAT')
    content = content.replace('STEREO_URI', escape(audio.as_uri()))
    path = tmp_path/'premiere-return.xml'
    path.write_text(content, 'utf8')
    return path, wave, paths, audio


def test_native_premiere_roundtrip_keeps_frame_positions_and_channels(native):
    path, expected, _, _ = native
    report = bridge.inspect_import({'path':str(path)})
    assert report['can_import'], report['issues']
    assert report['frames'] == 300
    assert [v['start'] for v in report['video']] == [0, 4, 7]
    assert [v['source_in'] for v in report['video']] == pytest.approx([38/30, 3, 6])
    assert [(r['source_channel'],r['output_channel']) for r in report['audio']] == [(0,0),(1,1)]
    result = bridge.import_project({'path':str(path),'inspection_token':report['inspection_token']},Task())
    q = core.get_project(result['project_id'])
    actual, sr = sf.read(q['mix_path'])
    assert sr == 48000 and actual.shape == expected.shape
    assert np.allclose(actual, expected, atol=2e-7)


def test_native_constant_volume_is_applied_once_per_channel(native):
    path, expected, _, _ = native
    root = ET.parse(path)
    for effect in root.findall('.//audio/track/clipitem/filter/effect'):
        effect.find('parameter/value').text = '0.25'
    root.write(path,encoding='utf-8',xml_declaration=True)
    report = bridge.inspect_import({'path':str(path)})
    assert report['can_import'], report['issues']
    result = bridge.import_project({'path':str(path),'inspection_token':report['inspection_token']},Task())
    actual, _ = sf.read(core.get_project(result['project_id'])['mix_path'])
    assert np.allclose(actual, expected*.25, atol=2e-7)


@pytest.mark.parametrize('target',['premiere','resolve','jianying','otio'])
def test_native_per_channel_gain_survives_editable_handoff(native,target):
    path, expected, _, _ = native
    root=ET.parse(path)
    for effect,gain in zip(root.findall('.//audio/track/clipitem/filter/effect'),(.25,.5)):
        effect.find('parameter/value').text=str(gain)
    root.write(path,encoding='utf-8',xml_declaration=True)
    report=bridge.inspect_import({'path':str(path)})
    imported=bridge.import_project({'path':str(path),'inspection_token':report['inspection_token']},Task())
    q=core.get_project(imported['project_id'])
    assert len(q['interchange']['editable_audio']['clips'])==1
    out=bridge.export_project(q['id'],Task(),q['revision'],target,audio_layout='original')
    assert out['audio_tracks']==1
    report=bridge.inspect_import({'path':out['path']})
    again=bridge.import_project({'path':out['path'],'inspection_token':report['inspection_token']},Task())
    actual,_=sf.read(core.get_project(again['project_id'])['mix_path'])
    assert np.allclose(actual,expected*np.array([.25,.5]),atol=2e-7)


@pytest.mark.parametrize('unsupported',['pan','pan_keyframes','surround','missing_channel'])
def test_unsupported_routing_never_silently_loses_channels(native, unsupported):
    path, _, _, _ = native
    root = ET.parse(path)
    track = root.find('.//audio/track')
    if unsupported == 'pan': track.set('PannerCurrentValue','0.25')
    if unsupported == 'pan_keyframes': track.set('PannerStartKeyframe','-1,0.25,0,0,0,0,0,0')
    if unsupported == 'surround': root.find('.//audio/numOutputChannels').text = '6'
    if unsupported == 'missing_channel': track.find('clipitem/sourcetrack/trackindex').text = '3'
    root.write(path,encoding='utf-8',xml_declaration=True)
    report = bridge.inspect_import({'path':str(path),'ignore_effects':True})
    assert not report['can_import']
    assert any(i['code']=='channels' and i['blocking'] for i in report['issues'])


def test_export_windows_paths_and_stereo_routes_are_premiere_compatible(native):
    _, _, paths, audio = native
    p = core.create_project('Stereo & Unicode',audio_mode='mixed',mix_path=str(audio),auto_sfx=False)
    p['assets'] = [{'id':'v','name':paths[0].name,'kind':'video','path':str(paths[0]),'tags':[],**media.probe(paths[0])}]
    p['scenes'] = [make_scene({'frames':300,'text':''},'v',0)]
    core.save_project(p)
    out = bridge.export_project(p['id'],Task(),0,'premiere')
    root = ET.parse(out['path'])
    assert all(x.text.startswith('file://localhost/') for x in root.findall('.//pathurl'))
    assert '%25' in root.findtext('.//pathurl')
    assert all(len(c.findall('rate')) == 1 for c in root.findall('.//clipitem'))
    tracks = root.findall('.//sequence/media/audio/track')
    assert len(tracks) == 2
    assert [t.findtext('outputchannelindex') for t in tracks] == ['1','2']
    assert [t.findtext('clipitem/sourcetrack/trackindex') for t in tracks] == ['1','2']
    assert not out['application_verified']
    assert out['client_check']['version'] == '25.3'


def test_client_checks_distinguish_fixture_from_current_artifact():
    info = bridge.capabilities()
    assert not info['application_verified']
    assert info['client_checks']['resolve']['status'] == 'client_startup_blocked'
    assert '加密' in info['client_checks']['jianying']['import_limit']
    info['client_checks']['premiere']['version'] = 'changed'
    assert bridge.capabilities()['client_checks']['premiere']['version'] == '25.3'
