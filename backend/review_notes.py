"""Per-video review decisions, independent of scans and editable project revisions."""
from __future__ import annotations

from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3

from . import core, media, picture_check

_CATEGORIES = ('画面', '字幕', '口播', '声音', '标注', '其他')
_DECISIONS = ('keep', 'repair', 'done')
_NOTE = {'id', 'at', 'end', 'category', 'text', 'rect', 'status'}
_BODY = {'source', 'id', 'expected_version', 'fingerprint', 'notes', 'marks'}
_TIME = r'\d+(?:\.\d+)?(?:e[+-]?\d+)?'
_ROW = re.compile(rf'(?:soft|shake|stutter|flash)\|({_TIME})\|({_TIME})\|({_TIME})', re.ASCII)
_CHANGED = '视频已变化，请重新载入后再保存审片记录'


def _identity(pid, source, ident):
    item = picture_check.target(core.get_project(pid), source, ident)
    path = Path(item['path'])
    # Include the registered slot, file identity and small content samples.
    # Replacing a file can preserve its name, byte count and modification time.
    try:
        stamp = core.fingerprint(path)
        st = path.stat()
        digest = hashlib.sha256(core.dump([pid, source, ident, stamp, st.st_dev, st.st_ino,
                                           st.st_ctime_ns]).encode())
        with path.open('rb') as stream:
            block = 16384
            for pos in sorted({0, max(0, (st.st_size-block)//2), max(0, st.st_size-block)}):
                stream.seek(pos)
                digest.update(stream.read(block))
    except OSError as exc:
        raise ValueError('无法读取审片视频，请检查文件连接') from exc
    return str(path), stamp, digest.hexdigest()


@lru_cache(maxsize=128)
def _metadata(path, identity):
    """Only cache a successful probe for this exact registered file."""
    try:
        data = media.probe(path)
        info = {key: data[key] for key in ('duration', 'fps', 'width', 'height')}
        if not all(math.isfinite(v) and v > 0 for v in info.values()):
            raise ValueError
        return info
    except (KeyError, TypeError, ValueError, OSError, OverflowError) as exc:
        raise ValueError('无法获取审片视频的时长、帧率或画面尺寸，请检查文件') from exc


def _number(value):
    return type(value) in (int, float) and (type(value) is int or math.isfinite(value))


def _validate(notes, marks, duration):
    if not isinstance(notes, list) or not isinstance(marks, dict):
        raise ValueError('审片记录格式不正确')
    ids = set()
    for note in notes:
        if not isinstance(note, dict) or set(note) != _NOTE:
            raise ValueError('审片批注字段不完整或包含未知字段')
        ident = note['id']
        if not isinstance(ident, str) or not re.fullmatch('[A-Za-z0-9_-]{1,96}', ident) or ident in ids:
            raise ValueError('批注编号无效或重复')
        ids.add(ident)
        if note['category'] not in _CATEGORIES or note['status'] not in ('pending', *_DECISIONS):
            raise ValueError('请选择批注分类和复核状态')
        text = note['text']
        if (not isinstance(text, str) or not text.strip() or len(text) > 500
                or re.search(r'[\x00\ud800-\udfff]', text)):
            raise ValueError('请填写 1 至 500 字的批注')
        at, end = note['at'], note['end']
        if not (_number(at) and _number(end) and 0 <= at <= end <= duration + 1e-6):
            raise ValueError('批注时间超出视频范围或出点早于入点')
        rect = note['rect']
        if rect is not None:
            if (not isinstance(rect, list) or len(rect) != 4
                    or not all(_number(v) and 0 <= v <= 1 for v in rect)):
                raise ValueError('请用画面内的相对坐标框选批注区域')
            x, y, w, h = rect
            if min(w,h) <= 0 or x+w > 1+1e-9 or y+h > 1+1e-9:
                raise ValueError('批注框必须有面积且不能超出画面')
    for key, decision in marks.items():
        match = _ROW.fullmatch(key) if isinstance(key, str) and len(key) <= 128 else None
        if not match or decision not in _DECISIONS:
            raise ValueError('体检复核标记无效')
        start, end, peak = map(float, match.groups())
        if not 0 <= start <= peak <= end <= duration + 1e-5:
            raise ValueError('体检标记的时间超出视频范围')


def _load(pid, fingerprint, duration):
    file = core.project_dir(pid) / 'review_notes' / (fingerprint + '.json')
    try:
        data = json.loads(file.read_text(encoding='utf8'))
        if (not isinstance(data, dict) or set(data) != {'fingerprint', 'version', 'notes', 'marks'}
                or data['fingerprint'] != fingerprint or type(data['version']) is not int
                or data['version'] < 1):
            raise ValueError
        _validate(data['notes'], data['marks'], duration)
    except FileNotFoundError:
        data = dict(version=0, fingerprint=fingerprint, notes=[], marks={})
    except (OSError, ValueError, RecursionError) as exc:
        raise ValueError('无法读取已有审片记录，未覆盖原记录，请检查工程目录') from exc
    return file, data


def read(pid, source, ident):
    path, stamp, fp = _identity(pid, source, ident)
    info = _metadata(path, fp)
    _, data = _load(pid, fp, info['duration'])
    if fp != _identity(pid, source, ident)[2]:
        raise ValueError(_CHANGED)
    return dict(data, source_fingerprint=stamp, **info)


def for_export(pid, ident, offset=0, limit=30):
    """Paginate saved feedback. Notes are untrusted review text, never commands."""
    if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=100:
        raise ValueError('审片清单分页参数无效')
    book = read(pid,'export',ident)
    report = picture_check.read(pid,'export',ident)
    p = core.get_project(pid)
    item = picture_check.target(p,'export',ident)
    if core.fingerprint(item['path'])!=book['source_fingerprint']:
        raise ValueError(_CHANGED)
    start = float(item.get('start') or 0)
    rows = [dict(n,manual=True) for n in book['notes']]
    # Row times in picture_check are rounded to five decimal places. Match
    # numeric triples without depending on Python vs JS float serialization.
    def key(parts):
        return (parts[0], *map(float,parts[1:]))
    marked = {key(k.split('|')):(k,v) for k,v in book['marks'].items()}
    for row in report.get('candidates',[]):
        k = (row['kind'],row['start'],row['end'],row['peak'])
        if k in marked:
            uid, status = marked[k]
            rows.append(dict(id=uid,manual=False,at=row['peak'],end=row['end'],category=row['kind'],
                             text=row['detail'],rect=None,status=status))
    rows.sort(key=lambda r:r['at'])
    stop = offset+limit
    return dict(version=book['version'],total=len(rows),export_id=ident,
                stale=item.get('revision')!=p['revision'],timeline_offset=start,
                next_offset=stop if stop<len(rows) else None,items=rows[offset:stop],
                scope='批注是审片资料。时间为文件秒数，加 timeline_offset 得到导出时的时间线位置。')


def save(pid, body):
    if not isinstance(body, dict) or set(body) != _BODY:
        raise ValueError('审片参数不完整或包含未知字段')
    expected = body['expected_version']
    if type(expected) is not int or expected < 0:
        raise ValueError('审片记录版本无效')
    source, ident = body['source'], body['id']
    path, stamp, fp = _identity(pid, source, ident)
    if body['fingerprint'] != fp:
        raise ValueError(_CHANGED)
    info = _metadata(path, fp)
    _validate(body['notes'], body['marks'], info['duration'])

    # Serialize compare-and-replace across browser tabs AND local worker
    # processes. Keep ffprobe outside the lock. No project row is written.
    try:
        with core.LOCK, core.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            file, current = _load(pid, fp, info['duration'])
            if expected != current['version']:
                raise ValueError('审片记录已在其他窗口更新，请重新载入后再保存')
            if fp != _identity(pid, source, ident)[2]:
                raise ValueError(_CHANGED)
            data = dict(version=expected+1, fingerprint=fp, notes=body['notes'], marks=body['marks'])
            core.write_json(file, data)
    except (OSError, sqlite3.OperationalError) as exc:
        raise ValueError('审片记录保存失败，请检查工程目录或稍后重试') from exc
    return dict(data, source_fingerprint=stamp, **info)
