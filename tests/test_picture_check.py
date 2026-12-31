"""Screening should aid viewing without editing any project metadata."""
from pathlib import Path
import numpy as np
import pytest
import cv2
from backend import core, picture_check as pc, picture_metrics as pm, media, agent_v2, server, render, production_build
from test_workbench import client, Dummy, project


def grid():
    a=np.full((216,384),55,np.uint8)
    rng=np.random.default_rng(61)
    for x,y,r,color in rng.integers([6,6,2,75],[377,209,10,255],(125,4)):
        cv2.circle(a,(int(x),int(y)),int(r),int(color),-1)
    return a


def move(a,x,y=0,scale=1.):
    m=cv2.getRotationMatrix2D((192,108),0,scale)
    m[:,2]+=[x,y]
    return cv2.warpAffine(a,m,(384,216),borderMode=cv2.BORDER_REFLECT_101)


def detect(seq,rate=30):
    return pc.detect(pm.describe(seq),np.arange(len(seq))/rate,rate,len(seq)/rate)


def test_scale_jump_even_at_edit_not_full_cut():
    a=grid(); b=move(a,0,scale=.91)
    events=detect([a]*20+[b]*20+[255-b]*20)
    assert [r['frame'] for r in events if '景别' in r['detail']]==[20]
    assert not any(r['kind']=='flash' for r in events)


def test_pans_and_graphics_are_not_shake_or_stalls():
    a=grid()
    assert not detect([a]*70)
    assert not detect([move(a,i) for i in range(60)])
    assert not detect([np.zeros_like(a)]*30)


def test_camera_shake_vs_foreground_motion():
    a=grid()
    assert any(r['kind']=='shake' for r in detect([move(a,(-1)**i*2) for i in range(45)]))
    seq=[]
    for i in range(50):
        b=a.copy()
        b[80:140,130:230]=move(a,(-1)**i*2)[80:140,130:230]
        seq.append(b)
    assert not any(r['kind']=='shake' for r in detect(seq))


def test_soft_interval_on_real_edges():
    a=grid();blur=cv2.GaussianBlur(a,(17,17),3)
    issues=detect([a]*30+[blur]*16+[a]*30)
    assert any(r['kind']=='soft' and 1<=r['peak']<1.54 for r in issues)


def test_holds_repeated_frames_and_flash():
    a=grid()
    events=detect([move(a,i) for i in [*range(10),*([9]*6),*range(10,26)]])
    assert any(r['kind']=='stutter' and '静止' in r['detail'] for r in events)
    events=detect([move(a,i//2) for i in range(50)])
    assert any(r['kind']=='stutter' and '重复帧' in r['detail'] for r in events)
    events=detect([a]*16+[255-a]+[a]*19)
    assert [r['frame'] for r in events if r['kind']=='flash']==[16]


def test_variable_timestamps_and_binding(project):
    a=grid()
    pts=np.arange(30)/30
    pts[10:]+=.17
    rows=pc.detect(pm.describe([a]*15+[255-a]+[a]*14),pts,30,1.17)
    assert rows[0]['peak']==.67
    report={'source':'export','export_revision':0,'candidates':rows}
    pc._bind(project,report,{'revision':0,'start':4.8})
    assert rows[0]['scene_index']==1 and report['offset']==4.8
    pc._bind(dict(project,revision=1),report,{'revision':0,'start':4.8})
    assert report['stale'] and not rows[0]['scene_id']
    pc._bind(project,dict(report,source='asset'),{})
    assert rows[0]['scene_index'] is None


def test_scan_export_and_asset_preserve_revision_and_expire(project,tmp_path):
    v=tmp_path/'source.mp4'
    media.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=384x216:rate=30000/1001:duration=1','-c:v','libx264',v])
    project['assets'][0]['path']=str(v)
    project['exports']=[dict(id='test',revision=0,path=str(v),start=3.5,duration=1)]
    core.save_project(project)
    pid=project['id']; base='/api/projects/'+pid
    url=base+'/picture-check?source=export&id=test'
    assert client.get(url).json()['available'] is False
    def runner(pid,body):
        return pc.scan(pid,body['source'],body['id'],Dummy())
    req=dict(project_id=pid,action='picture_start',export_id='test')
    start=agent_v2.execute('export_verify',req,runner)
    assert start['frames_scanned']==30
    read=agent_v2.execute('export_verify',dict(req,action='picture_read'),runner)
    assert read['available'] and read['offset']==3.5 and not read['variable_timing']
    assert client.get(url).json()['scan_id']==start['scan_id']
    assert pc.scan(pid,'asset','a',Dummy())['frames_scanned']==30
    assert pc.read(pid,'asset','a')['offset']==0
    assert core.get_project(pid)==project
    v.write_bytes(b'new file')
    assert client.get(url).json()['expired']
    assert not pc.read(pid,'asset','a')['available']


def test_request_rejects_arbitrary_files_and_missing_ids(project):
    u='/api/projects/'+project['id']
    assert client.post(u+'/jobs',json={'kind':'picture_check','source':'asset','id':'a','path':'x'}).status_code==400
    assert client.get(u+'/picture-check?source=asset&id=missing').status_code==400
    assert client.post(u+'/shot-polish',json={'scene_id':'missing','expected_revision':0}).status_code==400
    assert core.get_project(project['id'])==project


def test_mixed_2997_sample_count(project,tmp_path):
    import soundfile as sf
    p=dict(project,fps=30000/1001,audio_mode='mixed',mix_path='',music='',auto_sfx=False)
    wav=render.audio_mix(p,Dummy(),tmp_path)
    assert sf.info(wav).frames==480480
