"""Round-trip real clicks through the read-only color actions on temporary footage."""
import base64
import subprocess
import zipfile

import av
import cv2 as cv
import numpy as np
import pytest

from backend import core, layer_live, layer_native, layer_store as store


START = 6
OFFSET = 3
COUNT = 35
CENTER = START + COUNT // 2
REQUEST = dict(action='colorSegment', version=1, id='a', frame=CENTER,
               points=[[.24,.26],[.42,.38],[.31,.73]],
               negative=[[.73,.42],[.44,.75]], feather=3)


def plate(index):
    dx = (index - OFFSET - COUNT // 2) // 2
    frame = np.full((180,320,3), (44,35,40), np.uint8)
    obj = np.zeros(frame.shape[:2], np.uint8)
    cv.rectangle(obj, (60+dx,30), (156+dx,147), 255, -1)
    cv.rectangle(obj, (120+dx,103), (165+dx,156), 0, -1)
    frame[obj != 0] = (220,234,244)
    cv.circle(frame, (97+dx,66), 16, (66,79,111), -1)
    cv.circle(frame, (235,72), 40, (225,237,245), -1)
    return frame,obj


@pytest.fixture(scope='module')
def project(tmp_path_factory):
    root = tmp_path_factory.mktemp('临时分割')
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(core,'DATA',root)
        core.init()
        project = core.create_project('主体测试',width=320,height=180,fps=30)
        pid = project['id']
        folder = core.project_dir(pid)/'layers'/'entry'
        folder.mkdir(parents=True)
        length = COUNT + OFFSET + 4
        source = root/'original.mp4'
        subprocess.run(['ffmpeg','-v','error','-f','rawvideo','-pix_fmt','bgr24',
                        '-s','320x180','-r','30','-i','pipe:0','-an','-threads','2',
                        '-c:v','libx264','-pix_fmt','yuv420p',source],
                       input=b''.join(plate(j)[0].tobytes() for j in range(length)),check=True)
        recipe = dict(version=1,width=320,height=180,fps=[30,1],source_fps=30,
                      ids=list(range(length)),matrices=[[1,0,0,0,1,0]]*length,
                      curves=[list(range(256))]*3)
        media,files,origins = {},{},{}
        for key,path in [('primary',source),('other',root/'different.mp4')]:
            # Same byte count and same transform deliberately do not identify a source.
            if path != source:
                path.write_bytes(source.read_bytes())
            ready = folder/(key+'.mp4')
            ready.write_bytes(path.read_bytes())
            media[key],files[key] = layer_native.register(pid,folder,key,path,30,ready=ready)
            origins[key] = dict(mode='recipe',source=path.name,path=str(path),
                                recipe=recipe,in_frame=0,fps=30,notes='临时原片')
        shots = [dict(id='b',kind='video',start=0,end=START,source='other',offset=0),
                 dict(id='a',kind='video',start=START,end=START+COUNT,source='primary',offset=OFFSET)]
        info = dict(width=320,height=180,fps=30,frames=START+COUNT,media=media,items=shots,direct=True)
        store.install(project,'entry',info,files,origins=origins)
        with core.connect() as db:
            row = store._read(db,pid)
        state = store.state(pid)
        result = store.change(pid,REQUEST)
        assert store.state(pid) == state
        yield pid,row,result,state
        assert store.state(pid) == state


def decode(jpeg):
    assert jpeg.startswith('data:image/jpeg;base64,')
    raw = base64.b64decode(jpeg.split(',',1)[1],validate=True)
    return cv.imdecode(np.frombuffer(raw,np.uint8),cv.IMREAD_GRAYSCALE)


def mask_cfg(subject):
    return dict(masks=[dict(subject=subject, exposure=-.8)])


def test_model_click_proxy_readback_and_preview_are_read_only(project):
    pid,row,result,state = project
    sub = result['subject']
    assert result['frame'] == CENTER and result['version'] == 1
    assert sub['offset'] == OFFSET and sub['frames'] == COUNT
    assert sub['points'] == REQUEST['points'] and sub['negative'] == REQUEST['negative']
    assert (sub['width'],sub['height'],sub['fps']) == (320,180,30)
    assert all(START <= n < START+COUNT for n in result['uncertain'])
    for quality,target in [('proxy','px-primary'),('raw','primary')]:
        live = store.change(pid,dict(action='colorLive',id='a',version=1,quality=quality))
        assert live['offset'] == OFFSET and live['url'].endswith('/'+target)
    reader = layer_live.bind(pid,row['origins']['primary'],mask_cfg(sub))
    for n in (OFFSET,OFFSET+COUNT//2,OFFSET+COUNT-1):
        matte = reader(sub,n)>127
        expected = plate(n)[1]>127
        assert np.count_nonzero(matte & expected)/np.count_nonzero(matte | expected) > .8
        assert not matte[72,235]
    assert not reader(sub,OFFSET-1).any() and not reader(sub,OFFSET+COUNT).any()
    path = store.media_file(pid,'color55',sub['url'].split('/')[-1])
    with av.open(str(path)) as avfile:
        assert not avfile.streams.audio
        assert len(list(avfile.decode(video=0))) == COUNT
    preview = store.change(pid,dict(action='colorPreview',version=1,id='a',frame=CENTER,
                                    subjectIndex=0,cfg=mask_cfg(sub)))
    assert np.array_equal(decode(result['matte']),decode(preview['subjectMatte']))
    before,after = decode(preview['before']),decode(preview['after'])
    assert int(before[90,89])-int(after[90,89]) > 15
    assert abs(int(before[72,235])-int(after[72,235])) <= 2
    assert store.state(pid) == state


def test_refine_returns_new_token_respects_12_frame_window_and_keeps_old_matte(project):
    pid,row,result,state = project
    old = result['subject']
    root = core.project_dir(pid)/'layers'/'color55'
    payload = (root/(old['token']+'.zip')).read_bytes()
    new = store.change(pid,dict(REQUEST,refine=old,feather=30))['subject']
    assert old['token'] != new['token'] and old['url'] != new['url']
    assert old['feather'] == 3 and new['feather'] == 30
    assert payload == (root/(old['token']+'.zip')).read_bytes()
    with (zipfile.ZipFile(root/(old['token']+'.zip')) as a,
          zipfile.ZipFile(root/(new['token']+'.zip')) as b):
        assert len(a.namelist()) == len(b.namelist()) == COUNT
        changed = []
        for j in range(COUNT):
            name = f'{j:05d}.png'
            if a.read(name) != b.read(name):
                changed.append(j-COUNT//2)
        assert 0 in changed and any(d<0 for d in changed) and any(d>0 for d in changed)
        # Both reference endpoints and all frames outside the window stay exact.
        assert all(abs(d)<12 for d in changed)
    for sub in (old,new):
        read = layer_live.bind(pid,row['origins']['primary'],mask_cfg(sub))
        assert read(sub,OFFSET+COUNT//2)[90,89]>225
    assert store.state(pid) == state


def test_refuses_other_shot_forged_metadata_and_invalid_request_before_work(project):
    pid,row,result,state = project
    sub = result['subject']
    with pytest.raises(ValueError):
        layer_live.bind(pid,row['origins']['other'],mask_cfg(sub))
    with pytest.raises(ValueError):
        store.change(pid,dict(action='colorPreview',version=1,id='b',frame=0,cfg=mask_cfg(sub)))
    with pytest.raises(ValueError):
        store.change(pid,dict(REQUEST,frame=0,id='b',refine=sub))
    for damaged in [dict(sub,offset=OFFSET+1),dict(sub,width=640),dict(sub,token='../other')]:
        with pytest.raises(ValueError):
            layer_live.bind(pid,row['origins']['primary'],mask_cfg(damaged))
    for invalid in [dict(version=0),dict(points=[]),dict(points=[[1.2,.5]]),
                    dict(frame=START-1),dict(frame=START+COUNT),dict(path='other.mp4')]:
        with pytest.raises(ValueError):
            store.change(pid,dict(REQUEST,**invalid))
    with pytest.raises(ValueError):
        store.media_file(pid,'color55','subject-../other')
    assert store.state(pid) == state
