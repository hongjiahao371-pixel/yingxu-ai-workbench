"""HTTP and dependency guards. All destructive checks use isolated fixtures only."""
import hashlib
import os
from pathlib import Path
from fastapi.testclient import TestClient
import pytest
from backend import core,cleanup61 as c,server


def put(path,data=b'test'):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@pytest.fixture
def setup(tmp_path,monkeypatch):
    data=tmp_path/'outputs'/'test-app'/'data'
    data.mkdir(parents=True)
    monkeypatch.setattr(core,'DATA',data)
    monkeypatch.setattr(c,'_plans',{})
    core.init()
    pid=core.create_project('测试')['id']
    return pid,core.project_dir(pid)


def rows(scan):
    return [f for g in scan['groups'] for f in g['files']]


def body(scan):
    return dict(action='delete',confirmed=True,ids=[f['id'] for f in rows(scan)],token=scan['token'])


def render(root,k='a'):
    return put(root/'cache'/(k*24)/'clip.mp4')


def test_real_http_confirmation_and_unselected_items(setup):
    pid,folder=setup
    one=render(folder)
    two=render(folder,'1')
    url=f'/api/projects/{pid}/storage/cleanup'
    with TestClient(server.app,headers={'x-workbench':'1'}) as client:
        r=client.post(url,json={'action':'scan'}).json()
        assert len(rows(r))==2 and one.exists()
        req=body(r)
        assert client.post(url,json={**req,'confirmed':False}).status_code==400
        assert client.post(url,json={**req,'path':str(two)}).status_code==400
        assert client.post(url,json=req,headers={'origin':'https://example.invalid'}).status_code==403
        req['ids']=[f['id'] for f in rows(r) if 'a'*24 in f['path']]
        assert one.exists() and two.exists()
        assert client.post(url,json=req).json()==dict(removed=1,bytes=4,skipped=0)
        assert two.exists() and not one.exists()
        assert client.post(url,json=req).status_code==400


def test_narrow_scope_and_protections(setup):
    pid,root=setup
    for name in ['layers/color55/neutral-'+('a'*32)+'.mp4','layers/final56/clip.mp4','uploads/movie.mp4',
                 'versions_keep/record.txt','renders/final.mp4','subject_masks/original.png','cache/wrong/clip.mp4',
                 'composition_cache/'+'1'*64+'/input.mov','cache/'+'a'*24+'/user.mp4']:
        put(root/name)
    one=render(root)
    held=render(root,'c')
    os.link(held,root/'shared.mp4')
    ref=render(root,'d')
    core.create_project('使用该文件的另一个工程',music=str(ref))
    old=render(root,'e')
    core.write_json(root/'versions'/'past.json',{'media':[str(old)]})
    for name in ['production_cache/'+'b'*64+'/base.mp4','composition_cache/'+'a'*64+'/clip.mp4',
                 'motion/'+'e'*20+'_ffmpeg.log','subject_masks/'+'f'*16+'.png']:
        put(root/name)
    assert len(rows(c.scan(pid)))==5
    assert one.exists()
    (root/'concat').mkdir()
    assert len(rows(c.scan(pid)))==4


@pytest.mark.parametrize('event',['reference','replace','link','unknown','busy','expired','other','layer_job'])
def test_change_before_delete_stops_everything(setup,event,monkeypatch):
    pid,root=setup
    first=render(root)
    alt=render(root,'b')
    req=body(c.scan(pid))
    if event=='reference':core.create_project('外部工程',reference=str(alt))
    if event=='replace':alt.write_bytes(b'changed')
    if event=='link':os.link(alt,root/'other.mp4')
    if event=='unknown':req['ids']=[str(alt)]
    if event=='busy':monkeypatch.setitem(core.PROJECT_TASKS,pid,'running')
    if event=='expired':monkeypatch.setattr(c,'_TTL',-1)
    if event=='other':pid=core.create_project('不同的工程')['id']
    if event=='layer_job':monkeypatch.setitem(c.layer_store._jobs,pid,{'state':'running'})
    with pytest.raises(ValueError):
        c.execute(pid,req)
    assert first.exists() and alt.exists()


def register(pid,files):
    rows=[]
    for p,kind,twin in files:
        d=dict(path=p.relative_to(core.DATA.parents[2]/'work').as_posix(),kind=kind,stamp=c._stamp(p),sha=c.digest(p))
        if twin:
            d.update(keep=twin.relative_to(core.DATA.parents[1]).as_posix(),keep_stamp=c._stamp(twin))
        rows.append(d)
    core.write_json(core.DATA/'cleanup61'/(pid+'.json'),
                    dict(version=1,project=pid,work=str(core.DATA.parents[2]/'work'),files=rows))


def test_explicit_legacy_pairs_and_unregistered_protection(setup,tmp_path):
    pid,root=setup
    sample=tmp_path/'work/edition52/origin/sample'
    a=put(sample/'v00077.npy')
    b=put(sample/'v00077_target.npy')
    other=put(sample/'v00123.npy')
    raw=put(tmp_path/'work/src/original.mp4')
    register(pid,[(x,'experiment',None) for x in (a,b,raw)])
    r=c.scan(pid)
    assert len(rows(r))==2
    assert rows(r)[0]['pair']==rows(r)[1]['pair']=='v00077'
    with pytest.raises(ValueError):
        c.execute(pid,dict(body(r),ids=[rows(r)[0]['id']]))
    assert a.exists() and b.exists()
    assert c.execute(pid,body(c.scan(pid)))['removed']==2
    assert not a.exists() and not b.exists() and other.exists() and raw.exists()


def test_keep_twin_and_verify_again(setup,tmp_path):
    pid,root=setup
    test=put(tmp_path/'work/r84review36/审片_4K横屏.mp4')
    keep=put(tmp_path/'outputs/R8.4_横屏精修'/test.name)
    register(pid,[(test,'review',keep)])
    r=c.scan(pid)
    stamp=keep.stat()
    keep.write_bytes(b'xxxx')
    os.utime(keep,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
    with pytest.raises(ValueError):
        c.execute(pid,body(r))
    assert test.exists() and keep.exists()
    keep.write_bytes(test.read_bytes())
    register(pid,[(test,'review',keep)])
    assert c.execute(pid,body(c.scan(pid)))['removed']==1
    assert not test.exists() and keep.read_bytes()==b'test'


def test_file_busy_is_skipped(setup,monkeypatch):
    pid,root=setup
    f=render(root)
    denied=Path.unlink
    def hold(self,*a,**kw):
        if self==f:raise PermissionError('busy')
        return denied(self,*a,**kw)
    monkeypatch.setattr(Path,'unlink',hold)
    assert c.execute(pid,body(c.scan(pid)))==dict(removed=0,skipped=1,bytes=0)
    assert f.exists()
