"""Persistent versioned multitrack document and local output registry."""
import threading
import json
from . import core, layer_doc, layer_render, layer_sources, layer_native, layer_rebuild

_jobs = {}
_guard = threading.RLock()


def _read(db, pid):
    row = db.execute("select data from layer_edits where project_id=?", (pid,)).fetchone()
    if not row:return None
    item=json.loads(row[0])
    doc=item['doc']
    if doc['schema']==50:
        def upgrade(value):
            if isinstance(value,list):
                for entry in value:upgrade(entry)
            if isinstance(value,dict):
                if value.get('kind')=='ring' and 'start' in value:
                    for k,v in dict(rotation=0,track=[],arcs=[]).items():value.setdefault(k,v)
                if value.get('kind')=='video' and 'start' in value:value.setdefault('crop',[])
                for entry in value.values():upgrade(entry)
        upgrade(doc)
        doc.update(schema=51,direct=False)
    if doc['schema']==51:
        def add_effect_fields(value):
            if isinstance(value,list):
                for entry in value:add_effect_fields(entry)
            elif isinstance(value,dict):
                if 'start' in value and value.get('kind')=='overlay':
                    value.setdefault('panel',None)
                    value.setdefault('keyframes',[])
                if 'start' in value and value.get('kind')=='label':
                    value.setdefault('background','#0B171E')
                for entry in value.values():add_effect_fields(entry)
        add_effect_fields(doc)
        doc['schema']=52
    return item


def _revision(db, pid):
    row=db.execute("select data from projects where id=?", (pid,)).fetchone()
    if row is None:
        raise ValueError('项目不存在')
    return json.loads(row[0]).get('revision',0)


def _write(db,pid,state):
    db.execute("insert or replace into layer_edits values(?,?)", (pid,core.dump(state)))


def install(p,directory,info,files,notes=(),*,origins=None):
    pid=p['id']
    doc=layer_doc.make(**info)
    if p.get('cut_locks',{}).get('captions'):
        for x in doc['items']:
            if x['kind']=='caption':
                x['protected']=['start','end','text']
    if set(files)!=set(doc['media']):
        raise ValueError('轨道源与媒体清单不相符')
    row=dict(doc=doc,origins=layer_rebuild.capture(info,files,p,origins),base=p['revision'],directory=directory,files=files,renders=[],notes=list(notes),changes=[])
    for key in files:
        _file(pid,row,key)
    with core.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        if _read(db,pid):
            raise ValueError('已有精修时间线，已保留手动编辑')
        if _revision(db,pid)!=p['revision']:
            raise ValueError('准备时镜头已变化，请重新建立时间线')
        _write(db,pid,row)
    return layer_doc.public(doc)


def _file(pid,row,key):
    root=(core.project_dir(pid)/'layers').resolve()
    folder=(root/row['directory']).resolve()
    ref=row['files'][key]
    if isinstance(ref,dict):
        if 'bundled' not in ref:
            return layer_native.resolve(ref)
        ref=ref['bundled']
    path=(folder/ref).resolve()
    if not folder.is_relative_to(root) or not path.is_relative_to(folder) or not path.is_file():
        raise ValueError('本机分层素材不可用')
    return path


def state(pid):
    # Read job state before the committed document. A completed job must
    # never be paired with the previous media or previous render list.
    with _guard:
        task=dict(_jobs[pid]) if pid in _jobs else None
    with core.connect() as db:
        rev=_revision(db,pid)
        row=_read(db,pid)
    if not row:
        return dict(doc=None,stale=False,renders=[],notes=[],task=task)
    return dict(origins=layer_rebuild.public(row),doc=layer_doc.public(row['doc']),stale=rev!=row['base'],base=row['base'],
                notes=row['notes'],renders=row['renders'],changes=row['changes'][-12:],task=task)


def media_file(pid,directory,key,*,index=None):
    if directory=='color55':
        from .layer_live import serve
        with core.connect() as db:_revision(db,pid)
        return serve(pid,key)
    # Byte ranges only require a single reference, not all recipes and history.
    proxy=key.startswith('px-')
    name=key[3:] if proxy else key
    if directory!='renders' and layer_doc._ident(name):
        if index is None:
            from .layer_access import select_index
            with core.connect() as db:folder,refs=select_index(db,pid)
        else:
            folder,refs=index.get(core.DATA/'workbench.db',pid)
        if folder==directory and name in refs:
            ref=refs[name]
            if proxy:
                ref=ref.get('proxy') if isinstance(ref,dict) else None
            if not proxy and isinstance(ref,dict) and ref.get('seek'):
                ref=ref['seek']
            if ref:
                return _file(pid,dict(directory=directory,files={key:ref}),key)
    if directory=='renders':
        with core.connect() as db:row=_read(db,pid)
        if row and any(e['id']==key for e in row['renders']):
            return _file(pid,dict(directory='renders',files={key:key+'.mp4'}),key)
    raise ValueError('未知分层文件')


def _progress(pid,value,message,status='running'):
    with _guard:
        _jobs[pid]=dict(state=status,progress=int(value),message=message)


class _Task(core.Task):
    def update(self,progress,message):
        self.check()
        _progress(self.pid,progress,message)


def _save_render(pid,row,a,b,depth=8,gpu=False):
    doc=row['doc']
    key=core.uid()
    destination=core.project_dir(pid)/'layers'/'renders'/(key+'.mp4')
    used={i['source'] for i in doc['items'] if i.get('source') and not i['hidden'] and i['start']<b and i['end']>a}
    paths={name:_file(pid,row,name) for name in used}
    if depth==10:
        for k in used:
            ref=row['files'][k]
            if isinstance(ref,dict) and ref.get('ten'):
                paths[k]=_file(pid,dict(directory=row['directory'],files={k:ref['ten']}),k)
    opts={'depth':10} if depth==10 else {}
    if gpu:opts['gpu']=True
    result=layer_render.render(doc,paths,destination,a,b,lambda value:_progress(pid,value,'正在合成分层时间线'),**opts)
    label='全片' if (a,b)==(0,doc['frames']) else f'片段 {a}–{b}'
    if depth==10:label+=' · 10 bit'
    entry=dict(result,id=key,version=doc['version'],name=f'{label} · v{doc["version"]}',
               start=a,end=b,created=core.now(),url=f'/api/projects/{pid}/layers/files/renders/{key}')
    with core.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        current=_read(db,pid)
        if not current or current['directory']!=row['directory']:
            raise ValueError('工程已更换，输出未登记')
        current['renders'].append(entry)
        _write(db,pid,current)
    return entry

def _start(pid,body):
    mode=body['action']
    with _guard:
        if _jobs.get(pid,{}).get('state')=='running':
            raise ValueError('请等待当前分层任务结束')
        with core.connect() as db:
            row=_read(db,pid)
        p=core.get_project(pid)
        if mode=='prepare':
            if row or body['version'] or set(body)-{'action','version','direct','path'}:
                raise ValueError('请刷新工程，已有精修不会被替换')
            if 'path' in body:
                if not body.get('direct') or p.get('scenes') or not isinstance(body['path'],str):
                    raise ValueError('从素材起剪只用于没有镜头的项目')
            elif not p.get('scenes'):
                raise ValueError('请先选择原片，或从已有剪辑建立时间线')
        else:
            if not row or body['version']!=row['doc']['version']:
                raise ValueError('多轨版本已变化，请刷新后导出')
            if mode=='rebuild':
                if set(body)-{'adjust','colors'}!={'action','id','version'} or not isinstance(body['id'],str):
                    raise ValueError('请指定重建目标')
                if 'colors' in body:
                    from .layer_color_flow import changes
                    if 'adjust' in body:raise ValueError('请分别提交合成和调色')
                    changes(row,body['colors'])
                elif 'adjust' in body:
                    if not isinstance(body['adjust'],dict) or body['id']=='*':raise ValueError('请指定单一合成镜头')
                else:layer_rebuild.candidates(row,body['id'])
            a,b=body.get('start',0),body.get('end',row['doc']['frames'])
            if (mode=='render' and (set(body)-{'action','version','start','end','depth','gpu'} or type(body.get('gpu',False))!=bool or type(body.get('depth',8))!=int or body.get('depth',8) not in (8,10))) or type(a)!=int or type(b)!=int or not 0<=a<b<=row['doc']['frames']:
                raise ValueError('无效的导出范围')
        _progress(pid,0,{'prepare':'正在准备画面和分轨','rebuild':'正在检查原片','render':'正在导出'}[mode])
    def run():
        try:
            if mode=='prepare':
                directory=core.uid()
                out=core.project_dir(pid)/'layers'/directory
                build=layer_native.build if body.get('direct') else layer_sources.prepare
                if 'path' in body:
                    info,files,notes=layer_native.first(p,out,body['path'])
                else:
                    info,files,notes=build(p,out,_Task(pid,'建立分层时间线'))
                install(p,directory,info,files,notes)
                message='已建立精修时间线'
            elif mode=='rebuild':
                n=layer_rebuild.rebuild(pid,row,body['id'],_Task(pid,'重建原片'),body.get('adjust'),body.get('colors'))
                message=f'已重建 {n} 个镜头，可撤销'
            else:
                entry=_save_render(pid,row,a,b,body.get('depth',8),body.get('gpu',False))
                message='导出完成' if not entry['clipped'] else '音轨峰值超限，请降低增益'
            _progress(pid,100,message,'done')
        except Exception as exc:
            _progress(pid,0,str(exc)[:450] or '分层任务失败','error')
    threading.Thread(target=run,daemon=True,name='layer-'+pid).start()


def change(pid,body,*,return_proposal=False):
    if not isinstance(body,dict) or type(body.get('version'))!=int:
        raise ValueError('请指定分层工程版本')
    if body.get('action') in ('colorPreview','colorMatch','colorTrack','colorLive','colorSegment'):
        from .layer_color_flow import view
        with core.connect() as db:row=_read(db,pid)
        if not row or row['doc']['version']!=body['version']:raise ValueError('请刷新时间线')
        return view(pid,row,body)
    if body.get('action')=='compoundFrame':
        if set(body)-{'adjust'}!={'action','version','id','frame'}:raise ValueError('请指定合成镜头与帧')
        with core.connect() as db:row=_read(db,pid)
        if not row or row['doc']['version']!=body['version']:raise ValueError('请刷新时间线')
        return layer_rebuild.inspect_compound(pid,row,body)
    if body.get('action')=='originFrame':
        if set(body)!={'action','version','id','frame'}:raise ValueError('请指定当前镜头与帧')
        with core.connect() as db:row=_read(db,pid)
        if not row or row['doc']['version']!=body['version']:raise ValueError('请刷新时间线')
        return layer_rebuild.compare(pid,row,body['id'],body['frame'])
    if body.get('action')=='audit':
        with core.connect() as db:row=_read(db,pid)
        if not row or row['doc']['version']!=body['version']:raise ValueError('请刷新时间线')
        return layer_rebuild.audit(pid,row,_file)
    if body.get('action') in ('import','track','anchor'):
        with core.connect() as db:row=_read(db,pid)
        if not row or row['doc']['version']!=body['version']:raise ValueError('精修版本已变化，请刷新')
        doc=row['doc']
        if body['action']=='import':
            if set(body)!={'action','version','path'} or not isinstance(body['path'],str):
                raise ValueError('请指定本机媒体')
            from pathlib import Path
            path=Path(body['path'])
            if not path.is_absolute() or not path.is_file():raise ValueError('请选择已存在的素材文件')
            from .media_reuse61 import digest, layer_signatures, matching_source
            from . import media
            path=path.resolve(strict=True)
            if path.suffix.lower() not in media.VIDEO|media.IMAGE:raise ValueError('只能导入视频或图片')
            folder=core.project_dir(pid)/'layers'/row['directory']
            before=layer_native.reference(path)
            signature=digest(path)
            reused=matching_source(row,folder,path,signature)
            layer_native.resolve(before)
            if reused and Path(row['files'][reused]['original'])==path:
                result=state(pid)
                if result['doc']['version']!=body['version']:raise ValueError('精修版本已变化，请刷新')
                return dict(result,imported_key=reused,reused=True)
            name='local-'+core.uid()
            created=[]
            try:
                if reused:
                    # Keep the selected original independently relinkable. Only
                    # its verified, immutable preview surfaces may be shared.
                    prior=row['files'][reused]
                    ref=dict(before,**{k:prior[k] for k in ('proxy','seek','ten','reuse_hashes') if k in prior})
                    ref.setdefault('reuse_hashes',{'original':signature})
                    url=f'/api/projects/{pid}/layers/files/{folder.name}/'
                    meta=dict(doc['media'][reused],name=path.name,url=url+name,fit='cover')
                    if ref.get('proxy'):meta['proxyUrl']=url+'px-'+name
                else:
                    meta,ref=layer_native.register(pid,folder,name,path,doc['fps'])
                    created=[folder/ref[k] for k in ('proxy','seek') if ref.get(k)]
                    ref['reuse_hashes']=layer_signatures(folder,ref,signature)
                layer_native.resolve(before)
                with core.connect() as db:
                    db.execute('BEGIN IMMEDIATE')
                    current=_read(db,pid)
                    if not current or current['doc']['version']!=body['version'] or current['directory']!=row['directory']:
                        raise ValueError('精修版本已变化，素材未加入，请重试')
                    current['files'][name]=ref
                    current.setdefault('origins',{})[name]=dict(mode='direct',source=path.name,fps=meta.get('fps'),in_frame=0,notes='本机素材')
                    current['doc']['media'][name]=layer_doc._media(name,meta)
                    current['doc']['version']+=1
                    current['doc']['direct']=True
                    _write(db,pid,current)
            except Exception:
                for f in created:f.unlink(missing_ok=True)
                raise
            return dict(state(pid),imported_key=name,reused=bool(reused))
        from .layer_follow import follow
        target=next((i for i in doc['items'] if i['id']==body.get('id')),None)
        if not target or target['locked'] or target['kind'] not in ('overlay','ring'):
            raise ValueError('请选择可编辑的圈线或画中画')
        files={i['source']:_file(pid,row,i['source']) for i in doc['items'] if i['kind']=='video'
               and not i['hidden'] and i['start']<target['end'] and i['end']>target['start']}
        op=follow(doc,files,body)
        body=dict(action='edit',version=body['version'],ops=[op],
                  reason='逐帧跟踪' if body['action']=='track' else '手工校准')
    if body.get('action')=='preview':
        # Run the same validation and merge as accept, on the detached snapshot only.
        with core.connect() as db:
            _revision(db,pid)
            row=_read(db,pid)
        if not row:
            raise ValueError('请先建立精修时间线')
        trial=layer_doc.apply(row['doc'],dict(body,action='accept'))
        return dict(id=body['id'],version=body['version'],items=trial['items'])
    if body.get('action') in ('prepare','render','rebuild'):
        _start(pid,body)
    else:
        with core.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            _revision(db,pid)
            row=_read(db,pid)
            if not row:
                raise ValueError('请先在多轨精修页建立时间线')
            doc=layer_doc.apply(row['doc'],body)
            row['doc']=doc
            row['changes']=(row['changes']+[dict(action=body['action'],version=doc['version'],
              reason=body.get('reason',''),time=core.now())])[-80:]
            _write(db,pid,row)
            if return_proposal and body['action']=='propose':
                # Return this write's own proposal even when a second editor is active.
                return dict(version=doc['version'],proposal=layer_doc.public(doc)['proposals'][-1],
                            pending=True,message='提案等待人工接受，未修改成片。')
    return state(pid)

def agent(name,args):
    """AI can propose, never accept its own changes or unlock fields."""
    pid=args['project_id']
    if name=='layer_propose':
        return change(pid,dict(action='propose',version=args['version'],ops=args['ops'],
                               reason=args['reason']),return_proposal=True)
    if name!='layer_inspect':
        raise ValueError('不可用的分层操作')
    snapshot=state(pid)
    doc=snapshot['doc']
    if doc is None:
        return dict(ready=False,message='请先在多轨精修页建立时间线')
    offset=args.get('offset',0)
    items=[r for r in doc['items'] if not args.get('kind') or r['kind']==args['kind']]
    return dict(ready=True,version=doc['version'],frames=doc['frames'],fps=doc['fps'],
                width=doc['width'],height=doc['height'],total=len(items),stale=snapshot['stale'],
                offset=offset,items=items[offset:offset+args.get('limit',30)],
                pending=[{'id':q['id'],'reason':q['reason'],'conflicts':q['conflicts']} for q in doc['proposals']])
