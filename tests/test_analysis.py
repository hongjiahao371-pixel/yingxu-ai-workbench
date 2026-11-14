import copy,csv,json,sys
from pathlib import Path
import cv2,numpy as np,pytest
from backend import core,analysis,reference,intelligence as ai
from test_workbench import Dummy,client

def rows_for(states,fps=30):
    return [{'index':i,'t':i/fps,'dt':1/fps,'global':v/fps,'dx':v/fps,'dy':0,'local':0,'diff':.001,'histdiff':0,'sharpness':40} for i,v in enumerate(states)]

def test_initial_wait_and_static_detail_are_different():
    r=analysis.summarize_metrics(rows_for([0]*30+[12]*60+[0]*30),4,30)
    assert r['motion_start']==1 and r['suggested_ranges']==[{'start':1,'end':3,'reason':'持续运动区间；与口播匹配时可优先选用'}]
    assert r['motion_segments'][-1]['end']==4
    r=analysis.summarize_metrics(rows_for([0]*120),4,30)
    assert r['motion_start']==0 and r['suggested_ranges']==[]
    assert r['shots']==[{'start':0,'end':4}]

def test_cut_is_not_a_camera_start_and_segments_do_not_bridge():
    rows=rows_for([0]*30+[12]*60);rows[30].update(diff=.6,histdiff=.7)
    r=analysis.summarize_metrics(rows,3,30)
    assert r['shot_boundaries']==[1] and r['motion_start']==0
    assert all(not (s['start']<1<s['end']) for s in r['motion_segments'])

def test_decode_every_frame_cache_and_timestamps(tmp_path):
    path=tmp_path/'测试.mp4';out=cv2.VideoWriter(str(path),cv2.VideoWriter_fourcc(*'mp4v'),24,(256,144))
    rng=np.random.default_rng(7);texture=rng.integers(0,255,(144,256,3),dtype=np.uint8)
    for i in range(72):out.write(np.roll(texture,max(0,i-23),axis=1))
    out.release();r=analysis.scan_video(path,tmp_path/'analysis',Dummy())
    assert r['decoded_frames']==72 and abs(r['duration']-3)<.02
    assert r['coverage']=='all_decoded_frames' and .8<r['motion_start']<1.2
    assert len(list(csv.DictReader(open(r['metrics_path'],encoding='utf8'))))==72
    assert analysis.scan_video(path,tmp_path/'analysis',Dummy())['cached'] is True
    class Stop(Dummy):
        def check(self):raise core.Cancelled()
    with pytest.raises(core.Cancelled):analysis.scan_video(path,tmp_path/'other',Stop())

@pytest.fixture
def styled(tmp_path):
    video=tmp_path/'ref.mp4';video.write_bytes(b'local reference fixture')
    p=core.create_project('风格测试',reference=str(video),voice_duration=12)
    p['reference_profile']={'fingerprint':core.fingerprint(video),'analysis_version':reference.ANALYSIS_VERSION,'recommendations':{'target_shot_seconds':2,'title_density':.5,'title_animation':'wipe','accent':'#FFCC00'}}
    core.save_project(p);return p

def test_apply_reference_revision_and_stale_protection(styled):
    p=reference.apply_reference(styled['id'])
    assert p['revision']==1 and reference.style_settings(p)['title_animation']=='wipe'
    saved=json.loads((core.project_dir(p['id'])/'versions'/f"{p['versions'][0]['id']}.json").read_text(encoding='utf8'))
    assert 'style_tuning' not in saved
    Path(p['reference']).write_bytes(b'changed reference')
    assert reference.current_profile(p) is None and reference.style_settings(p)=={}
    with pytest.raises(ValueError):reference.apply_reference(p['id'])
    assert client.post(f"/api/projects/{p['id']}/reference/apply").status_code==400

def test_reference_changes_unit_lengths_without_speed_change(styled):
    p=reference.apply_reference(styled['id']);p['captions']=[{'start':i,'end':i+1,'text':'字幕'} for i in range(12)]
    units=ai.sentence_units(p)
    assert len(units)==6 and sum(u['frames'] for u in units)==360
    assert all(u['frames']==60 for u in units)

def test_source_ranges_are_preferences_and_manual_start_wins(tmp_path):
    f=tmp_path/'a.mp4';f.write_bytes(b'a')
    a={'kind':'video','path':str(f),'duration':10,'motion_start':1,'motion_analysis':{'fingerprint':core.fingerprint(f),'suggested_ranges':[{'start':3,'end':8}]}}
    assert ai.prefer_source_in(a,4)==3
    assert ai.prefer_source_in(a,9)==1
    a['motion_start_manual']=True
    assert ai.prefer_source_in(a,4)==1

def test_rendered_animation_modes_are_distinct():
    from PIL import Image,ImageFont
    from backend.render import title_overlay,FONT
    im=Image.new('RGB',(640,360),'#202020');font=ImageFont.truetype(str(FONT),16)
    frames=[np.array(title_overlay(im,'接口实拍',font,.08,3,{'title_animation':mode,'accent':'#FFCC00'})) for mode in ['slide','scale','wipe']]
    assert all(np.any(frames[i]!=frames[j]) for i,j in [(0,1),(1,2),(0,2)])

def test_reference_evidence_cache_and_invalid_reply_atomic(styled,monkeypatch):
    measured={'fingerprint':core.fingerprint(styled['reference']),'duration':3,'decoded_frames':90,'fps':30,'coverage':'all_decoded_frames','shots':[{'start':0,'end':3}],'shot_median_seconds':3,'metrics_path':'test.csv'}
    monkeypatch.setattr(reference,'scan_video',lambda *a,**k:measured)
    monkeypatch.setattr(reference,'run_ffmpeg_frame',lambda *a:np.zeros((270,480,3),np.uint8))
    original=copy.deepcopy(styled['reference_profile'])
    monkeypatch.setattr(ai,'ask',lambda *a,**k:{'summary':'bad','observations':[],'recommendations':{'target_shot_seconds':float('nan')}})
    with pytest.raises(ValueError):reference.analyse_reference(styled['id'],Dummy())
    assert core.get_project(styled['id'])['reference_profile']==original
    calls=[]
    def good(*a,**k):
        calls.append(1);return {'summary':'基于抽帧','observations':[{'topic':'标题','detail':'对比','evidence_times':[.16,999]}],'recommendations':{'target_shot_seconds':3,'title_density':.5,'title_animation':'slide','accent':'#FFCC00'},'limitations':'仅抽帧'}
    monkeypatch.setattr(ai,'ask',good)
    r=reference.analyse_reference(styled['id'],Dummy())
    assert r['profile']['observations'][0]['evidence_times']==[.16]
    assert core.get_project(styled['id'])['revision']==0
    assert reference.analyse_reference(styled['id'],Dummy())['cached'] and len(calls)==1

def test_motion_keeps_manual_start_and_reports_full_coverage(styled,monkeypatch):
    styled['assets']=[{'id':'a','kind':'video','name':'实拍','path':styled['reference'],'motion_start':.7,'motion_start_manual':True}];core.save_project(styled)
    monkeypatch.setattr(reference,'scan_video',lambda *a,**k:{'motion_start':2,'decoded_frames':90,'coverage':'all_decoded_frames','cached':False})
    r=reference.analyse_motion(styled['id'],Dummy(),'a');a=core.get_project(styled['id'])['assets'][0]
    assert r['analysed']==1 and a['motion_start']==.7 and a['motion_analysis']['decoded_frames']==90
