"""Project-only snapshots. Never include provider settings, scratch, or unrelated media."""
from __future__ import annotations

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import stat
from . import core, layer_store, layer_rebuild, layer_native, project_transfer


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_id(pid):
    require(isinstance(pid, str) and re.fullmatch('[a-zA-Z0-9_-]{1,64}', pid), '工程编号无效')
    return pid


def child(root, name):
    require(isinstance(name, str) and 0 < len(name) < 4096 and not PureWindowsPath(name).drive
            and all(x not in ('', '.', '..') and not x.endswith((' ', '.')) and not re.search(r'[:\\\x00-\x1f]', x)
                    for x in name.split('/')), '备份含无效路径')
    dest = root / PurePosixPath(name)
    require(dest.resolve().is_relative_to(root.resolve()), '备份路径越界')
    return dest


def plain(path):
    st = path.lstat()
    require(not getattr(st, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)), '不处理重定向文件或目录')
    return st


def walk(root):
    if root.exists():
        plain(root)
        for item in root.iterdir():
            st = plain(item)
            if stat.S_ISDIR(st.st_mode):
                yield from walk(item)
            else:
                yield item, st


def state(pid):
    check_id(pid)
    with closing(core.connect()) as db:
        db.execute('begin')
        p = db.execute('select data from projects where id=?', (pid,)).fetchone()
        require(p, '找不到工程')
        return json.loads(p[0]), layer_store._read(db, pid)


def active_check(p, row):
    """Fail before rotating on broken original, alternate, grade, or source references."""
    if not row:
        return
    pid = p['id']
    require(set(row['doc']['media']) == set(row['files']), '分层引用不完整')
    for k, f in row['files'].items():
        layer_store._file(pid, row, k)
        if isinstance(f, dict):
            for field in ('proxy', 'ten', 'seek'):
                if f.get(field):
                    layer_store._file(pid, dict(directory=row['directory'], files={k:f[field]}), k)
    issues = layer_rebuild.audit(pid, row, layer_store._file)['issues']
    require(not issues, '分层原片或蒙版缺失，请先修复再备份')


_FILE_KEYS = {'path','original','narration','music','mix_path','source','lut','audio','script_path',
              'thumbnail','frames','reference','audio_source','source_path','video_path','file','image_path'}


def strings(value, field=''):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from strings(v, k)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item, field)
    elif isinstance(value, str) and field in _FILE_KEYS and len(value)<4096 and '\n' not in value:
        if Path(value).is_absolute() and not value.startswith('/api/'):
            yield field, value


def dependencies(p, row, *, strict):
    files = {}
    if strict:
        active_check(p, row)
    for field, raw in strings([p, row]):
        path = Path(raw)
        if path.is_file():
            files[raw] = path
        elif strict and field in ('path','original','narration','music','mix_path','lut','reference','audio_source'):
            raise ValueError('工程依赖缺失，请重新连接 ' + path.name)
    if strict:
        from .graphic_templates import dependencies as embedded
        for a in p.get('assets', []):
            if a.get('kind') == 'graphic':
                for path in embedded(a.get('graphic_spec', {})):
                    files[str(path)] = Path(path)
            if a.get('path'):
                require(Path(a['path']).is_file(), '素材离线，未创建备份')
    return files


def snapshot(pid):
    p, row = state(pid)
    # The local vault stores only an editable project and its assets. Exports,
    # chat and standalone handoff packages are not part of the rollback policy.
    p.update(exports=[], versions=[], chat=[], roots=[], lut_folder='')
    if row:
        row['renders'] = []
    return p, row


def inventory(pid, p, row):
    root = core.DATA/'projects'/pid
    local, aliases, fingerprints = {}, {}, {}
    if row:
        directory = root/'layers'
        for group in (row['directory'], 'color55'):
            for path, st in walk(child(directory, group)):
                rel = path.relative_to(root).as_posix()
                if not any(part.startswith(('.', 'pending-')) for part in path.relative_to(directory / group).parts):
                    local[rel] = path
    refs = {}
    for raw, path in dependencies(p, row, strict=True).items():
        key = path.resolve(strict=True)
        if key not in refs:
            if key.is_relative_to(root.resolve()):
                relative = key.relative_to(root.resolve()).as_posix()
            else:
                relative = 'originals/' + hashlib.sha256(str(key).encode()).hexdigest()[:16] + '/' + key.name
            child(root, relative)
            refs[key] = relative
            local[relative] = path
        aliases[raw] = refs[key]
        fingerprints[raw] = core.fingerprint(path)
    return local, aliases, fingerprints


def remap(value, replacements, old, new):
    if isinstance(value, dict):
        return {k:remap(v,replacements,old,new) for k,v in value.items()}
    if isinstance(value, list):
        return [remap(v,replacements,old,new) for v in value]
    if isinstance(value, str):
        if value.startswith('/api/projects/' + old + '/'):
            return '/api/projects/' + new + '/' + value.split('/',4)[4]
        return replacements.get(value,value)
    return value


def rebind(m, dest, new):
    old = m['project']['id']
    mapping = {src: str(child(dest, rel)) for src, rel in m['aliases'].items()}
    p = m['project']
    if m.get('fingerprints'):
        data = dict(project=p, files=[dict(source=k, fingerprint=v) for k,v in m['fingerprints'].items()])
        p = project_transfer.rebound(data, mapping)
    p, row = remap([p, m['layers']], mapping, old, new)
    p.update(id=new, name=p['name']+' · 恢复', created=core.now(), updated=core.now())
    if any(a.get('kind')=='graphic' for a in p.get('assets', [])):
        p=project_transfer.materialize_graphics(p)
    if row:
        # Subject bindings contain project-scoped URLs both in the timeline and
        # the sidecar. These must change together, without editing the backup.
        for f in (dest/'layers'/'color55').glob('*.json'):
            data = json.loads(f.read_text('utf8'))
            core.write_json(f, remap(data, mapping, old, new))
        def refreshed(x):
            if isinstance(x, dict):
                if {'original','bytes','modified'} <= x.keys():
                    require(x['original'] in mapping.values(), '原片未打包')
                    x.update(layer_native.reference(x['original']))
                for v in x.values():
                    refreshed(v)
            elif isinstance(x, list):
                for v in x:
                    refreshed(v)
        refreshed(row)
    return p, row
