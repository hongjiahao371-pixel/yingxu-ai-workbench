"""Protected screen previews, with no camera decoder, hardware codec or server."""
from copy import deepcopy
from contextlib import nullcontext
from fractions import Fraction
import json
import struct
from types import SimpleNamespace as NS

import av
import av.codec.hwaccel
import av.video.reformatter
import numpy as np
import pytest

from backend import core, layer_camera, layer_native, layer_rebuild, layer_store, layer_stream as stream


def recipe():
    screen = dict(private=True,
                  masks=[dict(kind='fill', points=[[30, 30], [70, 30], [70, 70], [30, 70]],
                              start=0, end=2, strength=20)],
                  curves=[[min(255, i + j) for i in range(256)] for j in [1, 2, 3]])
    return dict(version=2, width=3840, height=2160, fps=[30, 1], frames=5, layers=[
        dict(start=0, end=2, src=0, ids=[1, 2], screen=screen),
        dict(start=2, end=4, hold=1),
        dict(start=4, end=5, src=0, ids=[4], screen=deepcopy(screen))])


def origin(r):
    return dict(mode='recipe', rebuilt=True, master=dict(original='camera-path-not-public.mp4'),
                recipe=layer_rebuild.pack(r))


def media():
    return dict(kind='video', width=3840, height=2160, frames=5)


def test_select_preserves_holds_and_lut_order():
    r = recipe()
    checked, frames, lut = stream.select(origin(r), media())
    assert checked == r
    assert [(f[0], f[2]) for f in frames] == [(1, 0), (2, 1), (2, 1), (2, 1), (4, 0)]
    assert frames[2] is frames[1] is frames[3]
    assert all('curves' not in f[1] and f[1]['private'] and f[1]['masks'] for f in frames)
    assert lut == r['layers'][0]['screen']['curves']
    # A LUT change across a hold must be applied once by the host, never twice.
    r['layers'][2]['screen']['curves'][0][2] = 99
    _, frames, lut = stream.select(origin(r), media())
    assert lut == [list(range(256))] * 3
    assert frames[2] is frames[1] is frames[3]
    assert frames[3][1]['curves'][0][2] == 3
    assert frames[4][1]['curves'][0][2] == 99


def test_select_rejects_unsupported_recipes_and_ambiguous_privacy():
    spec = origin(recipe())
    for changes in [dict(protected=True), dict(extra=[{}]), dict(color={'masks': [{}]}),
                    dict(rebuilt=False), dict(mode='direct'), dict(master=None)]:
        assert stream.select(dict(spec, **changes), media()) is None
    for changes in [dict(kind='image'), dict(width=1920), dict(frames=6)]:
        assert stream.select(spec, dict(media(), **changes)) is None
    for changes in [dict(private=1), dict(masks=None), dict(unknown=True), dict(curves=[[400] * 256] * 3)]:
        r = recipe()
        r['layers'][0]['screen'].update(changes)
        assert stream.select(origin(r), media()) is None
    r = recipe()
    r['layers'][2]['ids'] = [0]
    assert stream.select(origin(r), media()) is None


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(core, 'DATA', tmp_path)
    core.init()
    pid = core.create_project('屏幕隐私')['id']
    path = tmp_path / 'private-source.mp4'
    path.write_bytes(b'camera-is-not-an-http-response')
    ref = layer_native.reference(path)
    doc = dict(version=8, schema=60, fps=30,
               items=[dict(kind='video', source=k,start=0,end=5) for k in ('screen', 'same_file')],
               media=dict(screen=media(), same_file=media()))
    row = dict(doc=doc, base=0, directory='layers', files=dict(same_file=ref), origins=dict(
        screen=dict(origin(recipe()), master=ref), same_file=dict(mode='direct')))
    with core.connect() as db:
        layer_store._write(db, pid, row)
    return pid, path, row


def test_only_protected_local_stream_is_published(project):
    pid, path, row = project
    assert not layer_camera._catalog(pid, row)
    plans = dict(stream.plans(pid, row))
    assert layer_native.timeline_sources(pid)['clips'] == plans
    assert set(plans) == {'screen'}
    p = plans['screen']
    assert p['screenUrl'] == f'/api/projects/{pid}/layers/stream/screen/8'
    assert p['ids'] == [1, 2, 2, 2, 4]
    assert p['curves'] == recipe()['layers'][0]['screen']['curves'][::-1]
    published = json.dumps(p)
    for value in (path.name, 'original', 'master', 'camera/', 'indexUrl', 'masks', 'private', 'points'):
        assert value not in published
    for changes in (dict(hidden=True), dict(protected=True), dict(source='../screen')):
        doc = dict(row['doc'], items=[dict(kind='video', **dict({'source': 'screen'}, **changes))])
        assert not dict(stream.plans(pid, dict(row, doc=doc)))
    assert not dict(stream.plans(pid, dict(row, doc=dict(row['doc'], fps=25))))


def test_feed_rejects_stale_versions_unknown_keys_bad_intervals_and_changed_media(project, monkeypatch):
    pid, path, row = project
    monkeypatch.setattr(stream, '_pictures', lambda *_: pytest.fail('unexpected source decode'))
    for args in [('screen', 7, 0, 1), ('same_file', 8, 0, 1), ('../screen', 8, 0, 1),
                 ('screen', 8, -1, 1), ('screen', 8, 1, 1), ('screen', 8, 0, 6)]:
        with pytest.raises(ValueError):
            list(stream.feed(pid, *args))
    monkeypatch.setattr(layer_store, '_revision', lambda *_: 1)
    with pytest.raises(ValueError):
        list(stream.feed(pid, 'screen', 8, 0, 1))
    monkeypatch.setattr(layer_store, '_revision', lambda *_: 0)
    path.write_bytes(b'changed')
    with pytest.raises(ValueError):
        list(stream.feed(pid, 'screen', 8, 0, 1))


def test_feed_masks_before_encoding_including_random_start_on_hold(project, monkeypatch):
    """Keep the real layer_screen.process; replace only input and output codecs."""
    pid, path, _ = project
    image = np.zeros((2160, 3840, 3), np.uint8)
    image[48, 48] = [99, 123, 157]
    tb = Fraction(1, 30)
    codec = NS(color_range=1, color_trc=1, color_primaries=1, colorspace=1)
    video = NS(width=3840, height=2160, average_rate=30, time_base=tb, codec_context=codec,
               sample_aspect_ratio=1, start_time=0)

    def decode(stream):
        for i in range(5):
            yield NS(pts=i, is_corrupt=False, rotation=0, time_base=tb, to_ndarray=lambda: image)

    def source(name, **kwargs):
        assert name == str(path)
        return nullcontext(NS(streams=NS(video=[video]), seek=lambda *_a, **_k: None, decode=decode))

    class Packet(bytes):
        size = 3
        is_keyframe = True

    def encode(frame):
        out = Packet(frame.image[48, 48].tobytes())
        out.pts = frame.pts
        return [out]

    monkeypatch.setattr(av.codec.hwaccel, 'HWAccel', lambda *_a, **_k: None)
    monkeypatch.setattr(av, 'open', source)
    monkeypatch.setattr(av.video.reformatter, 'VideoReformatter',
                        lambda: NS(reformat=lambda frame, **_opts: frame))
    monkeypatch.setattr(av, 'VideoFrame', NS(from_ndarray=lambda im, **_opts: NS(image=im)))
    monkeypatch.setattr(stream, '_encoder', lambda _rate: NS(time_base=tb, encode=encode))
    for begin in (0, 2):
        packets = list(stream.feed(pid, 'screen', 8, begin, 5))
        assert len(packets) == 5 - begin
        for n, payload in enumerate(packets, begin):
            wanted = [1, 2, 2, 2, 4][n]
            assert struct.unpack('<6I', payload[:24]) == (3, n, wanted, round(wanted * tb * 1000000), 0, 1)
            assert payload[24:] == bytes([220] * 3)
    assert image[48, 48].tolist() == [99, 123, 157]


def test_user_trim_is_a_bound_on_stream(project,monkeypatch):
    pid,_,row=project
    row['doc']['items'][0].update(start=130,end=132,offset=1)
    with core.connect() as db:
        layer_store._write(db,pid,row)
    monkeypatch.setattr(stream,'_pictures',lambda *args:iter([args[-2:]]))
    assert list(stream.feed(pid,'screen',8,1,3))==[(1,3)]
    for bounds in ((0,2),(1,4)):
        with pytest.raises(ValueError):
            list(stream.feed(pid,'screen',8,*bounds))
