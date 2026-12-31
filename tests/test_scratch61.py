import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from backend import scratch61 as scratch


def _worker(root, body):
    return subprocess.run(
        [sys.executable, '-B', '-X', 'utf8', '-c',
         'import os, sys, json\nfrom pathlib import Path\n'
         'from backend import scratch61 as s\nroot=Path(sys.argv[1])\n' + body,
         str(root)], cwd=Path(__file__).resolve().parents[1],
        capture_output=True, encoding='utf8', timeout=20)


def _abandon(root):
    child = _worker(root, """
with s.temporary(root, 'qa') as tmp:
    (tmp/'fixture.bin').write_bytes(b'fixture')
    print(tmp, flush=True)
    os._exit(7)
""")
    assert child.returncode == 7, child.stderr
    return Path(child.stdout.strip())


@pytest.mark.parametrize('failure', [None, RuntimeError, KeyboardInterrupt])
def test_cleanup_on_exit_and_failure(tmp_path, failure):
    def invoke():
        with scratch.temporary(tmp_path, '试剪/../../工程') as tmp:
            assert tmp.parent.parent == tmp_path
            (tmp / 'sample').write_bytes(b'123')
            assert scratch.status(tmp_path)['bytes'] == 3
            assert scratch.reap(tmp_path)['active'] == 1
            assert (tmp / 'sample').read_bytes() == b'123'
            if failure:
                raise failure()
    if failure is None:
        invoke()
    else:
        with pytest.raises(failure):
            invoke()
    assert not list(tmp_path.iterdir())


def test_reap_only_orphan_while_other_process_checks_live_lock(tmp_path):
    orphan = _abandon(tmp_path)
    with scratch.temporary(tmp_path, 'live') as live:
        data = live / 'working'
        data.write_bytes(b'live')
        state = scratch.status(tmp_path)
        assert (state['active'], state['pending'], state['bytes']) == (1, 1, 11)
        child = _worker(tmp_path, 'print(json.dumps(s.reap(root)))')
        assert child.returncode == 0, child.stderr
        result = json.loads(child.stdout)
        assert (result['active'], result['removed'], result['bytes']) == (1, 1, 7)
        assert not orphan.parent.exists()
        assert data.read_bytes() == b'live'
    assert scratch.reap(tmp_path)['count'] == 0


def test_unknown_or_replaced_sessions_are_never_reaped(tmp_path):
    orphan = _abandon(tmp_path)
    copied = tmp_path / ('yx-' + 'f' * 32)
    shutil.copytree(orphan.parent, copied)
    original = tmp_path / 'keep'
    orphan.rename(original)
    orphan.mkdir()
    user_file = orphan / 'new'
    user_file.write_bytes(b'my project')
    assert scratch.reap(tmp_path)['removed'] == 0
    assert user_file.read_bytes() == b'my project'
    assert (copied / 'files' / 'fixture.bin').read_bytes() == b'fixture'
    assert (original / 'fixture.bin').read_bytes() == b'fixture'


def test_published_folder_survives_and_lease_is_removed(tmp_path):
    published = tmp_path / 'project'
    with scratch.temporary(tmp_path, 'publish') as tmp:
        (tmp / 'content').write_bytes(b'complete')
        tmp.rename(published)
    assert not tmp.parent.exists()
    assert (published / 'content').read_bytes() == b'complete'


def test_linked_files_and_directories_do_not_lose_originals(tmp_path):
    source = tmp_path / 'originals'
    source.mkdir()
    image = source / 'source.png'
    image.write_bytes(b'source')
    with scratch.temporary(tmp_path, 'linked') as tmp:
        os.link(image, tmp / 'alias.png')
        if os.name == 'nt':
            import _winapi
            _winapi.CreateJunction(str(source), str(tmp / 'link'))
        else:
            (tmp / 'link').symlink_to(source, target_is_directory=True)
        assert scratch.status(tmp_path)['bytes'] == 6
    assert not tmp.exists()
    assert image.read_bytes() == b'source'


@pytest.mark.skipif(os.name != 'nt', reason='Windows exclusive file deletion')
def test_busy_file_is_retried_without_masking_original_failure(tmp_path):
    try:
        with pytest.raises(RuntimeError, match='original'):
            with scratch.temporary(tmp_path, 'busy') as tmp:
                stream = (tmp / 'open').open('wb')
                raise RuntimeError('original')
        assert scratch.status(tmp_path)['pending'] == 1
    finally:
        stream.close()
    assert scratch.reap(tmp_path)['removed'] == 1
    assert not list(tmp_path.iterdir())
