"""Tiny isolated projects. No tests rely on the installed data directory."""
import errno
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import core, scratch61, vault61 as vault


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    data = tmp_path / 'data'
    data.mkdir()
    monkeypatch.setattr(core, 'DATA', data)
    core.init()


def asset(source):
    return dict(id=core.uid(), name=source.name, path=str(source),
                kind='video', fingerprint=core.fingerprint(source))


@pytest.fixture
def project(tmp_path):
    source = tmp_path / '原片.mp4'
    source.write_bytes(b'first')
    p = core.create_project('独立工程', assets=[asset(source)], script='一',
                            chat=['not part of the backup'], exports=[{'path':'past-export'}])
    return p['id'], source


def _edit(pid, source, content):
    p = core.get_project(pid)
    source.write_bytes(content)
    p.update(assets=[asset(source)], revision=p['revision']+1, script=content.decode())
    core.save_project(p)


def _ids(pid):
    return [e['manifest']['id'] for e in vault.read_catalog(vault.root(pid))]


def _snapshot(pid):
    v = vault.root(pid)
    return {f.name:f.read_bytes() for f in v.iterdir()
            if f.is_file() and f.name != 'writer.lock'}


@pytest.fixture
def two(project):
    pid, src = project
    old = vault.backup(pid)['id']
    _edit(pid, src, b'second')
    latest = vault.backup(pid)['id']
    return pid, src, latest, old


def test_two_complete_generations_and_repeated_backup(two):
    pid, src, latest, old = two
    before = _snapshot(pid)
    repeat = vault.backup(pid)
    assert repeat['reused'] and repeat['id'] == latest and repeat['written'] == 0
    assert _snapshot(pid) == before and _ids(pid) == [latest, old]
    _edit(pid, src, b'third')
    third = vault.backup(pid)
    assert _ids(pid) == [third['id'], latest]
    assert {f.read_bytes() for f in vault.root(pid).glob('*.blob')} == {b'second', b'third'}
    for uid in _ids(pid):
        assert vault.verify(pid, uid)
    with pytest.raises(ValueError):
        vault.restore(pid, old)
    assert not (vault.root(pid) / 'pending.json').exists()
    assert scratch61.status(vault.root(pid) / 'scratch')['count'] == 0


def test_timestamp_only_save_does_not_displace_rollback(two, monkeypatch):
    pid, _, latest, old = two
    monkeypatch.setattr(core, 'now', lambda: '2042-12-25 00:00:00')
    core.save_project(core.get_project(pid))
    result = vault.backup(pid)
    assert result['reused'] and _ids(pid) == [latest, old]


def test_content_reuse_and_independent_restoration(project):
    pid, src = project
    alias = src.with_name('副机位.mp4')
    alias.write_bytes(src.read_bytes())
    p = core.get_project(pid)
    p['assets'].append(asset(alias))
    core.save_project(p)
    first = vault.backup(pid)
    assert first['written'] == len(b'first')
    objects = list(vault.root(pid).glob('*.blob'))
    assert len(objects) == 1 and not objects[0].samefile(src) and not objects[0].samefile(alias)
    p['script'] = '仅改口播'
    core.save_project(p)
    latest = vault.backup(pid)
    assert latest['written'] == 0 and _ids(pid) == [latest['id'], first['id']]
    original = core.get_project(pid)
    before = _snapshot(pid)
    assert 'not part of the backup' not in before['catalog.json'].decode()
    src.write_bytes(b'changed')
    alias.unlink()
    restored = vault.restore(pid, first['id'])
    assert restored != pid and core.get_project(pid) == original
    assert _snapshot(pid) == before and src.read_bytes() == b'changed' and not alias.exists()
    q = core.get_project(restored)
    assert q['script'] == '一' and q['chat'] == [] and q['exports'] == []
    assert len(q['assets']) == 2
    for a in q['assets']:
        path = Path(a['path'])
        assert path.is_relative_to(core.project_dir(restored))
        assert path.read_bytes() == b'first' and not path.samefile(objects[0])
        assert a['fingerprint'] == core.fingerprint(path)
    assert scratch61.status(core.DATA / 'scratch61')['count'] == 0


@pytest.mark.parametrize('fault', ['space','offline','copy','publish','before_copy','source_change','edit_change'])
def test_failed_backup_keeps_both_and_allows_retry(two, fault, monkeypatch):
    pid, src, latest, old = two
    _edit(pid, src, b'new source')
    original = _snapshot(pid)
    changed = False

    def progress(value, message):
        nonlocal changed
        if fault == 'before_copy' and 40 <= value < 50 and not changed:
            src.write_bytes(b'mutated after scan, before write')
            changed = True
        if value >= 50 and not changed:
            if fault == 'source_change':
                src.write_bytes(b'another source')
            elif fault == 'edit_change':
                p = core.get_project(pid)
                p['script'] = 'new edit'
                core.save_project(p)
            changed = True

    def fail(*args, **kwargs):
        raise OSError(errno.ENOSPC, 'no space')

    with monkeypatch.context() as patch:
        if fault == 'space':
            patch.setattr(vault.shutil, 'disk_usage', lambda dest: SimpleNamespace(free=0))
        elif fault == 'offline':
            src.unlink()
        elif fault == 'copy':
            patch.setattr(vault.shutil, 'copyfileobj', fail)
        elif fault == 'publish':
            replace = vault.os.replace
            def interrupted(source, target):
                if Path(target).name == 'catalog.json':
                    fail()
                return replace(source, target)
            patch.setattr(vault.os, 'replace', interrupted)
        with pytest.raises((ValueError, OSError)):
            vault.backup(pid, progress)
    assert _snapshot(pid) == original
    assert _ids(pid) == [latest, old]
    assert vault.verify(pid, latest) and vault.verify(pid, old)
    assert scratch61.status(vault.root(pid) / 'scratch')['count'] == 0
    _edit(pid, src, b'retry')
    result = vault.backup(pid)
    assert _ids(pid) == [result['id'], latest]


@pytest.mark.parametrize('fault', ['manifest', 'blob', 'low_space', 'rebind'])
def test_restore_failure_is_atomic(two, fault, monkeypatch):
    pid, src, latest, old = two
    v = vault.root(pid)
    original = core.get_project(pid)
    if fault == 'manifest':
        data = json.loads((v / 'catalog.json').read_text('utf8'))
        data['entries'][0]['manifest']['project']['script'] = 'changed'
        core.write_json(v / 'catalog.json', data)
    elif fault == 'blob':
        item = vault.selected(v, latest)['manifest']['files'][0]
        (v / (item['sha'] + '.blob')).write_bytes(b'spoilt')
    elif fault == 'low_space':
        monkeypatch.setattr(vault.shutil, 'disk_usage', lambda dest: SimpleNamespace(free=0))
    elif fault == 'rebind':
        def fail(*args):
            raise ValueError('cannot rebind')
        monkeypatch.setattr(vault, 'rebind', fail)
    before = _snapshot(pid)
    with pytest.raises(ValueError):
        vault.restore(pid, latest)
    assert _snapshot(pid) == before and vault.verify(pid, old)
    assert core.list_projects() == [original] and src.read_bytes() == b'second'
    assert not list((core.DATA / 'projects').glob('*'))
    assert scratch61.status(core.DATA / 'scratch61')['count'] == 0


@pytest.mark.parametrize('pid', ['','..','../external','x/y','C:/outside','a'*65,None])
def test_invalid_ids_fail_before_creating_any_backup(pid):
    with pytest.raises(ValueError):
        vault.backup(pid)
    assert not (core.DATA / 'backups61').exists()


def test_exclusive_lock_guards_backup_verify_and_restore(two):
    pid, _, latest, _ = two
    before = _snapshot(pid)
    with vault.exclusive(vault.root(pid)):
        for function, args in [(vault.backup, (pid,)), (vault.verify, (pid, latest)),
                               (vault.restore, (pid, latest))]:
            with pytest.raises(ValueError, match='正在执行'):
                function(*args)
    assert _snapshot(pid) == before and vault.verify(pid, latest)


@pytest.mark.parametrize('damaged', ['latest', 'rollback'])
def test_rotating_damaged_history_stops_before_publish(two, damaged):
    pid, src, latest, old = two
    _edit(pid, src, b'third')
    v = vault.root(pid)
    uid = old if damaged == 'rollback' else latest
    item = vault.selected(v, uid)['manifest']['files'][0]
    (v / (item['sha'] + '.blob')).write_bytes(b'mutated backup')
    before = _snapshot(pid)
    with pytest.raises(ValueError):
        vault.backup(pid)
    assert _ids(pid) == [latest, old]
    assert _snapshot(pid) == before
    assert vault.verify(pid, old if damaged == 'latest' else latest)


def test_recovery_only_reclaims_recorded_uncommitted_objects(two):
    pid, _, latest, old = two
    v = vault.root(pid)
    payload = b'not yet published'
    orphan_hash = hashlib.sha256(payload).hexdigest()
    orphan = v / (orphan_hash + '.blob')
    orphan.write_bytes(payload)
    unrelated = v / ('a' * 64 + '.blob')
    unrelated.write_bytes(b'not in the journal')
    kept_hash = vault.selected(v, old)['manifest']['files'][0]['sha']
    plan = dict(project=pid, objects=[kept_hash, orphan_hash])
    core.write_json(v / 'pending.json', dict(plan=plan, checksum=vault.signature(plan)))
    assert vault.backup(pid)['reused']
    assert _ids(pid) == [latest, old]
    assert vault.verify(pid, latest) and vault.verify(pid, old)
    assert not orphan.exists() and not (v / 'pending.json').exists()
    assert unrelated.read_bytes() == b'not in the journal'


def test_busy_project_blocked_without_touching_generations(two, monkeypatch):
    pid, _, _, _ = two
    before = _snapshot(pid)
    monkeypatch.setitem(core.PROJECT_TASKS, pid, 'busy')
    with pytest.raises(ValueError):
        vault.backup(pid)
    assert _snapshot(pid) == before
