"""Image and audio packets must retain their meaning across MCP and CLI."""
import base64
import copy
import json
from pathlib import Path

import pytest
import agent_mcp
import yingxu_cli as cli


def block(payload, mime='image/jpeg'):
    return {'type': mime.split('/')[0], 'mimeType': mime,
            'data': base64.b64encode(payload).decode('ascii')}


def packet():
    return {
        'frame': block(b'main', 'image/png'), 'seconds': 1.125,
        'evidence_id': 'abc', 'review_status': 'extracted_only', 'quality_approved': False,
        'source_frames': [
            {'indexes': [0, 1, 2, 3], 'frame': block(b'source0')},
            {'indexes': [4, 5], 'frame': block(b'source1')},
        ],
        'sequence_frames': [
            {'scene_id': 'shot17', 'frame': block(b'sequence0')},
            {'scene_id': 'shot18', 'frame': block(b'sequence1')},
        ],
        'comparison_frames': [
            {'asset_id': asset, 'name': '同名图.jpg', 'seconds': 1.25,
             'crop': [0, 0, .5, .5], 'frame': block(asset.encode())}
            for asset in ['first', 'second']
        ],
        'audio': block(b'audio', 'audio/mpeg'),
    }


def media_in_order(value):
    return [value['frame'], *[row['frame'] for group in
            ('source_frames', 'sequence_frames', 'comparison_frames')
            for row in value[group]], value['audio']]


def test_cli_files_match_mcp_order_and_preserve_metadata(tmp_path, monkeypatch):
    original = packet()
    before = copy.deepcopy(original)
    bridge = agent_mcp.Bridge('http://127.0.0.1:8767', auto_start=False)
    bridge.ready = True
    monkeypatch.setattr(bridge, 'connect', lambda: None)
    monkeypatch.setattr(bridge, 'request', lambda *_: copy.deepcopy(original))
    response = bridge.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                              'params': {'name': 'tool_pack', 'arguments': {}}})
    mcp = [item for item in response['result']['content'] if item['type'] in ('image', 'audio')]
    root = tmp_path / '核对图'
    result = cli._save_media_blocks(original, root, 'tool_pack')
    assert original == before
    assert result['review_status'] == 'extracted_only' and result['quality_approved'] is False
    assert result['evidence_id'] == 'abc' and result['seconds'] == 1.125
    assert len(mcp) == 8 and len(list(root.iterdir())) == 8
    assert '"data"' not in json.dumps(result)
    for key in ('source_frames', 'sequence_frames', 'comparison_frames'):
        assert [{k: v for k, v in row.items() if k != 'frame'} for row in result[key]] == [
            {k: v for k, v in row.items() if k != 'frame'} for row in before[key]]
    for index, (saved, item) in enumerate(zip(media_in_order(result), mcp)):
        path = Path(saved['saved_path'])
        assert path.is_absolute() and path.parent == root.resolve()
        assert saved['media_index'] == index
        assert (saved['type'], saved['mimeType']) == (item['type'], item['mimeType'])
        assert path.read_bytes() == base64.b64decode(item['data'])
        assert saved['byte_count'] == path.stat().st_size
    assert result['frame']['saved_path'].endswith('.png')
    assert result['audio']['saved_path'].endswith('.mp3')


def test_identical_calls_do_not_overwrite_each_other(tmp_path, monkeypatch):
    monkeypatch.setattr(cli.time, 'time', lambda: 12345.0)
    other = tmp_path / 'tool_pack_12345000.jpg'
    other.write_bytes(b'keep')
    paths = set()
    for _ in range(2):
        reply = cli._save_media_blocks(packet(), tmp_path, 'tool_pack')
        paths.update(m['saved_path'] for m in media_in_order(reply))
    assert len(paths) == 16 and other.read_bytes() == b'keep'


@pytest.mark.parametrize('bad', ['not base64!', '', None, ['bad']])
def test_broken_late_frame_leaves_no_files_or_payload_in_error(tmp_path, bad):
    source = packet()
    source['comparison_frames'][1]['frame']['data'] = bad
    keep = tmp_path / 'unrelated.txt'
    keep.write_text('keep')
    with pytest.raises(ValueError, match=r'comparison_frames\[1\]') as error:
        cli._save_media_blocks(source, tmp_path, 'tool_pack')
    assert 'not base64!' not in str(error.value)
    assert list(tmp_path.iterdir()) == [keep]


def test_metadata_without_media_is_not_treated_as_a_frame(tmp_path):
    value = {'frame': 15, 'audio': {'type': 'narration'}, 'comparison_frames': [
        {'asset_id': 'x', 'seconds': 3.0}], 'items': [{'data': 'user note'}]}
    assert cli._save_media_blocks(value, tmp_path, 'inspect_frame') == value
    assert not list(tmp_path.iterdir())


def test_default_mime_and_safe_name(tmp_path):
    result = cli._save_media_blocks({'audio': {'type': 'audio', 'data': 'YWJj'}},
                                    tmp_path / 'media', '../wrong/dir')
    saved = result['audio']
    assert saved['mimeType'] == 'audio/wav'
    assert Path(saved['saved_path']).parent == (tmp_path / 'media').resolve()
    assert Path(saved['saved_path']).read_bytes() == b'abc'


def test_disk_error_removes_only_files_from_this_call(tmp_path, monkeypatch):
    source = packet()
    keep = tmp_path / 'previous.jpg'
    keep.write_bytes(b'original')
    real = cli.tempfile.NamedTemporaryFile
    attempts = 0

    def fail(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 3:
            raise OSError('disk full')
        return real(*args, **kwargs)
    monkeypatch.setattr(cli.tempfile, 'NamedTemporaryFile', fail)
    with pytest.raises(OSError, match='disk full'):
        cli._save_media_blocks(source, tmp_path, 'tool_pack')
    assert list(tmp_path.iterdir()) == [keep] and keep.read_bytes() == b'original'
