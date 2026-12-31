"""A local two-generation, content-addressed project vault.

A generation is a complete manifest, never a delta chain. An optional read-only
ZIP base can be adopted once from an older edition. Blobs are never hardlinked
to live footage. The only commit point is atomic replacement of catalog.json.
"""
from __future__ import annotations
from contextlib import contextmanager, closing, nullcontext
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import sqlite3
import time
import zipfile
from . import core, runtime, scratch61, media_reuse61 as reuse
from .snapshot61 import (require, check_id, child, plain, snapshot, inventory,
                         rebind, active_check, layer_store)

BLOCK = 4*1024**2
FORMAT = 'yingxu-vault-61'
RESERVE = 64*1024**2


def signature(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',',':'), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def root(pid):
    base = core.DATA / 'backups61'
    path = base / check_id(pid)
    for d in (base,path):
        if os.path.lexists(d):
            plain(d)
    return path


def safe(root_dir, name):
    require(re.fullmatch(r'[a-f0-9]{64}\.blob|base\.zip|catalog\.json|pending\.json|writer\.lock', name),
            '备份对象名称无效')
    f = root_dir/name
    if os.path.lexists(f):
        plain(f)
    return f


@contextmanager
def exclusive(v):
    v.mkdir(parents=True, exist_ok=True)
    plain(v)
    with safe(v,'writer.lock').open('a+b') as lock:
        try:
            scratch61._lock(lock)
        except OSError as e:
            raise ValueError('已有备份或恢复任务正在执行') from e
        yield


def read_catalog(v):
    path = safe(v,'catalog.json')
    if not path.exists():
        return []
    data = json.loads(path.read_text('utf8'))
    require(data.get('format')==FORMAT and data.get('project')==v.name and
            isinstance(data.get('entries'),list) and 0<len(data['entries'])<=2, '备份目录索引异常，未更改历史备份')
    return data['entries']


def valid(entry):
    return entry.get('checksum')==signature(entry['manifest'])


def files(m):
    for f in m['files']:
        require(re.fullmatch('[0-9a-f]{64}',f['sha']) and type(f['bytes']) is int and f['bytes']>=0, '备份文件记录损坏')
        yield f


def blobs(entries):
    return {f['sha'] for e in entries for f in files(e['manifest']) if not f.get('member')}


def check_space(dest, amount):
    require(shutil.disk_usage(dest).free >= amount+RESERVE,
            f'可用空间不足，需要约 {(amount+RESERVE)/1024**3:.2f} GiB，已保留原工程和两代备份')


def publish(v, entries):
    require(1<=len(entries)<=2 and all(valid(e) for e in entries),'备份清单损坏')
    payload = dict(format=FORMAT,project=v.name,entries=entries)
    dst = safe(v,'catalog.json')
    with scratch61.temporary(v/'scratch','提交备份索引') as tmp:
        candidate = tmp/'catalog.json'
        with candidate.open('x',encoding='utf8') as out:
            json.dump(payload,out,ensure_ascii=False,allow_nan=False,separators=(',',':'))
            out.flush()
            os.fsync(out.fileno())
        require(json.loads(candidate.read_text('utf8'))==payload,'备份写入校验未通过')
        os.replace(candidate,dst)


def entry(m):
    return dict(checksum=signature(m),manifest=m)


def read_member(z, name):
    with z.open(name) as f:
        h = hashlib.sha256()
        while chunk := f.read(BLOCK):
            h.update(chunk)
        return h.hexdigest()


def _source_file(v, f):
    return safe(v,f['sha']+'.blob')


def verify_content(v, entries, progress=lambda *a:None):
    """Validate every required object, including the archived base. Read shared objects once."""
    unique = {}
    for e in entries:
        m = e['manifest']
        require(valid(e) and m['project']['id']==v.name, '备份清单校验失败')
        names=set()
        for f in files(m):
            child(v,f['rel'])
            require(f['rel'].casefold() not in names, '备份文件名冲突')
            names.add(f['rel'].casefold())
            unique[(f.get('member'),f['sha'],f['bytes'])]=f
        require(all(n.casefold() in names for n in m['aliases'].values()), '工程依赖未完整收集')
    total = sum(f['bytes'] for f in unique.values())
    done = 0
    packed = any(f.get('member') for f in unique.values())
    with zipfile.ZipFile(safe(v,'base.zip')) if packed else nullcontext() as z:
        for f in unique.values():
            progress(done/max(total,1),'正在回读校验备份媒体')
            if f.get('member'):
                require(z.getinfo(f['member']).file_size==f['bytes'],'备份包内文件大小不符')
                digest = read_member(z, f['member'])
            else:
                path = _source_file(v,f)
                require(path.is_file() and path.stat().st_size==f['bytes'],'备份对象缺失或大小不符')
                digest = reuse.digest(path)
            require(digest==f['sha'],'备份素材内容校验失败')
            done+=f['bytes']
    return total


def selected(v, uid):
    for e in read_catalog(v):
        if e['manifest']['id']==uid:
            return e
    raise ValueError('备份版本已改变，请刷新磁盘管理')


def _finalize(v):
    """Replay only our signed publish journal. Never sweep user folders."""
    journal = safe(v,'pending.json')
    if not journal.exists():
        return
    record=json.loads(journal.read_text('utf8'))
    entries=read_catalog(v)
    require(all(valid(e) for e in entries) and record['checksum']==signature(record['plan'])
            and record['plan']['project']==v.name, '备份日志异常，已停止整理')
    keep=blobs(entries)
    for h in set(record['plan']['objects'])-keep:
        path=safe(v,h+'.blob')
        if path.exists():
            require(reuse.digest(path)==h,'待回收对象内容已变化，已保留供检查')
            path.unlink()
    journal.unlink()


def _stamp(path):
    s=path.stat()
    return (s.st_size,s.st_mtime_ns,s.st_dev,s.st_ino)


def _idle(pid):
    core.ensure_idle(pid)
    with layer_store._guard:
        require(layer_store._jobs.get(pid,{}).get('state')!='running','请等待多轨任务结束再备份')


def _identity(m):
    state={k:m[k] for k in ('project','layers','aliases','files','fingerprints')}
    state['project']={k:v for k,v in m['project'].items() if k!='updated'}
    return signature(state)


def backup(pid, tick=lambda *a:None):
    v=root(pid)
    with exclusive(v):
        scratch61.reap(v/'scratch')
        _finalize(v)
        previous=read_catalog(v)
        _idle(pid)
        p,row=snapshot(pid)
        local,aliases,fingerprints=inventory(pid,p,row)
        before={name:_stamp(path) for name,path in local.items()}
        total=sum(x[0] for x in before.values())
        done=0
        known={}
        for e in previous:
            require(valid(e),'旧备份清单异常，未轮换')
            for f in files(e['manifest']):
                known[f['sha']]=f
        index=[]
        new={}
        for name,path in sorted(local.items()):
            tick(int(39*done/max(total,1)), '正在核对工程和原片')
            h=reuse.digest(path)
            size=before[name][0]
            f=dict(rel=name,sha=h,bytes=size)
            if h in known and known[h].get('member'):
                f['member']=known[h]['member']
            elif h not in known:
                new.setdefault(h,path)
            index.append(f)
            done+=size
        content=dict(project=p,layers=row,aliases=aliases,fingerprints=fingerprints,files=index)
        # Timestamp-only saves should not consume the rollback slot.
        key=_identity(content)
        prior=previous[0]['manifest'] if previous else {}
        duplicate='fingerprints' in prior and _identity(prior)==key
        if duplicate:
            # A recheck also works when the drive is almost full. Do not stage
            # another index, touch the rollback slot, or create a journal.
            verify_content(v,previous,lambda x,s:tick(40+int(59*x),s))
            require(snapshot(pid)==(p,row) and all(_stamp(local[k])==st for k,st in before.items()),
                    '校验期间工程或素材发生变化，请重试')
            return dict(id=prior['id'],reused=True,written=0,files=len(index))
        m=dict(content,id=core.uid(),key=key,version=runtime.VERSION,created=core.now())
        result=[entry(m),*previous[:1]]
        needed=sum(f.stat().st_size for f in new.values())
        check_space(v,needed)
        with scratch61.temporary(v/'scratch','写入新增媒体') as tmp:
            for i,(sha,source) in enumerate(new.items()):
                tick(40+int(9*i/max(len(new),1)), '仅写入新增素材')
                target=safe(v,sha+'.blob')
                require(not target.exists(),'存在未登记的备份对象，已保留供检查')
                with source.open('rb') as src,(tmp/sha).open('xb') as out:
                    shutil.copyfileobj(src,out,BLOCK)
                    out.flush()
                    os.fsync(out.fileno())
                require(reuse.digest(tmp/sha)==sha,'复制期间素材发生变化，请重试')
            plan=dict(project=pid,objects=sorted(set(new)|(blobs(previous)-blobs(result))))
            core.write_json(safe(v,'pending.json'),dict(plan=plan,checksum=signature(plan)))
            try:
                for sha in new:
                    (tmp/sha).rename(safe(v,sha+'.blob'))
                verify_content(v,result+previous[1:],lambda x,s:tick(50+int(49*x),s))
                _idle(pid)
                require(snapshot(pid)==(p,row) and all(_stamp(local[k])==st for k,st in before.items()),
                        '备份期间工程或素材发生变化，未轮换，请重试')
                # Re-read both documents under a short SQLite write lock. No
                # editor can slip a commit between this check and publication.
                with closing(core.connect()) as db:
                    db.execute('BEGIN IMMEDIATE')
                    require(snapshot(pid)==(p,row),'工程刚被保存，请重新备份')
                    publish(v,result)
            finally:
                _finalize(v)
        return dict(id=m['id'],reused=False,written=needed,files=len(index))


def verify(pid,uid,tick=lambda *a:None):
    v=root(pid)
    with exclusive(v):
        return verify_content(v,[selected(v,uid)],lambda n,s:tick(int(n*99),s))


def _extract(v,m,folder,tick):
    count=sum(f['bytes'] for f in m['files'])
    check_space(folder,count)
    done=0
    packed=any(f.get('member') for f in files(m))
    with zipfile.ZipFile(safe(v,'base.zip')) if packed else nullcontext() as z:
        for f in files(m):
            tick(int(95*done/max(1,count)),'正在恢复到独立工程并校验')
            dst=child(folder,f['rel'])
            dst.parent.mkdir(parents=True,exist_ok=True)
            src=z.open(f['member']) if f.get('member') else _source_file(v,f).open('rb')
            with src,dst.open('xb') as out:
                shutil.copyfileobj(src,out,BLOCK)
            require(dst.stat().st_size==f['bytes'] and reuse.digest(dst)==f['sha'],'恢复数据不匹配')
            done+=f['bytes']


def restore(pid,uid,tick=lambda *a:None):
    """Restore into a fresh project. No saved asset, edit, or original is overwritten."""
    v=root(pid)
    with exclusive(v):
        e=selected(v,uid)
        m=e['manifest']
        require(valid(e) and m['project']['id']==pid, '备份索引损坏，停止恢复')
        new=core.uid()
        projects=core.DATA/'projects'
        projects.mkdir(exist_ok=True)
        plain(projects)
        dest=projects/new
        require(not os.path.lexists(dest),'恢复目标已存在')
        with scratch61.temporary(core.DATA/'scratch61','恢复校验') as tmp:
            stage=tmp/'project'
            stage.mkdir()
            _extract(v,m,stage,tick)
            require(not os.path.lexists(dest),'恢复目标已存在')
            stage.rename(dest)
            try:
                p,row=rebind(m,dest,new)
                active_check(p,row)
                require(all(Path(a['path']).is_file() for a in p.get('assets',[]) if a.get('path')), '恢复素材不完整')
                with closing(core.connect()) as db,db:
                    db.execute('BEGIN IMMEDIATE')
                    db.execute('insert into projects values(?,?,?,?)',(new,p['name'],p['updated'],core.dump(p)))
                    if row:
                        require(not layer_store._read(db,new),'恢复目标已存在')
                        layer_store._write(db,new,row)
            except BaseException:
                # Only the freshly created directory may return to its own scratch session.
                plain(dest)
                dest.rename(stage)
                raise
        return new


def adopt_legacy(pid, source, version):
    """Local upgrade helper, deliberately not an HTTP import. Validate in place,
    then pin this immutable archive on the same volume. No expanded media tree."""
    v=root(pid)
    with exclusive(v):
        require(not read_catalog(v),'仅能在空备份库中接入旧版')
        base=safe(v,'base.zip')
        require(not base.exists() or base.samefile(source),'备份底包已存在')
        before=_stamp(source)
        with scratch61.temporary(v/'scratch','检查旧版工程') as tmp,zipfile.ZipFile(source) as z:
            dbfile=tmp/'workbench.db'
            dbfile.write_bytes(z.read('data/workbench.db'))
            with closing(sqlite3.connect(dbfile)) as db:
                require(db.execute('pragma quick_check').fetchone()[0]=='ok','旧版数据库损坏')
                p=json.loads(db.execute('select data from projects where id=?',(pid,)).fetchone()[0])
                row=layer_store._read(db,pid)
            require(row and row['doc']['items']==snapshot(pid)[1]['doc']['items'],'旧版剪辑与当前时间线不匹配')
            prefix='data/projects/'+pid+'/'
            index=[]
            for info in z.infolist():
                if info.filename.startswith(prefix) and not info.is_dir():
                    rel=info.filename[len(prefix):]
                    child(v,rel)
                    index.append(dict(sha=read_member(z,info.filename),member=info.filename,rel=rel,bytes=info.file_size))
            aliases={a['path']:a['path'].removeprefix('projects/'+pid+'/') for a in p['assets']}
            names={x['rel'] for x in index}
            require(set(aliases.values())<=names and len(names)==len(index),'归档依赖缺失')
            require(before==_stamp(source),'导入时归档已变化')
            m=dict(id=core.uid(),project=p,layers=row,files=index,aliases=aliases,version=version,
                   created=time.strftime('%Y-%m-%d %H:%M:%S',time.localtime(source.stat().st_mtime)))
            m['key']=signature(m)
            if not base.exists():
                os.link(source,base)
            publish(v,[entry(m)])
            return m['id']
