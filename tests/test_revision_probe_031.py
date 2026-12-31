from copy import deepcopy
from types import SimpleNamespace

import pytest
import backend
from backend import core, revision_media as media


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    path = tmp_path / 'test.mp4'
    path.write_bytes(b'test')
    project = dict(id='p', revision=0, fps=30,
                   assets=[dict(id='a', kind='video', path=str(path), duration=10)],
                   scenes=[dict(id='a1', asset_id='a', frames=30),
                           dict(id='a2', asset_id='a', frames=45, source_in=3.5, speed=2),
                           dict(id='a3', asset_id='a', frames=45, source_in=9)],
                   exports=[dict(id='e', path=str(path), revision=0, start=1, duration=2.5)])
    monkeypatch.setattr(core, 'get_project', lambda pid: project)
    dummy = SimpleNamespace()
    monkeypatch.setattr(backend, 'visual_probe', dummy, raising=False)
    return project, path, dummy


def payload(**patch):
    return dict(dict(source='scene', id='a2', expected_revision=0), **patch)


def test_probe_scene_uses_only_timeline_source_range(fixture):
    p, path, dummy = fixture
    original = deepcopy(p)
    called = []
    def scan(file, **args):
        called.append((file, args))
        return dict(samples=18, windows=[], notes=['ok'], other='internal')
    dummy.scan = scan
    result = media.probe_project('p', payload())
    assert called == [(str(path), dict(start=3.5, end=6.5, hz=6, limit=120))]
    assert result['timing'] == dict(start=3.5, end=6.5, timeline=1, speed=2)
    assert 'other' not in result and str(path) not in str(result)
    assert result['samples'] == 18 and result['notes'] == ['ok']
    assert media.probe_project('p', payload(id='a3'))['timing']['end'] == 10
    assert p == original


def test_probe_render_uses_current_file_and_its_local_cuts(fixture):
    p, path, dummy = fixture
    def inspect(file, cuts):
        assert file == str(path) and cuts == [1.5]
        return dict(samples=5, flags=[dict(at=1.5, kind='切点', detail='待核对')])
    dummy.inspect_render = inspect
    body = payload(source='export', id='e')
    result = media.probe_project('p', body)
    assert result['cuts'] == 1 and result['flags'][0]['at'] == 1.5
    assert result['timing'] == dict(start=0, end=2.5, timeline=1, speed=1)
    p['exports'][0]['revision'] = -1
    with pytest.raises(ValueError, match='版本'):
        media.probe_project('p', body)


def test_probe_rejects_missing_ids_arbitrary_paths_and_hidden_footage(fixture):
    p, path, dummy = fixture
    for body in [[], {}, payload(id='a'), payload(source='path'), payload(expected_revision=False),
                 payload(path=str(path)), payload(expected_revision=1), payload(id='../../test.mp4')]:
        with pytest.raises(ValueError):
            media.probe_project('p', body)
    p['scenes'][1]['mosaic'] = {'x':0}
    with pytest.raises(ValueError, match='遮挡'):
        media.probe_project('p', payload())


def test_probe_refuses_stale_results_and_limits_parallel_work(fixture):
    p, path, dummy = fixture
    def scan(file, **kwargs):
        with pytest.raises(ValueError, match='正在抽样'):
            media.probe_project('p', payload())
        path.write_bytes(b'file changed')
        return dict(samples=1)
    dummy.scan = scan
    with pytest.raises(ValueError, match='已变化'):
        media.probe_project('p', payload())
    def update(file, **kwargs):
        p['revision'] += 1
        return dict(samples=1)
    dummy.scan = update
    with pytest.raises(ValueError, match='版本'):
        media.probe_project('p', payload())


def test_probe_post_is_local_and_read_only(fixture):
    from fastapi.testclient import TestClient
    from backend.server import app
    _, _, dummy = fixture
    dummy.scan = lambda *args, **kwargs: dict(samples=5)
    endpoint = '/api/projects/p/revision-probe'
    with TestClient(app) as client:
        assert client.post(endpoint, json=payload()).status_code == 403
        resp = client.post(endpoint, json=payload(), headers={'X-Workbench':'1'})
        assert resp.status_code == 200 and resp.json()['samples'] == 5
