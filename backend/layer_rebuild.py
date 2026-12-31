"""Non-destructive master links. Only the host can install a render recipe.

A shot's layer offsets stay in project frames. Each rebuilt clip gets a new
media id, so a preview or undo can never read the other version's proxy.
"""
from pathlib import Path
import json
import zlib
import base64
import av
from . import core, layer_native, layer_doc


def pack(recipe):
    if recipe is None:return None
    flat=json.dumps(recipe,allow_nan=False,separators=(',',':')).encode('utf8')
    if len(flat)>24*1024*1024:raise ValueError('重建配方过大')
    return base64.b64encode(zlib.compress(flat,4)).decode('ascii')


def unpack(recipe):
    if not isinstance(recipe,str):return recipe
    dec=zlib.decompressobj()
    payload=dec.decompress(base64.b64decode(recipe,validate=True),24*1024*1024+1)
    if not dec.eof or dec.unused_data or len(payload)>24*1024*1024:raise ValueError('重建配方不完整')
    return json.loads(payload)


def capture(info, files, project, links=None):
    """Freeze local references when the edit is created. Never accept paths from a proposal."""
    links = links or {}
    masters = {}
    assets = {a['id']: a for a in project.get('assets', [])}
    scenes = project.get('scenes', [])
    for key in {i['source'] for i in info['items'] if i['kind']=='video'}:
        meta = info['media'][key]
        ref = files[key]
        link = links.get(key)
        if link:
            mode = link['mode']
            if mode not in ('direct', 'recipe', 'baked'):
                raise ValueError('原片映射类型无效')
            origin = dict(mode=mode, source=link.get('source') or meta['name'],
                          fps=link.get('fps'), in_frame=link.get('in_frame'),
                          rebuilt=bool(link.get('rebuilt')),notes=link.get('notes',''), recipe=pack(link.get('recipe')))
            if mode == 'recipe' and not origin['recipe']:
                raise ValueError('此镜头没有可执行的处理参数')
            if link.get('path') and Path(link['path']).is_file():
                origin['master'] = layer_native.reference(link['path'])
                origin['source'] = Path(link['path']).name
            if mode == 'recipe' and not origin.get('master'):
                raise ValueError('找不到配方所需的原始文件')
            masters[key] = origin
        elif key.startswith('processed') and key[9:].isdigit() and int(key[9:]) < len(scenes):
            ix = int(key[9:])
            s = scenes[ix]
            asset = assets[s['asset_id']]
            rate = asset.get('fps') or project['fps']
            masters[key] = dict(mode='scene', scene=ix, master=layer_native.reference(asset['path']),
                source=Path(asset['path']).name, fps=rate, in_frame=round(s.get('source_in',0)*rate),
                notes='原始工程镜头，保留运镜、调色和速度')
        elif not links and info.get('direct') and isinstance(ref,dict):
            masters[key] = dict(mode='direct', source=meta['name'], fps=meta.get('fps'), in_frame=0,
                                notes='直接引用源文件')
        else:
            masters[key] = dict(mode='baked', source=meta['name'], notes='保留处理后的画面')
    return masters


def public(row):
    """Slim manifest for the local inspector. No filenames with private directories or raw recipes."""
    out={}
    for key, spec in row.get('origins',{}).items():
        out[key]={field:spec.get(field) for field in ('mode','source','in_frame','fps','notes','rebuilt','parts','color','depth')}
    return out


def master(pid,row,spec):
    ref=spec.get('master',{})
    if ref.get('bundled'):
        base=(core.project_dir(pid)/'layers'/row['directory']).resolve()
        path=(base/ref['bundled']).resolve()
        if not path.is_relative_to(base) or not path.is_file() or path.stat().st_size!=ref['bytes']:
            raise ValueError('归档原片缺失或已变化')
        return path
    if ref.get('original'):
        return layer_native.resolve(ref)
    raise ValueError('此归档没有原片')


def _check_all(pid,row,spec):
    from .layer_assembly import resolve
    if spec.get('parts'):
        return resolve(pid,row,spec)
    return master(pid,row,spec)


def audit(pid,row,file_for):
    issues=[]
    checked=set()
    for i in row['doc']['items']:
        if i['kind']!='video' or i['source'] in checked:
            continue
        key=i['source']
        checked.add(key)
        spec=row.get('origins',{}).get(key,{})
        for role in ('picture','master'):
            try:
                if role=='picture':
                    file_for(pid,row,key)
                    ref=row['files'][key]
                    if isinstance(ref,dict):
                        for field in ('ten','seek','proxy'):
                            if ref.get(field):
                                file_for(pid,dict(directory=row['directory'],files={key:ref[field]}),key)
                    if spec.get('color'):
                        from .layer_live import bind
                        bind(pid,spec,spec['color'])
                elif spec.get('mode') in ('recipe','scene'):
                    _check_all(pid,row,spec)
            except (OSError,ValueError):
                issues.append(dict(id=i['id'],source=key,frame=i['start'],role=role))
    return dict(checked=len(checked),issues=issues)


def _scene(project, spec, work, progress):
    from . import layer_sources, render
    plate,_,_,_=layer_sources.layout(project)
    ix=spec['scene']
    shots=plate['scenes']
    if not 0<=ix<len(shots):
        raise ValueError('原工程镜头已变化')
    shot=shots[ix]
    asset=next(a for a in project['assets'] if a['id']==shot['asset_id'])
    if Path(asset['path']).resolve()!=layer_native.resolve(spec['master']):
        raise ValueError('原工程素材已变更')
    first=sum(x['frames'] for x in shots[:ix])
    plate['scenes']=[dict(s,overlays=[]) for s in shots]
    return render.render_project(project['id'],progress,start=first/project['fps'],
             seconds=shot['frames']/project['fps'],quality='high',layer_plate=(plate,work/'scene'))


def validate(path, expected):
    with av.open(str(path)) as media:
        stream=media.streams.video[0]
        if ((stream.width,stream.height)!=(expected['width'],expected['height'])
           or not stream.average_rate or abs(float(stream.average_rate)-expected['fps'])>.002
           or stream.frames!=expected.get('originFrames',expected['frames'])):
            raise ValueError('重建画面尺寸、帧率或长度与原剪点不符')
        next(media.decode(stream))


def candidates(row, key):
    items = [r for r in row['doc']['items'] if r['kind']=='video' and not r['locked']
             and (key=='*' or r['id']==key) and
             row.get('origins',{}).get(r['source'],{}).get('mode') in ('recipe','scene')]
    if not items:
        raise ValueError('没有可重建的未锁定镜头')
    if len(items)>512:
        raise ValueError('一次重建最多 512 个镜头，请单独选择')
    return items


def rebuild(pid,row,key,progress,adjust=None,colors=None):
    """Stage all media first. A single versioned edit commits only after full success."""
    from .media_reuse61 import staging
    from . import layer_store
    project=core.get_project(pid)
    doc=row['doc']
    folder=core.project_dir(pid)/'layers'/row['directory']
    from . import layer_color_flow as flow
    if colors is not None:
        if adjust is not None:raise ValueError('请分别提交合成和调色')
        selected=flow.changes(row,colors)
        items=[flow.lookup(row,k,True) for k in selected]
        # Two timeline cuts may share a file while using different grades.
        key_for=lambda i:i['id']
        specs={i['id']:dict(flow.base(pid,row,i),color=selected[i['id']]) for i in items}
    else:
        key_for=lambda i:i['source']
        if adjust is None:
            items=candidates(row,key)
            specs={i['source']:row['origins'][i['source']] for i in items}
        else:
            from .layer_assembly import adjusted
            items=[flow.lookup(row,key,True)]
            specs={items[0]['source']:adjusted(pid,row,items[0],adjust)}
    sources={key_for(i):i['source'] for i in items}
    action='镜头调色' if colors is not None else '原片重建'
    for spec in specs.values():
        _check_all(pid,row,spec)
        if spec['mode']=='scene' and project['revision']!=row['base']:
            raise ValueError('原剪辑版本已变更，拒绝使用过期配方')
    new={}
    created=[]
    try:
        for n,(target,spec) in enumerate(specs.items()):
            source=sources[target]
            progress.update(round(n*94/len(specs)), f'{action} {n+1} / {len(specs)}')
            original=_check_all(pid,row,spec)
            newkey='rebuilt-'+core.uid()
            dest=folder/('hq-'+newkey+'.mp4')
            with staging(folder,'镜头重建') as td:
                extra_ten=None
                if spec['mode']=='scene':
                    out=_scene(project,spec,Path(td),progress)
                else:
                    from . import layer_origin
                    out=Path(td)/'out.mp4'
                    def tick(done,total):
                        if done%10==0:
                            progress.update(round((n+done/total)*94/len(specs)), f'{action} {n+1} / {len(specs)} · {done} / {total} 帧')
                    from . import layer_live
                    from .layer_color import Processor
                    recipe=unpack(spec['recipe'])
                    cfg=spec.get('color') or {}
                    matte=layer_live.bind(pid,spec,cfg)
                    if spec.get('parts') or colors is not None or spec.get('depth')==10:
                        from . import layer_depth
                        spec['depth']=10
                        extra_ten=Path(td)/'ten.mp4'
                        layer_depth.rebuild(original,recipe,extra_ten,progress=tick,cfg=cfg,matte=matte,preview=out)
                    else:
                        options=dict(processor=Processor(cfg,matte)) if cfg else {}
                        layer_origin.rebuild(original,recipe,out,progress=tick,**options)
                expected=doc['media'][source]
                if spec.get('parts'):
                    recipe=unpack(spec['recipe'])
                    expected=dict(expected,width=doc['width'],height=doc['height'],fps=doc['fps'],originFrames=recipe['frames'])
                    if extra_ten:validate(extra_ten,expected)
                elif extra_ten:
                    # A camera plate may start at 59.94 fps while the rebuilt
                    # single-source plate is a 29.97 fps presentation timeline.
                    r=unpack(spec['recipe'])
                    expected=dict(expected,width=r['width'],height=r['height'],fps=r['fps'][0]/r['fps'][1],originFrames=len(r['ids']))
                    validate(extra_ten,expected)
                validate(out,expected)
                _check_all(pid,row,spec)
                if dest.exists():
                    raise ValueError('重建目标已存在')
                # Both files are staged on this volume in a disposable job
                # folder. Publish by rename, never duplicate a full 4K plate.
                if not Path(out).resolve(strict=True).is_relative_to(Path(td).resolve()):
                    raise ValueError('重建输出必须位于本次临时目录内')
                Path(out).rename(dest)
                created.append(dest)
                if extra_ten:
                    ten=folder/('ten-'+newkey+'.mp4')
                    if ten.exists():raise ValueError('10 位缓存目标已存在')
                    extra_ten.rename(ten)
                    created.append(ten)
            meta,ref=layer_native.register(pid,folder,newkey,dest,doc['fps'],doc['media'][source].get('fit','cover'),short_gop=True)
            if extra_ten:ref['ten']=ten.name
            if ref.get('proxy'):created.append(folder/ref['proxy'])
            meta['name']=('调色 · ' if spec.get('color') else '重建 · ')+spec['source'][:130]
            new[target]=(newkey,meta,ref)
        with core.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            current=layer_store._read(db,pid)
            if (not current or current['doc']['version']!=doc['version'] or current['directory']!=row['directory']
                    or layer_store._revision(db,pid)!=project['revision']):
                raise ValueError('重建时项目已更改，未替换任何镜头')
            for old,(name,meta,ref) in new.items():
                _check_all(pid,row,specs[old])
                current['files'][name]=ref
                current['origins'][name]=dict(specs[old],rebuilt=True)
                current['doc']['media'][name]=layer_doc._media(name,meta)
            ops=[dict(op='set',id=i['id'],fields=dict(source=new[key_for(i)][0],crop=i.get('crop',[]))) for i in items]
            current['doc']=layer_doc.apply(current['doc'],dict(action='edit',version=doc['version'],ops=ops,reason=action))
            current['changes']=(current.get('changes',[])+[dict(action='rebuild',version=current['doc']['version'],
                                time=core.now(),reason=f'{action} {len(items)} 个镜头')])[-80:]
            layer_store._write(db,pid,current)
        return len(items)
    except Exception:
        for path in created:
            path.unlink(missing_ok=True)
        raise


def compare(pid,row,item_id,frame):
    """One explicit local request, never stream unmasked frames for flattened graphics."""
    from . import layer_origin
    import cv2
    item=next((i for i in row['doc']['items'] if i['id']==item_id and i['kind']=='video'),None)
    if not item or type(frame) is not int or not item['start']<=frame<item['end']:
        raise ValueError('请选择范围内的画面帧')
    spec=row.get('origins',{}).get(item['source'])
    if not spec or spec['mode']!='recipe':
        raise ValueError('当前画面不支持配方源帧对照')
    if spec.get('parts'):
        raise ValueError('复合镜头仅支持带保护的合成对照')
    cfg=unpack(spec['recipe'])
    offset=item['offset']+frame-item['start']
    if offset>=layer_origin.validate(cfg):raise ValueError('缺少当前帧对应的原始画面')
    index=cfg['ids'][offset]
    samples=layer_origin._read_frames(master(pid,row,spec),[index],cfg)
    try:
        picture=next(samples)
    finally:
        samples.close()
    w,h=cfg['width'],cfg['height']
    scale=min(1,960/w,540/h)
    small=cv2.resize(picture,(max(1,round(w*scale)),max(1,round(h*scale))),interpolation=cv2.INTER_AREA)
    ok,buf=cv2.imencode('.jpg',small,[cv2.IMWRITE_JPEG_QUALITY,90])
    if not ok:raise ValueError('无法读取源帧')
    return dict(frame=frame,version=row['doc']['version'],index=index,image='data:image/jpeg;base64,'+
                base64.b64encode(buf).decode('ascii'))


def inspect_compound(pid,row,body):
    from .layer_assembly import resolve, adjusted
    from .layer_compound import frames
    import cv2
    frame=body['frame']
    item=next((i for i in row['doc']['items'] if i['id']==body['id'] and i['kind']=='video'),None)
    if not item or type(frame)!=int or not item['start']<=frame<item['end']:
        raise ValueError('请选择当前画面')
    spec=adjusted(pid,row,item,body['adjust']) if body.get('adjust') is not None else row['origins'][item['source']]
    if not spec.get('parts'):raise ValueError('当前没有合成图层')
    cfg=unpack(spec['recipe'])
    index=frame-item['start']+item['offset']
    it=frames(resolve(pid,row,spec),cfg,[index])
    try:
        image=next(it)
        if spec.get('color'):
            from .layer_color import Processor
            from .layer_live import bind
            image=Processor(spec['color'],bind(pid,spec,spec['color']))(image,index)
    finally:
        it.close()
    w,h=cfg['width'],cfg['height']
    scale=min(1,960/w,540/h)
    small=cv2.resize(image,(max(1,round(w*scale)),max(1,round(h*scale))),interpolation=cv2.INTER_AREA)
    ok,buf=cv2.imencode('.jpg',small,[cv2.IMWRITE_JPEG_QUALITY,90])
    if not ok:raise ValueError('预览失败')
    return dict(version=row['doc']['version'],frame=frame,index=index,
                image='data:image/jpeg;base64,'+base64.b64encode(buf).decode('ascii'))
