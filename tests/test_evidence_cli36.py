"""只用合成素材，测试环境无需下载视觉权重。"""
import json
from pathlib import Path

import av
import numpy as np
from PIL import Image
import pytest

import yingxu_evidence as cli
from backend import auto_director, revision_media, story_safety


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False), 'utf-8-sig')
    return path


def load(path):
    return json.loads(path.read_text('utf-8-sig'))


def video(path, layer):
    with av.open(str(path), 'w') as output:
        stream = output.add_stream('mpeg4', rate=10)
        stream.width, stream.height, stream.pix_fmt = 160, 96, 'yuv420p'
        for i in range(12):
            image = Image.new('RGB', (160, 96), 'green' if i == 0 else 'red')
            image.paste(layer, (10, 8), layer)
            frame = av.VideoFrame.from_image(image)
            output.mux(stream.encode(frame))
        output.mux(stream.encode())


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / '标注'
    folder.mkdir()
    rgba = np.zeros((20, 48, 4), 'uint8')
    rgba[2:-2, 2:-2, 3] = 255
    rgba[4:16, 16:32] = 255
    layer = Image.fromarray(rgba)
    layer.save(folder / '图注.png')
    Image.new('RGB', (160, 96), 'blue').save(folder / '静帧.jpg')
    video(folder / '参考.mp4', layer)
    save(tmp_path / 'schema.json', dict(edition=36, fps=10, assets={'s': dict(start=0, end=1.2)},
                                       units=[dict(id=8, frames=12, events=[['s', 0, 0, '开头']],
                                                   cues=[[0, 12, '开头']], needs=[], locked=True)]))
    save(folder / 'samples.json', dict(samples=[
        dict(name='甲', roles=['red'], path='参考.mp4', frame=1),
        dict(name='乙', roles=['blue'], path='静帧.jpg'),
        dict(name='丙', roles=['green'], path='参考.mp4', frame=0)]))
    plan = dict(segments=[dict(id=8, shots=[['s', 0, 12, 1, 'still', 'cut']],
                               labels=[[0, 12, 'TL', 'tag', '实拍']], fx=[], focus=[], music=[1, 0, -20])])
    report = dict(engine='0.36', result=cli.digest(plan), verified=False)
    save(tmp_path / 'draft.json', dict(plan=plan, report=report))
    save(folder / 'labels.json', dict(size=[160, 96], labels=[
        dict(segment=0, label=0, xy=[10, 8], png='图注.png')]))
    return tmp_path


def invoke(project, mode):
    args = (['bank', '--schema', str(project / 'schema.json'), '--verify-titles'] if mode == 'bank' else
            ['labels', '--record', str(project / 'draft.json')])
    manifest = 'samples.json' if mode == 'bank' else 'labels.json'
    output = project / f'{mode}.json'
    cli.main([*args, '--manifest', str(project / '标注' / manifest), '--out', str(output)])
    return load(output)


def rejects(project, mode):
    with pytest.raises(SystemExit) as error:
        invoke(project, mode)
    assert error.value.code == 2
    assert not (project / f'{mode}.json').exists()


def test_cli_to_content_proof(project, monkeypatch):
    class Colors:
        def images(self, frames):
            return np.eye(3)[[np.argmax(frame.mean(axis=(0, 1))) for frame in frames]]

    monkeypatch.setattr(cli.local_clip, 'FILES', {})
    monkeypatch.setattr(cli.local_clip, 'get', lambda: Colors())
    cfg = invoke(project, 'bank')
    plan, report = auto_director.decide(cfg, load(project / 'draft.json')['plan'])
    save(project / 'draft.json', dict(plan=plan, report=report))
    record = invoke(project, 'labels')
    assert cfg['verify_titles'] is cfg['require_content'] is True
    assert 'content_bank' not in load(project / 'schema.json')
    assert [r['name'] for r in cfg['content_bank']['rows']] == ['甲', '乙', '丙']
    assert len({r['vector'] for r in cfg['content_bank']['rows']}) == 3
    assert all('标注' not in str(obj) and '参考.mp4' not in str(obj) for obj in (cfg, record))
    assert record['plan'] == load(project / 'draft.json')['plan']
    assert record['report']['schema'] == cli.digest(cfg)
    assert record['report']['verified'] is False
    assert 'label_templates' not in load(project / 'draft.json')['report']
    path = project / '标注' / '参考.mp4'
    proof = dict(sha256=revision_media.fingerprint(path), sections=[dict(blocked=False, penalty=0, flags=[])])
    story_safety.add_content(cfg, record['plan'], record['report'], path, proof)
    check = proof['sections'][0]['content']
    assert check['label_tests'] == check['label_hits'] > 0
    assert {item['subject'] for item in check['observations']} == {'甲', '丙'}
    for mode in ('bank', 'labels'):
        before = (project / f'{mode}.json').read_bytes()
        with pytest.raises(SystemExit):
            invoke(project, mode)
        assert (project / f'{mode}.json').read_bytes() == before


def test_multiple_segments_and_labels(project):
    draft = project / 'draft.json'
    data = load(draft)
    item = data['plan']['segments'][0]['labels'][0]
    data['plan']['segments'].append(dict(labels=[item, [12, 24, 'MR', 'note', '第二条']]))
    data['report']['result'] = cli.digest(data['plan'])
    save(draft, data)
    manifest = project / '标注' / 'labels.json'
    doc = load(manifest)
    for j in (1, 0):
        doc['labels'].append(dict(doc['labels'][0], segment=1, label=j, xy=[20 + j, 8]))
    save(manifest, doc)
    result = invoke(project, 'labels')['report']['label_templates']
    assert len(result) == 3
    assert result[cli.digest([0, item])]['rect'][0] == 10 / 160
    assert result[cli.digest([1, item])]['rect'][0] == 20 / 160
    assert result[cli.digest([1, data['plan']['segments'][1]['labels'][1]])]['rect'][0] == 21 / 160


def test_bad_samples(project, monkeypatch):
    monkeypatch.setattr(cli.content_watch, 'bank', lambda _: pytest.fail('不应运行视觉模型'))
    monkeypatch.setattr(cli.local_clip, 'FILES', {})
    path = project / '标注' / 'samples.json'
    a, b, c = load(path)['samples']
    for samples in ([a], [a, a], [a, dict(b, name='甲', roles=['red'])], [a, dict(b, roles=[])],
                    [a, dict(b, roles=['x', 'x'])], [a, dict(b, roles='x')], [a, dict(b, frame=0)],
                    [a, dict(b, name='file://private')], [a, dict(b, unknown=True)],
                    [b, dict(a, frame=True)], [b, dict(a, frame=12)], [b, dict(a, frame=-1)],
                    [a, b, dict(c, name='甲')], [a, dict(b, path='https://example.invalid/a.jpg')]):
        save(path, dict(samples=samples))
        rejects(project, 'bank')
    for invalid in ('{"samples":[],"samples":[]}', '{"samples":NaN}', '{"samples":1e999}'):
        path.write_text(invalid, 'utf8')
        with pytest.raises(ValueError):
            cli.read_json(path)


def test_bad_templates(project):
    path = project / '标注' / 'labels.json'
    doc = load(path)
    row = doc['labels'][0]
    for labels in ([], [row, row], [dict(row, segment=False)], [dict(row, label=-1)], [dict(row, segment=1)],
                   [dict(row, xy=[114, 8])], [dict(row, xy=[4.5, 8])], [dict(row, xy=[3, -1])],
                   [dict(row, png='静帧.jpg')], [dict(row, extra=5)]):
        save(path, dict(doc, labels=labels))
        rejects(project, 'labels')
    save(path, doc)
    for mode, color in [('RGB', 'white'), ('RGBA', (0, 0, 0, 0)), ('RGBA', (0, 0, 0, 255))]:
        Image.new(mode, (32, 16), color).save(project / '标注' / '图注.png')
        rejects(project, 'labels')


def test_wrong_report(project):
    path = project / 'draft.json'
    obj = load(path)
    obj['plan']['segments'][0]['labels'][0][4] = '已改稿'
    save(path, obj)
    rejects(project, 'labels')


def test_reject_remote_model_before_loading(project, monkeypatch):
    monkeypatch.setenv('YINGXU_CLIP_DIR', '//host/weights')
    monkeypatch.setattr(cli.local_clip, 'get', lambda: pytest.fail('不应加载网络模型'))
    rejects(project, 'bank')


@pytest.mark.parametrize('path', ['../a.jpg', 'file:///bad', r'\\host\share\a', '//host/a',
                                  r'\\?\C:\raw.mp4', 'http://host/a', 'C:img.jpg', 'a.png:stream'])
def test_deny_nonlocal_before_stat(path, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(Path, 'lstat', lambda _: pytest.fail('不应访问路径'))
        with pytest.raises(ValueError):
            cli.local_file(path, output=True)
