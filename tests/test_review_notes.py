"""Review annotation persistence without changing the edit or source video."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os

import pytest

from backend import core, media, picture_check, review_notes as rn
from test_workbench import Dummy, project


@pytest.fixture
def review(project, monkeypatch):
    v = Path(project['assets'][0]['path'])
    project['exports'] = [dict(id='a', path=str(v), revision=0, start=20)]
    core.save_project(project)
    monkeypatch.setattr(media, 'probe', lambda _: dict(width=1280,height=720,fps=30,duration=5.5))
    return project['id']


def request(pid, source='asset'):
    state = rn.read(pid, source, 'a')
    return dict(source=source,id='a',fingerprint=state['fingerprint'],expected_version=state['version'],
                notes=[dict(id='p_12-j', at=2, end=2, status='pending', category='标注',
                            text='这里的水面标注要向下移。', rect=[.25,.4,.5,.6])],
                marks={'shake|1.5|2.5|2':'keep','stutter|2.6|3|2.85':'repair'})


def test_real_clip_and_rescan_keep_manual_marks(project, tmp_path):
    path = tmp_path/'raw.mp4'
    media.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=320x180:rate=30000/1001:duration=3.1',
               '-c:v','libx264',path])
    project['assets'][0]['path'] = str(path)
    core.save_project(project)
    pid = project['id']
    initial = rn.read(pid, 'asset', 'a')
    assert initial['version'] == 0 and initial['notes']==[] and initial['marks']=={}
    assert initial['source_fingerprint'] == core.fingerprint(path)
    assert initial['width'] == 320 and initial['height'] == 180
    assert initial['duration'] == pytest.approx(3.1,abs=.04)
    assert initial['fps'] == pytest.approx(30000/1001)
    picture_check.scan(pid,'asset','a',Dummy())
    body = request(pid)
    saved = rn.save(pid,body)
    assert saved['version']==1 and saved['notes']==body['notes'] and saved['marks']==body['marks']
    picture_check.scan(pid,'asset','a',Dummy())
    assert rn.read(pid,'asset','a')==saved
    assert core.get_project(pid)==project
    assert core.fingerprint(path)==initial['source_fingerprint']


def test_independent_slot_revision_and_erase(review):
    pid = review
    old = request(pid)
    first = rn.save(pid, old)
    second = rn.save(pid, dict(old, expected_version=1,notes=[],marks={}))
    assert second['version']==2 and not second['notes'] and not second['marks']
    assert first['notes'] and first['marks']
    assert rn.read(pid,'export','a')['version']==0
    with pytest.raises(ValueError,match='视频已变化'):
        rn.save(pid,dict(old,source='export'))
    exp = request(pid, 'export')
    exp['notes'][0].update(at=0.,end=5.5,rect=None,category='口播',status='done')
    exp['marks']['stutter|2.6|3|2.85']='done'
    saved = rn.save(pid, exp)
    assert rn.read(pid,'asset','a')==second
    assert saved == rn.read(pid,'export','a') and saved['version']==1


def test_identical_size_timestamp_replacement_and_stale_writer(review):
    pid=review
    old = request(pid)
    saved = rn.save(pid, old)
    f = Path(core.get_project(pid)['assets'][0]['path'])
    st=f.stat()
    f.write_bytes(b'changed')
    os.utime(f,ns=(st.st_atime_ns,st.st_mtime_ns))
    assert f.stat().st_size==st.st_size
    reset=rn.read(pid,'asset','a')
    assert reset['fingerprint']!=saved['fingerprint'] and not reset['notes'] and not reset['marks']
    with pytest.raises(ValueError,match='视频已变化'):
        rn.save(pid,dict(old,expected_version=1))


def test_conflicts_and_corruption_never_overwrite(review):
    pid=review
    body = request(pid)
    def attempt(i):
        try:
            return rn.save(pid, dict(body, notes=[dict(body['notes'][0],text=str(i))]))
        except ValueError as e:
            assert '其他窗口更新' in str(e)
            return None
    with ThreadPoolExecutor(max_workers=4) as pool:
        saved = [r for r in pool.map(attempt, range(4)) if r]
    assert saved == [rn.read(pid,'asset','a')]
    file = next((core.project_dir(pid)/'review_notes').glob('*.json'))
    file.write_text('{broken',encoding='utf8')
    with pytest.raises(ValueError,match='未覆盖'):
        rn.save(pid,dict(body,expected_version=1))
    assert file.read_text(encoding='utf8')=='{broken'


@pytest.mark.parametrize('change',[
    dict(at=-.2),dict(at=True),dict(at=float('nan')),dict(end=7),dict(end=1),
    dict(rect=[.1,.6,.8,.5]),dict(rect=[.1,.1,0,.1]),dict(rect=[1,2]),
    dict(rect=[False,0,.2,.4]),dict(category='批注'),dict(id='../注释'),
    dict(text='   '),dict(text='x'*501),dict(status='clear'),dict(extra='unknown'),
])
def test_note_validation(review,change):
    body = request(review)
    body['notes'][0].update(change)
    with pytest.raises(ValueError):
        rn.save(review, body)
    assert rn.read(review,'asset','a')['version']==0


def test_marks_metadata_and_registration_checks(review,monkeypatch):
    pid=review
    body=request(pid)
    for extra in [dict(marks={'shake|1|2|3':'keep'}),dict(marks={'__proto__':'keep'}),
                  dict(marks={'soft|1|1.5|1':'pending'}),dict(expected_version=False),
                  dict(notes=body['notes']*2),dict(path='injected.mp4'),dict(source='reference')]:
        with pytest.raises(ValueError):
            rn.save(pid, dict(body,**extra))
    with pytest.raises(ValueError):
        rn.read(pid,'asset','missing')
    monkeypatch.setattr(media,'probe',lambda _:dict(width=0,height=0,fps=0,duration=10))
    with pytest.raises(ValueError,match='帧率'):
        rn.read(pid,'export','a')
