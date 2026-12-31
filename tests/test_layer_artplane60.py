"""Native vector art must not drop actions, unmask a camera, or bake a grade."""
from copy import deepcopy

import cv2 as cv
import numpy as np
import pytest

from backend import core, layer_artplane as plane, layer_native, layer_rebuild, layer_store


def recipe():
    line = dict(kind='line', width=8, bgr=[14, 85, 247], **{'from': [120, 110], 'to': [185, 226]})
    return dict(version=2, frames=5, width=3840, height=2160, fps=[30, 1],
                layers=[dict(src=0, ids=[0, 2, 4, 6, 8]),
                        dict(start=1, end=4, decorate=[dict(items=[line])] * 3)],
                grade=[[1., 0., 0., 3.], [0., .8, 0., 0.], [0., 0., 1., -2.]])


def origin(r):
    return dict(mode='recipe', rebuilt=True, recipe=layer_rebuild.pack(r))


def test_split_preserves_plate_and_grade_and_fails_closed():
    r = recipe()
    spec = origin(r)
    before = deepcopy(r)
    base, desc = plane.split(spec, r)
    assert desc == {'kind': 'decorate'}
    assert base == dict(r, layers=[r['layers'][0]]) and before == r
    flat = layer_native._flatten(base, 60)
    assert flat['ids'] == [0, 2, 4, 6, 8] and flat['color_matrix'] == r['grade']
    for extra in [dict(extra=[{}]), dict(rebuilt=False), dict(protected=True),
                  dict(parts=dict(layers=[dict(protected=True)]))]:
        assert plane.split(dict(spec, **extra), r) is None
    for bad in [dict(diagram=dict(type='sample', title='A')),
                dict(diagram=dict(type='continuous', title='B')),
                dict(decorate=[]), dict(mask='pixelate'), dict(protected=True),
                dict(diagram=dict(type='wait', title='X', src=2)),
                dict(r['layers'][1], edit={'opacity': .8})]:
        assert plane.split(spec, dict(r, layers=[r['layers'][0], bad])) is None
    assert plane.split(spec, dict(r, layers=[dict(r['layers'][0], screen={}), r['layers'][1]])) is None


@pytest.mark.parametrize('kind', ['detect', 'wait', 'reticle'])
def test_hold_cache_never_combines_distinct_drawing_commands(monkeypatch, kind):
    diagram = dict(type=kind, title='title')
    r = recipe()
    art = dict(diagram=diagram)
    r['layers'][1] = art
    assert plane.split(origin(r), r)[1] == {'kind': kind}
    calls = []
    seen = {}

    def record(_img, *args, **kwargs):
        calls.append(repr((args, kwargs)))

    monkeypatch.setattr(plane.layer_diagram, 'vector', record)
    monkeypatch.setattr(plane.layer_diagram, 'label', record)
    for j in range(240):
        calls.clear()
        plane.layer_diagram.draw(None, diagram, j, {}, (), None)
        state = plane._state(art, j)
        assert seen.setdefault(state, tuple(calls)) == tuple(calls), j
    assert len(seen) < 100


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(core, 'DATA', tmp_path)
    core.init()
    pid = core.create_project('图示叠加')['id']
    camera = tmp_path / 'camera.mp4'
    # No camera demux or decoding is needed to retrieve a vector plane.
    camera.write_bytes(b'no video payload')
    spec = dict(origin(recipe()), master=layer_native.reference(camera))
    doc = dict(version=8, schema=60, fps=30, items=[dict(kind='video', source='shot')],
               media=dict(shot=dict(kind='video', width=3840, height=2160, frames=5)))
    row = dict(doc=doc, base=0, directory='layers', origins=dict(shot=spec), files={})
    with core.connect() as db:
        layer_store._write(db, pid, row)
    return pid, row


def test_sparse_rgba_pregrade_boundaries_and_random_start(project):
    pid, _ = project
    frames = list(plane.frames(pid, 'shot', 8, 0, 5))
    assert [p[0] for p in frames] == list(range(5))
    assert frames[0][1:] == frames[4][1:] == (0, 0, 0, 0, b'')
    assert frames[1][1:] == frames[2][1:] == frames[3][1:]
    assert list(plane.frames(pid, 'shot', 8, 2, 4)) == frames[2:4]
    n, x, y, w, h, raw = frames[1]
    assert n == 1 and 0 < x < 120 and 0 < y < 110 and 0 < w < 110 and 0 < h < 150
    overlay = np.frombuffer(raw, np.uint8).reshape(h, w, 4)
    assert overlay[110-y, 120-x].tolist() == [247, 85, 14, 255]
    assert np.all(overlay[:, :, :3] <= overlay[:, :, 3:])
    original = np.full((250, 250, 3), (212, 76, 117), np.uint8)
    expected = original.copy()
    plane.layer_print.decorate(expected, recipe()['layers'][1]['decorate'][0])
    base = original[y:y+h, x:x+w]
    base[:] = np.rint(overlay[:, :, 2::-1] + base * (1 - overlay[:, :, 3:] / 255))
    assert cv.norm(original, expected, cv.NORM_INF) <= 4


def test_shared_private_source_stale_version_and_range(project):
    pid, row = project
    for args in [(7, 0, 1), (8, -1, 1), (8, 0, 6), (8, 1, 1), (8, 0, True)]:
        with pytest.raises(ValueError):
            list(plane.frames(pid, 'shot', *args))
    hidden = deepcopy(row['origins']['shot'])
    hidden['recipe'] = layer_rebuild.pack(dict(layers=[dict(screen={'private': True})]))
    row['origins']['other'] = hidden
    with core.connect() as db:
        layer_store._write(db, pid, row)
    with pytest.raises(ValueError):
        list(plane.frames(pid, 'shot', 8, 0, 1))
