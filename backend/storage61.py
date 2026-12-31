"""Disk accounting and serialized background operations for the local workbench."""
from __future__ import annotations
import re
import shutil
import threading
from . import core, vault61 as vault, scratch61, snapshot61

_lock=threading.RLock()
_tasks={}
_failed=set()


def _scratch(clean=False):
    totals=dict(bytes=0,pending=0,active=0,count=0,removed=0)
    locations=[core.DATA/'scratch61',scratch61.test_root()]
    base=core.DATA/'backups61'
    if base.is_dir():
        snapshot61.plain(base)
        for folder in base.iterdir():
            if folder.is_dir() and re.fullmatch('[a-zA-Z0-9_-]{1,64}',folder.name):
                locations.append(vault.root(folder.name)/'scratch')
    for directory in locations:
        data=(scratch61.reap if clean else scratch61.status)(directory)
        for k in totals:
            totals[k]+=data[k]
    return totals


def startup():
    try:
        _scratch(True)
    except (ValueError,OSError):
        # An offline vault should not prevent editing.
        pass


def _vault_usage(v):
    total=logical=0
    rows=[]
    catalog=vault.read_catalog(v)
    if catalog:
        for f in v.iterdir():
            if f.name in ('catalog.json','base.zip') or re.fullmatch('[a-f0-9]{64}[.]blob',f.name):
                total+=snapshot61.plain(f).st_size
    for slot,entry in zip(('latest','rollback'),catalog):
        m=entry['manifest']
        size=sum(f['bytes'] for f in m['files'])
        logical+=size
        ok=vault.valid(entry) and m['id'] not in _failed
        if ok:
            for f in vault.files(m):
                obj=vault.safe(v,'base.zip') if f.get('member') else vault._source_file(v,f)
                if not obj.exists() or (not f.get('member') and obj.stat().st_size!=f['bytes']):
                    ok=False
                    break
        rows.append(dict(id=m['id'],slot=slot,name=m['project']['name'],version=m['version'],
                         created=m['created'],bytes=size,files=len(m['files']),verified=ok))
    return dict(path=str(v),entries=rows,bytes=total,saved_bytes=max(0,logical-total))


def status(pid):
    p,row=snapshot61.snapshot(pid)
    v=vault.root(pid)
    directory=core.DATA/'projects'/pid
    n=size=shared=0
    for path,st in snapshot61.walk(directory):
        n+=1
        size+=st.st_size
        if st.st_nlink>1:
            shared+=st.st_size
    originals={path.resolve() for path in snapshot61.dependencies(p,row,strict=False).values()
               if not path.resolve().is_relative_to(directory)}
    project=dict(files=n,bytes=size,shared_bytes=shared,referenced_files=len(originals),
                 referenced_bytes=sum(path.stat().st_size for path in originals))
    usage=shutil.disk_usage(core.DATA)
    with _lock:
        task=dict(_tasks.get((core.DATA,pid),dict(state='idle')))
    return dict(disk=dict(free=usage.free,total=usage.total),project=project,
                scratch=_scratch(),backup=_vault_usage(v),task=task)


def start(pid,body):
    snapshot61.check_id(pid)
    core.get_project(pid)
    if not isinstance(body,dict) or set(body)-{'action','id'}:
        raise ValueError('磁盘任务参数无效')
    action=body.get('action')
    uid=body.get('id')
    if action not in ('backup','verify','restore','cleanup'):
        raise ValueError('未知磁盘任务')
    if action in ('verify','restore'):
        if not isinstance(uid,str) or not re.fullmatch('[0-9a-f]{16}',uid):
            raise ValueError('请选择已有备份')
        vault.selected(vault.root(pid),uid)
    elif uid is not None:
        raise ValueError('此操作无需指定版本')
    if action=='backup':
        core.ensure_idle(pid)
    key=(core.DATA,pid)
    def tick(progress,message,**extra):
        with _lock:
            _tasks[key].update(progress=progress,message=message,**extra)
    def work():
        try:
            result={}
            if action=='backup':
                b=vault.backup(pid,tick)
                result['written']=b['written']
                msg='工程未变，已复核原备份并保留回退记录。' if b['reused'] else '完整备份已写入并校验。'
                for e in vault.read_catalog(vault.root(pid)):
                    _failed.discard(e['manifest']['id'])
            elif action=='verify':
                vault.verify(pid,uid,tick)
                _failed.discard(uid)
                msg='清单和所有媒体文件已通过内容校验。'
            elif action=='restore':
                result['project_id']=vault.restore(pid,uid,tick)
                msg='已恢复到新工程，原工程保持不变。'
            else:
                s=_scratch(True)
                msg=f"已清理 {s['removed']} 个闲置目录，释放 {s['bytes']/1024**2:.1f} MiB。"
                if s['pending']:
                    msg+='仍有占用中的文件，稍后可重试。'
            tick(100,msg,state='done',**result)
        except Exception as exc:
            if action=='verify':
                _failed.add(uid)
            tick(0,'任务未完成。'+str(exc)[:260],state='error')
    with _lock:
        if _tasks.get(key,{}).get('state')=='running':
            raise ValueError('正在处理当前工程，请稍候')
        _tasks[key]=dict(state='running',action=action,progress=0,message='正在检查工程和磁盘空间…')
        threading.Thread(target=work,name='storage61-'+pid,daemon=False).start()
        return dict(_tasks[key])
