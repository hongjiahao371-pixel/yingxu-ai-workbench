"""Frame identity, effect separation and partial exports with synthetic sources."""
import shutil
import subprocess
import cv2
import numpy as np
import pytest
from PIL import Image
from backend import layer_render as engine

pytestmark = pytest.mark.skipif(not shutil.which('ffmpeg') or not shutil.which('ffprobe'),
                                reason='requires FFmpeg and FFprobe')


@pytest.fixture(autouse=True)
def cpu(monkeypatch):
    monkeypatch.setenv('AICUT_VIDEO_ENCODER', 'cpu')


def item(kind,start=0,end=15,**fields):
    return dict(kind=kind,start=start,end=end,**fields)


def video(path,fps=60):
    rows = np.zeros((36,100,300),np.uint8)
    for i,row in enumerate(rows):
        row[:,:100] = 210
        row[:,100:] = 12 + i*6
    subprocess.run(['ffmpeg','-v','error','-f','rawvideo','-s','300x100','-pix_fmt','gray',
                    '-r',str(fps),'-i','pipe:0','-c:v','libx264','-crf','4','-pix_fmt','yuv420p',str(path)],
                   input=rows.tobytes(),check=True)


def picture(tmp,items,media,start=0,end=15):
    doc=dict(width=200,height=100,fps=30,frames=30,items=items,media=media)
    movie=tmp/'range.mp4'
    result=engine.render(doc,{key:tmp/key for key in media if (tmp/key).is_file()},movie,start,end)
    assert result['frames']==end-start
    cap=cv2.VideoCapture(str(movie))
    try:
        array=[]
        while True:
            ok,im=cap.read()
            if not ok:break
            array.append(im)
    finally:
        cap.release()
    assert len(array)==end-start
    return np.array(array)


def test_60p_input_crop_seek_grade_and_exclusion(tmp_path):
    video(tmp_path/'60p.mp4')
    meta={'60p.mp4':dict(kind='video',fps=60,frames=18,width=300,height=100,fit='cover')}
    rows=[item('video',source='60p.mp4',offset=2,crop=[100,0,200,100]),
          item('video',15,30,source='offline.mp4',offset=0),
          item('grade',4,11,brightness=.2,contrast=1,saturation=1),
          item('overlay',15,30,source='offline.png',offset=0)]
    full=picture(tmp_path,rows,meta)
    levels=(12+np.arange(2,17)*12).astype(float)
    levels[4:11]*=1.2
    assert np.allclose(full.mean(axis=(1,2,3)),levels,atol=4)
    window=picture(tmp_path,rows,meta,5,14)
    assert np.abs(full[5:14].astype(float)-window).mean()<1


def test_24p_phase_after_trim(tmp_path):
    video(tmp_path/'24p.mp4',24)
    meta={'24p.mp4':dict(kind='video',fps=24,frames=45,width=300,height=100,fit='cover')}
    rows=[item('video',source='24p.mp4',offset=2,crop=[100,0,200,100])]
    full=picture(tmp_path,rows,meta)
    expected=12+np.floor(np.arange(2,17)*24/30)*6
    assert np.allclose(full.mean(axis=(1,2,3)),expected,atol=4)
    window=picture(tmp_path,rows,meta,4,12)
    assert np.abs(full[4:12].astype(float)-window).mean()<1


def test_still_background_contain_and_two_overlays(tmp_path):
    Image.new('RGB',(100,100),'white').save(tmp_path/'still.jpg')
    for color in ('blue','red'):
        im=Image.new('RGBA',(60,30),color)
        im.paste((0,0,0,0),(0,0,16,30))
        im.save(tmp_path/(color+'.png'))
    meta={f.name:dict(kind='image',frames=30,fit='contain') for f in tmp_path.iterdir()}
    pip=dict(x=100,y=50,w=60,h=30,opacity=1,rotation=0,offset=0,track=[])
    rows=[item('video',source='still.jpg',offset=0),
          item('overlay',2,12,source='red.png',z=2,fadeIn=3,fadeOut=2,**pip),
          item('overlay',1,14,source='blue.png',z=1,**pip)]
    full=picture(tmp_path,rows,meta)
    assert full[:,40,10].mean()<4
    assert full[:,40,79].mean()>246
    red=full[:,50,110,2]
    assert red[2]<10 and 68<red[3]<95 and red[5:10].min()>225 and red[11]<10
    window=picture(tmp_path,rows,meta,3,12)
    assert np.abs(full[3:12].astype(float)-window).mean()<2


def test_per_frame_ring_arcs_and_sticker(tmp_path):
    Image.new('RGBA',(12,12),'red').save(tmp_path/'mark.png')
    meta={'mark.png':dict(kind='image',frames=30)}
    track=[[40+i*8,50,44,44,0,.9] for i in range(10)]
    sticker=[[40+i*8,50,10,10,8*i,.9] for i in range(10)]
    rows=[item('ring',3,13,track=track,arcs=[[0,180]]*10,color='#00FF00',size=4),
          item('overlay',3,13,source='mark.png',offset=0,track=sticker,opacity=.8,z=10)]
    full=picture(tmp_path,rows,meta)
    assert full[:3].max()<20 and full[13:].max()<20
    for i in range(10):
        n=3+i
        x=40+i*8
        assert full[n,50,x,2]>165
        assert full[n,66:73,x-6:x+6,1].mean()>90
        assert full[n,27:33,x-6:x+6,1].mean()<5
    window=picture(tmp_path,rows,meta,8,12)
    assert np.abs(full[8:12].astype(float)-window).mean()<1.8


def test_tracked_video_window_matches_full(tmp_path):
    video(tmp_path/'camera.mp4')
    meta={'camera.mp4':dict(kind='video',fps=60,frames=18)}
    track=[[100,50,160,80,0,.8] for i in range(15)]
    rows=[item('overlay',source='camera.mp4',offset=2,track=track,opacity=1,z=5)]
    full=picture(tmp_path,rows,meta)
    expected=12+np.arange(2,17)*12
    assert np.allclose(full[:,40:60,110:125,0].mean(axis=(1,2)),expected,atol=5)
    window=picture(tmp_path,rows,meta,4,11)
    assert np.abs(full[4:11].astype(float)-window).mean()<2



def test_one_take_many_overlays_bound_decoder_count(tmp_path):
    video(tmp_path/'60p.mp4')
    Image.new('RGBA',(16,16),'green').save(tmp_path/'tag.png')
    meta={'60p.mp4':dict(kind='video',fps=60,frames=18,width=300,height=100),
          'tag.png':dict(kind='image',frames=30)}
    rows=[item('video',source='60p.mp4',offset=1,crop=[100,0,200,100])]
    for n in range(15):
        rows.append(item('overlay',n,n+1,source='tag.png',offset=0,x=20+n*10,y=50,w=16,h=16,
                         z=2,opacity=1,rotation=0))
    full=picture(tmp_path,rows,meta)
    assert np.allclose(full[:,:20].mean(axis=(1,2,3)),12+np.arange(1,16)*12,atol=4)
    for n in range(15):
        assert full[n,50,20+n*10,2] < 20 and full[n,50,20+n*10,1] > 88


def test_crop_changes_are_distinct_even_with_contiguous_offsets(tmp_path):
    video(tmp_path/'camera.mp4',30)
    meta={'camera.mp4':dict(kind='video',fps=30,frames=36,width=300,height=100)}
    rows=[item('video',0,6,source='camera.mp4',offset=0,crop=[0,0,200,100]),
          item('video',6,15,source='camera.mp4',offset=6,crop=[100,0,200,100])]
    full=picture(tmp_path,rows,meta)
    assert full[:6,:,20].mean()>195
    assert np.allclose(full[6:,:,20].mean(axis=(1,2)),12+np.arange(6,15)*6,atol=4)
