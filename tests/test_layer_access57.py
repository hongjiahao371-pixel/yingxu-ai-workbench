"""The range cache never bypasses source checks or leaks between projects."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3

from fastapi import FastAPI,Request
from fastapi.testclient import TestClient
import pytest

from backend import core,layer_access,layer_store,layer_native


@pytest.fixture
def indexed(tmp_path,monkeypatch):
    monkeypatch.setattr(core,'DATA',tmp_path)
    core.init()
    p=core.create_project('范围读取')
    pid=p['id']
    folder=core.project_dir(pid)/'layers'/'test'
    folder.mkdir(parents=True)
    data=bytes(range(256))*9600
    (folder/'a.mp4').write_bytes(data)
    (folder/'b.mp4').write_bytes(b'second')
    (folder/'thumb.mp4').write_bytes(b'proxy')
    parent=folder.parent/'other.bin'
    parent.write_bytes(b'outside')
    row=dict(directory='test',files=dict(a='a.mp4',b=dict(bundled='b.mp4',proxy='thumb.mp4'),
                            invalid='../other.bin',raw=layer_native.reference(folder/'b.mp4')))
    with core.connect()as db:layer_store._write(db,pid,row)
    index=layer_access.MediaIndex()
    def locate(name='a',folder_name='test'):
        return layer_store.media_file(pid,folder_name,name,index=index)
    yield index,locate,pid,row,folder,data
    index.close()


def test_reload_after_commit_and_rollback(indexed,monkeypatch):
    index,locate,pid,row,folder,data=indexed
    calls=[]
    original=layer_access.select_index
    def count(*args):
        calls.append(1)
        return original(*args)
    monkeypatch.setattr(layer_access,'select_index',count)
    assert locate()==folder/'a.mp4'
    assert locate('px-b')==folder/'thumb.mp4'
    assert len(calls)==1
    row['files']['a']='b.mp4'
    with sqlite3.connect(core.DATA/'workbench.db') as db:
        layer_store._write(db,pid,row)
        assert locate()==folder/'a.mp4'
        db.rollback()
        assert locate()==folder/'a.mp4'
        layer_store._write(db,pid,row)
    assert locate()==folder/'b.mp4'
    assert len(calls)==2
    with core.connect()as db:db.execute('delete from layer_edits where project_id=?',(pid,))
    with pytest.raises(ValueError):locate()


def test_no_cached_authority(indexed):
    index,locate,pid,row,folder,data=indexed
    assert locate('raw')==folder/'b.mp4'
    (folder/'b.mp4').write_bytes(b'new and longer')
    with pytest.raises(ValueError,match='更换'):locate('raw')
    for key in ['invalid','..','px-invalid','../a.mp4','a.a','__proto__']:
        with pytest.raises(ValueError):locate(key)
    with pytest.raises(ValueError):locate('a','other')
    with pytest.raises(ValueError):layer_store.media_file('unknown','test','a',index=index)
    assert locate().exists()
    (folder/'a.mp4').unlink()
    with pytest.raises(ValueError):locate()


def test_disjoint_concurrent_lookups(indexed):
    _,locate,_,_,folder,_=indexed
    keys=['a','b','px-b']*10
    with ThreadPoolExecutor(max_workers=6)as pool:
        resolved=list(pool.map(locate,keys))
    assert resolved==[folder/x for x in ['a.mp4','b.mp4','thumb.mp4']*10]


def test_range_semantics(indexed):
    _,locate,_,_,_,data=indexed
    app=FastAPI()
    @app.api_route('/video',methods=['GET','HEAD'])
    def handler(request:Request):
        return layer_access.media_response(locate(),request)
    with TestClient(app)as client:
        response=client.get('/video')
        assert response.status_code==200 and response.content==data
        assert response.headers['accept-ranges']=='bytes'
        assert 'no-cache' in response.headers['cache-control']
        assert client.head('/video').headers['content-length']==str(len(data))
        for rng,a,b in [('0-0',0,1),('80-326',80,327),('-3',len(data)-3,len(data)),
                        ('0-2097151',0,2**21),('1-',1,len(data)),('0-9999999',0,len(data)),
                        (str(len(data)-1)+'-',len(data)-1,len(data))]:
            r=client.get('/video',headers={'Range':'bytes='+rng})
            assert r.status_code==206
            assert r.headers['content-range']==f'bytes {a}-{b-1}/{len(data)}'
            assert int(r.headers['content-length'])==b-a
            assert r.content==data[a:b]
            assert r.headers['etag']==response.headers['etag']
        conditional=client.get('/video',headers={'Range':'bytes=0-11','If-Range':'"expired"'})
        assert conditional.status_code==200 and conditional.content==data
        assert client.get('/video',headers={'Range':'bytes=99999999-'}).status_code==416
