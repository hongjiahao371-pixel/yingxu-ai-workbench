import json
from pathlib import Path
import pytest
from backend import core,media,render,storyboard

class Task:
    process=None
    def check(self):pass

def clip(tmp_path,frames):
    dest=tmp_path/f'{frames}.mp4'
    media.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=160x90:rate=60000/1001',
        '-frames:v',str(frames),'-c:v','libx264','-preset','ultrafast',dest])
    return dest

@pytest.mark.parametrize('source_frames,output_frames',[(599,300),(598,299)])
def test_ntsc_eof_matches_real_decoder_not_float_seconds(tmp_path,source_frames,output_frames):
    path=clip(tmp_path,source_frames);a=media.probe(path)
    assert a['duration']<10
    assert media.available_video_frames(a,0,30)==output_frames
    out=tmp_path/'out.mp4'
    media.run(['ffmpeg','-v','error','-i',path,'-vf','setpts=PTS-STARTPTS,fps=30',
        '-frames:v','300','-an','-c:v','libx264','-preset','ultrafast',out])
    actual=json.loads(media.run(['ffprobe','-v','error','-count_frames','-select_streams','v:0',
        '-show_entries','stream=nb_read_frames','-of','json',out]))
    assert int(actual['streams'][0]['nb_read_frames'])==output_frames
    a.update(id='video',name='原始实拍',kind='video',path=str(path),tags=[])
    p={'fps':30,'assets':[a],'id':'test','scenes':[]}
    u={'frames':300,'duration':10,'text':'','listening':None}
    row={'asset_id':'video','source_in':0,'reason':'对应试听'}
    if output_frames==300:storyboard.validate_assignment(p,u,row,{'video':a})
    else:
        with pytest.raises(ValueError,match='可用帧数'):storyboard.validate_assignment(p,u,row,{'video':a})

def test_long_audio_track_does_not_extend_video_availability(tmp_path):
    path=tmp_path/'long_audio.mp4'
    media.run(['ffmpeg','-v','error','-f','lavfi','-i','color=size=160x90:rate=30:duration=1',
        '-f','lavfi','-i','anullsrc=r=48000','-t','3','-c:v','libx264','-c:a','aac',path])
    assert media.probe(path)['duration']==pytest.approx(1,abs=.001)

def test_legacy_renderer_rejects_false_duration_metadata(tmp_path,monkeypatch):
    path=clip(tmp_path,20)
    p=core.create_project('Short source',width=160,height=90,fps=30)
    p['assets']=[dict(id='a',kind='video',path=str(path),duration=10)]
    s=dict(asset_id='a',source_in=0,frames=300)
    monkeypatch.setattr(render,'encoder',lambda:['-c:v','libx264','-preset','ultrafast'])
    with pytest.raises(ValueError,match='实际解码帧数不足'):render.scene_cache(p,s,Task())
    assert not list((core.project_dir(p['id'])/'cache').glob('*/clip.mp4'))
