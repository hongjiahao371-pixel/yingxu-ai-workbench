"""Exercise normal B-frame samples, timeline mapping and authorization."""
import base64
import struct
import av
import numpy as np
import pytest
from fastapi import FastAPI,Request
from fastapi.testclient import TestClient
from backend import core,layer_native,layer_camera as cam,layer_rebuild,layer_store


@pytest.fixture
def take(tmp_path,monkeypatch):
    monkeypatch.setattr(core,'DATA',tmp_path)
    monkeypatch.setattr(cam,'_registry',cam.CameraRegistry())
    core.init()
    pid=core.create_project('原片测试')['id']
    path=tmp_path/'shot.mp4'
    with av.open(str(path),'w') as c:
        v=c.add_stream('libx264',rate=60)
        v.width,v.height=96,64
        v.pix_fmt='yuv420p'
        v.options={'preset':'veryfast','x264-params':'keyint=10:bframes=2:b-adapt=0:scenecut=0'}
        for i in range(26):
            frame=av.VideoFrame.from_ndarray(np.full((64,96,3),i*8,dtype=np.uint8),format='rgb24')
            for packet in v.encode(frame):c.mux(packet)
        for packet in v.encode(None):c.mux(packet)
    doc=dict(schema=52,fps=30,items=[dict(kind='video',source='a'),dict(kind='video',source='b')],
             media=dict(a=dict(frames=13),b=dict(frames=6)))
    ref=layer_native.reference(path)
    recipe=layer_rebuild.pack(dict(version=2,layers=[dict(src=1,start=1,ids=[7,9,11,12])]))
    row=dict(base=0,doc=doc,directory='test',files=dict(a=ref),
             origins=dict(a=dict(mode='direct'),b=dict(mode='recipe',extra=[ref],recipe=recipe)))
    with core.connect() as db:layer_store._write(db,pid,row)
    try:yield pid,path,row
    finally:
        cam._registry.close()
        cam._index.cache_clear()


def test_b_frame_index_and_mapping(take):
    pid,path,row=take
    source,=cam.sources(pid)['sources']
    assert source['keys']==['a','b'] and str(path.parent) not in str(source)
    index=cam.index(pid,source['id'])
    assert index['supported'] and index['bFrames'] and index['codec'].startswith('avc1.')
    assert index['maps']['a']['ids']==list(range(0,26,2))
    assert index['maps']['b']['ids']==[None,7,9,11,12,None]
    with av.open(str(path)) as c:
        v=c.streams.video[0]
        assert v.codec_context.extradata==base64.b64decode(index['description'])
        expected=[[p.pos,p.size,round(p.pts*v.time_base*1000000),round(p.dts*v.time_base*1000000),int(p.is_keyframe)]
                  for p in c.demux(v) if p.size]
    assert index['packets']==expected and expected[0][3]<0
    assert any(a[2]>b[2]for a,b in zip(expected,expected[1:]))


def test_source_range_and_file_replacement(take):
    pid,path,row=take
    source,=cam.sources(pid)['sources']
    app=FastAPI()
    @app.api_route('/api/projects/{pid}/layers/camera/{key}/media',methods=['GET','HEAD'])
    def media(pid,key,request:Request):return cam.media(pid,key,request)
    with TestClient(app) as client:
        url=source['url']
        assert int(client.head(url).headers['content-length'])==path.stat().st_size
        for off,size,*_ in cam.index(pid,source['id'])['packets'][::7]:
            reply=client.get(url,headers={'Range':f'bytes={off}-{off+size-1}'})
            assert reply.status_code==206 and reply.content==path.read_bytes()[off:off+size]
        assert client.get(url,headers={'Range':f'bytes={path.stat().st_size}-'}).status_code==416
    with pytest.raises(ValueError):cam.index(pid,str(path))
    with pytest.raises(ValueError):cam.index('../folder','a:0')
    with path.open('ab') as fp:fp.write(b'changed')
    with pytest.raises(ValueError):cam.index(pid,'a:0')
    with pytest.raises(ValueError):cam.media(pid,'a:0',None)


def test_shared_protected_clip_is_revoked_and_revision_checked(take):
    pid,path,row=take
    assert cam.index(pid,'a:0')['supported']
    row['origins']['b']['parts']=dict(layers=[dict(protected=True)])
    with core.connect() as db:layer_store._write(db,pid,row)
    assert not cam.sources(pid)['sources']
    with pytest.raises(ValueError):cam.index(pid,'a:0')
    row['base']=12
    with core.connect()as db:layer_store._write(db,pid,row)
    with pytest.raises(ValueError):cam.sources(pid)


def test_bundle_escape_and_corrupt_tables(take):
    pid,path,row=take
    with pytest.raises(ValueError):cam._path(pid,'test',dict(bundled=str(path)))
    with pytest.raises(ValueError):cam._path(pid,'test',dict(bundled='../file.mp4'))
    data=bytearray(path.read_bytes())
    at=data.index(b'stco')+12
    struct.pack_into('>I',data,at,0)
    path.write_bytes(data)
    row['files']['a']=layer_native.reference(path)
    with core.connect()as db:layer_store._write(db,pid,row)
    fallback=cam.index(pid,'a:0')
    assert not fallback['supported'] and 'packets' not in fallback and fallback['url']
