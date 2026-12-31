"""Manual, preview-first reclamation. Network requests never supply paths.

The current project contributes only rebuildable engine products. A local
upgrade can enroll specifically identified QA files by fingerprint. Nothing
is inferred from the age or size of an arbitrary directory.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import threading
import time

from . import core, layer_store, snapshot61, storage61, vault61
from .media_reuse61 import digest
from .snapshot61 import require

_TTL = 600
_gate = threading.RLock()
_plans = {}
_labels = {
    'render': ('镜头渲染缓存', '下次用到时重新渲染。已交接到 Concat 的镜头会保留。'),
    'finish': ('合成与精修缓存', '清除中间画面与校验记录，下一次合成会花更长时间。'),
    'masks': ('标题自动遮罩', '可重新计算的标题遮罩。保留精修时间线和手动主体蒙版。'),
    'logs': ('处理日志', '运动分析、参考片及导出检查的诊断日志。'),
    'proof': ('历史画质检查', '旧版低分辨率抽帧，仅用于复核画面。再跑旧版检查前需要重新抽帧。'),
    'experiment': ('历史实验缓存', '原片定位与分割测试数据。成对生成的样本会一起选中，再测时需要重新生成。'),
    'review': ('重复审片视频', '仅列出已核对的工作副本。删除前会再次比对完整文件，保留交付目录中的视频。'),
}
_rules = {
    'cache': ('render', r'[0-9a-f]{24}/(?:(?:clip|typed|pending)\.mp4|grade\.cube|(?:motion|decode|stabilize|render)\.log)'),
    'production_cache': ('finish',r'[0-9a-f]{64}/(?:base\.mp4|verified\.json|grading\.mp4|base\.pending\.(?:mp4|log)|still\.png|motion\.trf)'),
    'composition_cache': ('finish',r'[0-9a-f]{64}/(?:clip\.mp4|clip\.pending\.(?:mp4|log)|verified\.json)'),
    'subject_masks': ('masks',r'[0-9a-f]{16}\.png'),
    'export_scans': ('logs',r'[0-9a-f]{16}\.log'),
    'reference': ('logs',r'[0-9a-f]{20}_ffmpeg\.log'),
    'motion': ('logs',r'[0-9a-f]{20}_ffmpeg\.log'),
}
# A registration is an offline reconciliation performed by the local upgrade.
# Even a modified registration cannot point to raw media or backup/exports.
_qa_patterns = {
    'proof': r'r(?:82/all\.bgr|82screen/fr\.npy|8[23]/proof(?:1080p|4K)\.nv12)',
    'experiment': (r'edition(?:52/origin/sample/v[0-9]{5}(?:_target)?\.npy|52/hardware/(?:raw|base|old|goal)[0-9]+\.npy'
                   r'|53/mask/target[0-9]{3}\.npy|55/seg/e[0-9]+-[0-9]+\.npz)'),
    'review': r'r[0-9]+review[0-9]+/[^/\\:]+_(?:1080p预览|4K横屏)\.mp4',
}


@dataclass(frozen=True)
class Candidate:
    kind: str
    path: Path
    label: str
    stamp: tuple
    sha: str = ''
    twin: Path | None = None
    twin_stamp: tuple = ()
    pair: str = ''


def _stamp(path):
    """Reject every redirect below the data/work roots, not only the leaf."""
    base=core.DATA
    if not path.is_relative_to(base):
        base=core.DATA.parents[2]
    require(path.is_relative_to(base) and path!=base,'目录超出清理范围')
    parent=path.parent
    while True:
        snapshot61.plain(parent)
        if parent==base:
            break
        parent=parent.parent
    st=snapshot61.plain(path)
    require(stat.S_ISREG(st.st_mode) and st.st_ino and st.st_size>0,'文件不可清理')
    require(st.st_nlink==1,'保留共享文件')
    return (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns)


def _ref(value):
    return str(value).replace('\\','/').casefold()


def _references(db):
    """Include other projects, undo data and old project snapshots."""
    protected=set()
    def collect(obj):
        if isinstance(obj,dict):
            for item in obj.values():
                collect(item)
        elif isinstance(obj,list):
            for item in obj:
                collect(item)
        elif isinstance(obj,str) and 0<len(obj)<4096 and ('/' in obj or '\\' in obj):
            protected.add(_ref(obj))
            if os.path.isabs(obj) and '\x00' not in obj:
                protected.add(_ref(os.path.normpath(obj)))
    for row in db.execute('select data from projects union all select data from layer_edits'):
        collect(json.loads(row[0]))
    projects=core.DATA/'projects'
    if projects.is_dir():
        snapshot61.plain(projects)
        for folder in projects.iterdir():
            if not folder.is_dir():
                continue
            snapshot61.plain(folder)
            versions=folder/'versions'
            if not versions.is_dir():
                continue
            snapshot61.plain(versions)
            for file in versions.glob('*.json'):
                snapshot61.plain(file)
                collect(json.loads(file.read_text('utf-8-sig')))
    return protected


def _registered(pid,notes):
    registry=core.DATA/'cleanup61'/(pid+'.json')
    if not registry.is_file():
        return
    _stamp(registry)
    data=json.loads(registry.read_text('utf8'))
    workspace=core.DATA.parents[2]
    work=workspace/'work'
    if (data.get('version')!=1 or data.get('project')!=pid or data.get('work')!=str(work)
            or core.DATA.parents[1].name!='outputs' or core.DATA.name!='data'):
        notes.append('旧测试登记与当前目录不匹配，已跳过。')
        return
    for record in data['files']:
        relative=record['path']
        kind=record['kind']
        if kind not in _qa_patterns or not re.fullmatch(_qa_patterns[kind],relative):
            continue
        if not re.fullmatch(r'[0-9a-f]{64}',record['sha']):
            continue
        path=work/relative
        try:
            identity=_stamp(path)
            if identity!=tuple(record['stamp']):
                continue
            twin=None
            pair=''
            keep=()
            if kind=='review':
                if not re.fullmatch(r'R[0-9.]+_横屏精修/'+re.escape(path.name),record.get('keep','')):
                    continue
                twin=workspace/'outputs'/record['keep']
                keep=_stamp(twin)
                if keep!=tuple(record['keep_stamp']) or keep[2]!=identity[2] or twin.samefile(path):
                    continue
            if relative.startswith('edition52/origin/sample/'):
                pair=path.stem.split('_')[0]
            yield Candidate(kind,path,'work/'+relative,identity,record['sha'],twin,keep,pair)
        except (OSError,ValueError):
            continue


def _gather(pid,db):
    project=core.DATA/'projects'/pid
    notes=[]
    refs=_references(db)
    rows={}
    def consider(c):
        if any(_ref(x) in refs for x in (c.path,c.label,c.path.relative_to(project) if c.path.is_relative_to(project) else c.label[5:])):
            return
        rows[c.path]=c
    if project.is_dir():
        snapshot61.plain(project)
        for folder,(kind,pattern) in _rules.items():
            root=project/folder
            if folder=='cache' and os.path.lexists(project/'concat'):
                continue
            if not root.is_dir():
                continue
            try:
                snapshot61.plain(root)
                for item in root.iterdir():
                    paths=[item]
                    if '/' in pattern:
                        if not re.fullmatch(pattern.split('/')[0],item.name) or not item.is_dir():
                            continue
                        snapshot61.plain(item)
                        paths=item.iterdir()
                    for path in paths:
                        if not re.fullmatch(pattern,path.relative_to(root).as_posix()):
                            continue
                        try:
                            consider(Candidate(kind,path,path.relative_to(project).as_posix(),_stamp(path)))
                        except (OSError,ValueError):
                            continue
            except (ValueError,OSError):
                notes.append('已跳过无法访问或重定向的缓存目录。')
    for candidate in _registered(pid,notes):
        consider(candidate)
    pairs=Counter(c.pair for c in rows.values() if c.pair)
    return {p:c for p,c in rows.items() if not c.pair or pairs[c.pair]==2},list(dict.fromkeys(notes))


def _idle(pid):
    with storage61._lock:
        require(storage61._tasks.get((core.DATA,pid),{}).get('state')!='running','请等备份、还原或校验完成')
    require(not core.PROJECT_TASKS and not core.AGENT_PROJECTS,'有工程任务正在运行，请稍后清理')
    require(not any(j.get('state')=='running' for j in layer_store._jobs.values()),'有多轨任务正在运行，请稍后清理')


def scan(pid):
    snapshot61.check_id(pid)
    p,row=snapshot61.snapshot(pid)
    root=core.DATA/'projects'/pid
    refs={x.resolve() for x in snapshot61.dependencies(p,row,strict=False).values() if not x.resolve().is_relative_to(root)}
    shared=sum(st.st_size for _,st in snapshot61.walk(root) if st.st_nlink>1 and stat.S_ISREG(st.st_mode))
    with closing(core.connect()) as db:
        db.execute('BEGIN')
        rows,notes=_gather(pid,db)
    now=time.monotonic()
    token=secrets.token_hex(16)
    pending={}
    groups=defaultdict(list)
    for c in sorted(rows.values(),key=lambda x:x.label):
        key=secrets.token_hex(12)
        pending[key]=c
        groups[c.kind].append(dict(id=key,path=c.label,bytes=c.stamp[2],**({'pair':c.pair} if c.pair else {})))
    with _gate:
        for old in list(_plans):
            if now-_plans[old][0]>_TTL:
                del _plans[old]
        while len(_plans)>=16:
            del _plans[next(iter(_plans))]
        if pending:
            _plans[token]=(now,core.DATA,pid,pending)
    return dict(token=token,groups=[dict(id=k,label=v[0],description=v[1],files=groups[k])
                for k,v in _labels.items() if groups[k]],notes=notes,
                protected=dict(shared_bytes=shared,referenced_bytes=sum(x.stat().st_size for x in refs)))


def _validate(c):
    if c.sha and digest(c.path)!=c.sha:
        return False
    if c.twin and (digest(c.twin)!=c.sha or _stamp(c.twin)!=c.twin_stamp):
        return False
    return _stamp(c.path)==c.stamp


def remove(pid,token,ids):
    snapshot61.check_id(pid)
    require(type(token) is str and type(ids) is list and 0<len(ids)<=100000 and
            all(type(i) is str for i in ids) and len(set(ids))==len(ids),'请明确选择要清理的文件')
    with _gate:
        plan=_plans.pop(token,None)
    require(plan and plan[1:3]==(core.DATA,pid) and time.monotonic()-plan[0]<=_TTL,'清单已失效，请重新扫描')
    choices=plan[3]
    require(set(ids)<=choices.keys(),'清单不包含所选文件，请重新扫描')
    selected=[choices[k] for k in ids]
    pairs=Counter(c.pair for c in selected if c.pair)
    require(all(n==2 for n in pairs.values()),'对照样本需成对选择')
    _idle(pid)
    # Rehash only the explicitly selected registered files. Keep the database
    # writer lock out of this expensive pass, then re-check identities under it.
    try:
        require(all(_validate(c) for c in selected),'所选文件或保留副本有变化，请重新扫描')
    except OSError as e:
        raise ValueError('有文件不可用，请重新扫描') from e
    removed=size=0
    with vault61.exclusive(vault61.root(pid)),core.TASK_LOCK,layer_store._guard,closing(core.connect()) as db:
        _idle(pid)
        db.execute('BEGIN IMMEDIATE')
        require(db.execute('select 1 from projects where id=?',(pid,)).fetchone(),'项目不存在')
        current,_=_gather(pid,db)
        require(all(current.get(c.path)==c for c in selected),'文件或引用有变化，已暂停，请重新扫描')
        # Process the primary sample first. If it is locked, retain both sides.
        blocked=set()
        for c in sorted(selected,key=lambda x:x.label):
            try:
                if c.pair and c.pair in blocked:
                    continue
                if _stamp(c.path)!=c.stamp or (c.twin and _stamp(c.twin)!=c.twin_stamp):
                    raise ValueError('文件刚刚发生变化')
                c.path.unlink()
                removed+=1
                size+=c.stamp[2]
            except (OSError,ValueError):
                if c.pair:
                    blocked.add(c.pair)
    return dict(removed=removed,bytes=size,skipped=len(ids)-removed)


def execute(pid,body):
    require(isinstance(body,dict),'清理请求无效')
    try:
        if body=={'action':'scan'}:
            return scan(pid)
        require(set(body)=={'action','token','ids','confirmed'} and body['action']=='delete'
                and body['confirmed'] is True,'请在核对清单后确认清理')
        return remove(pid,body['token'],body['ids'])
    except (OSError,KeyError,TypeError,IndexError,RecursionError,json.JSONDecodeError) as exc:
        raise ValueError('未能安全核实文件，请检查工程和文件状态后重新扫描') from exc
