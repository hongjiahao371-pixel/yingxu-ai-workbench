"""Owned, crash-recoverable scratch directories for isolated tests and jobs.

Only files inside the yielded directory are temporary. A separate lease contains
the original directory identities. Age, path prefixes and process IDs alone are
never evidence that a directory is safe to delete.
"""
from contextlib import contextmanager
import gc
import json
import logging
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import time
import uuid


_NAME = re.compile(r'yx-[0-9a-f]{32}')
_LEASE = '.yingxu-61'
_LOG = logging.getLogger(__name__)


def _identity(path, *, file=False):
    st = path.lstat()
    kind = stat.S_ISREG if file else stat.S_ISDIR
    if (not kind(st.st_mode)
            or getattr(st, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not st.st_ino or (file and st.st_nlink != 1)):
        raise ValueError('Unexpected scratch directory or lease')
    return [st.st_dev, st.st_ino]


def _lock(handle):
    # Lock a byte above the short JSON record so status() can still read it.
    if os.name == 'nt':
        import msvcrt
        handle.seek(8192)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        handle.seek(0)
    else:
        import fcntl
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _signature(run):
    return dict(format='yingxu-scratch-61', path=str(run), owner=_identity(run),
                lease=_identity(run / _LEASE, file=True))


def _owned(run, handle):
    """Validate the lease and its target. A staged payload may already be published."""
    handle.seek(0)
    st = os.fstat(handle.fileno())
    if not 0 < st.st_size < 8192:
        raise ValueError('Invalid lease size')
    record = json.loads(handle.read(st.st_size))
    signature = _signature(run)
    if (not isinstance(record, dict) or record.get('signature') != signature
            or signature['lease'] != [st.st_dev, st.st_ino]):
        raise ValueError('Unknown scratch lease')
    try:
        identity = _identity(run / 'files')
    except FileNotFoundError:
        return signature, False
    if record.get('payload') != identity:
        raise ValueError('Scratch directory was replaced')
    return signature, True


def _size(folder):
    """Never walk a link, junction or other reparse point."""
    size = 0
    stack = [folder]
    while stack:
        with os.scandir(stack.pop()) as entries:
            for entry in entries:
                try:
                    st = entry.stat(follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if getattr(st, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    continue
                if stat.S_ISDIR(st.st_mode):
                    stack.append(entry.path)
                elif stat.S_ISREG(st.st_mode):
                    size += st.st_size
    return size


def _release(run, handle):
    """A failed cleanup leaves the lease for retry, without masking a job error."""
    for attempt in range(3):
        try:
            if not handle.closed:
                signature, present = _owned(run, handle)
                if present:
                    # Supported Python ignores children of junctions in rmtree.
                    shutil.rmtree(run / 'files')
                handle.close()
            if signature != _signature(run):
                return False
            (run / _LEASE).unlink()
            run.rmdir()  # never delete unexpected siblings
            return True
        except (ValueError, RecursionError):
            return False
        except OSError:
            if attempt == 0:
                gc.collect()  # SQLite connections with cyclic references on Windows
            time.sleep(.05)
    return False


@contextmanager
def temporary(root: Path, purpose: str):
    """Yield a dedicated temporary path and clean up on every exit path."""
    root = Path(root)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    _identity(root)
    run = root.resolve(strict=True) / ('yx-' + uuid.uuid4().hex)
    run.mkdir(mode=0o700)
    payload = run / 'files'
    marker = run / _LEASE
    try:
        with marker.open('x+b', buffering=0) as handle:
            _lock(handle)
            payload.mkdir(mode=0o700)
            handle.write(json.dumps(dict(signature=_signature(run), payload=_identity(payload),
                                         purpose=str(purpose)[:80]),
                                    ensure_ascii=False).encode('utf8'))
            handle.flush()
            try:
                yield payload
            finally:
                if not _release(run, handle):
                    _LOG.warning('映序临时目录被占用或标识变化，已保留以便复查 %s', run.name)
    except BaseException:
        # Only an initialization failure may leave an empty, unmarked session.
        # Never unlink a lease on a populated or replaced directory here.
        try:
            run.rmdir()
        except OSError:
            pass
        raise


def _inspect(root, clean):
    result = dict(bytes=0, active=0, pending=0, count=0, removed=0)
    root = Path(root)
    try:
        _identity(root)
        folders = list(root.resolve(strict=True).iterdir())
    except (OSError, ValueError):
        return result
    for run in folders:
        if not _NAME.fullmatch(run.name):
            continue
        try:
            _identity(run)
            lease = run / _LEASE
            _identity(lease, file=True)
            with lease.open('r+b', buffering=0) as handle:
                _, present = _owned(run, handle)
                result['count'] += 1
                try:
                    _lock(handle)
                except OSError:
                    result['active'] += 1
                    if not clean and present:
                        result['bytes'] += _size(run / 'files')
                    continue
                size = _size(run / 'files') if present else 0
                if clean and _release(run, handle):
                    result['removed'] += 1
                    result['bytes'] += size
                else:
                    result['pending'] += 1
                    if not clean:
                        result['bytes'] += size
        except (OSError, ValueError, RecursionError):
            # Missing, busy or unrecognized folders are always left alone.
            continue
    return result


def status(root: Path):
    """Logical payload bytes and counts for owned sessions only."""
    return _inspect(root, False)


def reap(root: Path):
    """Remove validated, unlocked sessions. Bytes refer to removed payloads."""
    return _inspect(root, True)


def test_root():
    return Path(tempfile.gettempdir()) / 'yingxu-qa61'


@contextmanager
def qa(purpose: str):
    """Run an isolated test, also reclaiming previously interrupted test runs."""
    root = test_root()
    reap(root)
    with temporary(root, purpose) as folder:
        yield folder
