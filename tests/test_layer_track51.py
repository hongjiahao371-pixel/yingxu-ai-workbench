"""Regression checks for the per-frame, source-space tracker."""
import json

import cv2 as cv
import numpy as np
import pytest

from backend.layer_track import track


def clip(tmp_path, frames):
    dst = tmp_path / '水面校准.avi'
    writer = cv.VideoWriter(str(dst),cv.VideoWriter_fourcc(*'MJPG'),30,(320,180))
    if not writer.isOpened():
        pytest.skip('OpenCV 缺少 MJPG 编码器')
    try:
        for img in frames:
            writer.write(img)
    finally:
        writer.release()
    return dst


def circle(x=95, y=86, a=40, b=30, background=38, bright=224):
    img = np.full((180,320,3),background,dtype=np.uint8)
    cv.ellipse(img,(x,y),(a,b),-7,0,360,(bright,)*3,-1,cv.LINE_AA)
    return img


def test_track_in_pixel_coordinates_and_seek(tmp_path):
    frames = [circle(95+i*2,86+i,40+i//3,30+i//4) for i in range(25)]
    path = clip(tmp_path, frames)
    out = track(path,3,22,[101,89,82,60,-7])
    assert len(out)==22 and out[0]==[101,89,82,60,-7,1]
    assert max(abs(q[0]-(101+2*i)) for i,q in enumerate(out))<2.0
    assert max(abs(q[1]-(89+i)) for i,q in enumerate(out))<2.0
    assert abs(out[-1][2]-96)<4 and abs(out[-1][3]-72)<4
    assert min(q[-1] for q in out)>.55
    json.dumps(out,allow_nan=False)


def test_dark_rim_against_light_field(tmp_path):
    path = clip(tmp_path,[circle(95+i,background=217,bright=12) for i in range(9)])
    out = track(path,0,9,[95,86,80,60,-7])
    assert abs(out[-1][0]-103)<1.5 and out[-1][-1]>.55


def test_cut_stops_and_explicit_anchor_restarts(tmp_path):
    imgs = [circle()]*3+[circle(220,95,background=241,bright=12)]*5
    path = clip(tmp_path,imgs)
    out = track(path,0,8,[95,86,80,60,-7],anchors={'5':[220,95,80,60,-7]})
    assert out[3][:-1]==out[2][:-1]==out[4][:-1]
    assert out[3][-1]==out[4][-1]==0
    assert out[5]==[220,95,80,60,-7,1]
    assert abs(out[7][0]-220)<2 and out[7][-1]>.55


def test_occlusion_takes_away_confidence(tmp_path):
    covered=circle()
    covered[:,93:]=42
    path = clip(tmp_path,[circle()]*3+[covered]*12+[circle()]*3)
    out = track(path,0,18,[95,86,80,60,-7])
    assert all(abs(q[0]-95)<3 and abs(q[1]-86)<3 for q in out)
    assert max(q[-1] for q in out[3:15])<.6
    assert out[-1][-1]>.65


def test_texture_flow(tmp_path):
    rng=np.random.default_rng(19)
    patch=rng.integers(10,235,(50,64,3),np.uint8)
    frames=[]
    for j in range(13):
        frame=np.zeros((180,320,3),np.uint8)
        frame[55+j:105+j,88+2*j:152+2*j]=patch
        frames.append(frame)
    out=track(clip(tmp_path,frames),0,len(frames),[120,80,64,50,0],mode='flow')
    assert np.max(np.abs(np.array(out)[-1,:2]-[144,92]))<1.5
    assert min(q[-1] for q in out)>.45


def test_blank_holds_and_flags_missing_support(tmp_path):
    path=clip(tmp_path,[circle(background=54,bright=54)]*3)
    for mode in ('ellipse','flow'):
        out=track(path,0,3,[95,86,80,60,-7],mode=mode)
        assert out[1:]==[[95,86,80,60,-7,0]]*2


def test_invalid_inputs_and_short_media(tmp_path):
    path=clip(tmp_path,[circle()]*3)
    ok=[95,86,80,60,-7]
    for off,count,seed,args in [(-1,2,ok,{}),(2,2,ok,{}),(0,0,ok,{}),(0,3,ok,{'mode':'bogus'}),
                                (0,2,ok,{'anchors':{3:ok}}),(0,2,[0,1,2,3,np.nan],{}),
                                (0,2,[0,1,12,32],{}),(0,2,[320,1,60,60,0],{})]:
        with pytest.raises(ValueError):
            track(path,off,count,seed,**args)


def _doc():
    return dict(width=480,height=288,fps=30,
                media={'take':dict(kind='video',width=320,height=180,fps=60,originFrames=30)},
                items=[dict(id='v',kind='video',start=10,end=24,source='take',offset=1,crop=[40,18,240,144]),
                       dict(id='roi',kind='ring',start=12,end=23,x=170,y=136,w=160,h=120,rotation=-7)])


def test_follow_active_frame_bidirectional_seek_scale_crop_and_retime(tmp_path):
    from backend.layer_follow import follow
    path=clip(tmp_path,[circle(95+i*2,86) for i in range(30)])
    doc=_doc()
    before=json.dumps(doc)
    op=follow(doc,{'take':path},dict(id='roi',action='track',frame=16,box=[166,136,160,120,-7]))
    q=op['fields']['track']
    assert json.dumps(doc)==before
    assert len(q)==11 and q[4]==[166,136,160,120,-7,1]
    assert max(abs(b[0]-(134+8*i)) for i,b in enumerate(q))<3
    assert max(abs(b[1]-136) for b in q)<3
    assert max(abs(b[2]-160) for b in q)<6


def test_follow_rejects_cut_locked_and_letterbox():
    from backend.layer_follow import follow
    doc=_doc()
    req=dict(id='roi',action='track',frame=16)
    doc['items'][0]['end']=17
    with pytest.raises(ValueError,match='剪点'):
        follow(doc,{},req)
    doc['items'][0]['end']=24
    doc['items'][1]['locked']=True
    with pytest.raises(ValueError,match='锁定'):
        follow(doc,{},req)
    doc['items'][1]['locked']=False
    doc['media']['take']['fit']='contain'
    doc['items'][0]['crop']=[]
    with pytest.raises(ValueError,match='留黑'):
        follow(doc,{'take':'unused'},dict(req,box=[150,0,20,30,0]))


def test_anchor_smooths_only_local_neighborhood_and_preserves_arcs():
    from backend.layer_follow import follow
    doc=_doc()
    row=doc['items'][1]
    row['end']=53
    row['track']=[[100+i,100,40,30,0,.6] for i in range(41)]
    row['arcs']=[[20,60] for i in range(41)]
    row['track'][23][5]=1.
    original=json.dumps(doc)
    op=follow(doc,{},dict(action='anchor',id='roi',frame=32,box=[128,105,40,30,0]))
    vs=op['fields']['track']
    assert vs[20]==[128,105,40,30,0,1.]
    assert vs[:13]==row['track'][:13] and vs[23:]==row['track'][23:]
    assert 100<vs[19][1]<105 and 100<vs[21][1]<105
    assert op['fields']['arcs']==row['arcs']
    assert json.dumps(doc)==original


def test_tracking_commit_and_undo(tmp_path):
    from backend import layer_doc,layer_follow
    path=clip(tmp_path,[circle(95+i*2,86) for i in range(30)])
    source=_doc()
    source['media']['take']['frames']=15
    doc=layer_doc.make(frames=30,**source)
    op=layer_follow.follow(doc,{'take':path},dict(id='roi',action='track',frame=16,version=1))
    changed=layer_doc.apply(doc,dict(action='edit',version=1,ops=[op]))
    assert len(changed['items'][1]['track'])==11
    assert 'track' in changed['items'][1]['protected']
    anchor=layer_follow.follow(changed,{},dict(id='roi',action='anchor',frame=18,box=[189,139,160,120,-7]))
    changed2=layer_doc.apply(changed,dict(action='edit',version=2,ops=[anchor]))
    assert changed2['items'][1]['track'][6]==[189,139,160,120,-7,1]
    assert layer_doc.apply(changed2,dict(action='undo',version=3))['items']==changed['items']
