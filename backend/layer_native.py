"""Host-only external media references. Sequence offsets are always in project frames."""
from pathlib import Path
import os
import subprocess
from PIL import Image
from . import core,media

def reference(path,proxy=None):
    path=Path(path).resolve(strict=True)
    st=path.stat()
    ref=dict(original=str(path),bytes=st.st_size,modified=st.st_mtime_ns)
    if proxy:ref['proxy']=Path(proxy).name
    return ref

def resolve(ref):
    path=Path(ref['original'])
    try:st=path.stat()
    except OSError:raise ValueError(f'原片离线，请恢复文件 {path.name}') from None
    if st.st_size!=ref['bytes'] or st.st_mtime_ns!=ref['modified']:
        raise ValueError(f'原片已更换，请复核并重新导入 {path.name}')
    return path

def proxy(path,out,fps,alpha=False):
    tmp=out.with_name('pending-'+core.uid()+out.suffix)
    cmd=['ffmpeg','-nostdin','-v','error','-xerror','-threads','4','-i',path,
         '-filter_threads','3','-map','0:v:0','-an','-vf',
         f"fps={fps:.12f},scale='min(1280,iw)':'min(1280,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1"]
    enc=(['-c:v','libvpx-vp9','-row-mt','1','-auto-alt-ref','0','-pix_fmt','yuva420p','-cpu-used','5','-crf','23','-b:v','0'] if alpha
         else ['-c:v','libx264','-threads','4','-preset','veryfast','-crf','19','-g','24','-bf','0','-pix_fmt','yuv420p','-movflags','faststart'])
    try:
        subprocess.run([*cmd,*enc,tmp],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=7200)
        os.replace(tmp,out)
    except subprocess.SubprocessError:
        raise ValueError('无法生成预览代理，请检查原片和可用空间') from None
    finally:tmp.unlink(missing_ok=True)

def register(pid,folder,key,path,fps,fit='cover',*,known=None,ready=None,short_gop=False):
    path=Path(path).resolve(strict=True)
    url=f'/api/projects/{pid}/layers/files/{folder.name}/'
    ref=reference(path)
    if path.suffix.lower() in media.IMAGE:
        with Image.open(path) as im:
            width,height=im.size
            im.verify()
        return dict(kind='image',name=path.name,url=url+key,frames=100000000,
                    width=width,height=height,fit=fit),ref
    if path.suffix.lower() not in media.VIDEO:raise ValueError('只能导入视频或图片')
    meta=known or media.probe(path)
    srcfps=meta['fps']
    if not srcfps or not meta['width'] or not meta['duration']:raise ValueError('没有可用视频轨')
    count=meta.get('originFrames') or max(1,round(srcfps*meta['duration']))
    fmt=meta.get('pix_fmt','')
    alpha=fmt.startswith(('rgba','bgra','argb','yuva','gbrap','abgr'))
    force=meta.get('codec') not in ('h264','vp9','vp8','av1') or alpha or '10' in fmt
    info=dict(kind='video',name=path.name,url=url+key,frames=max(1,round(fps*meta['duration'])),
              originFrames=count,fps=srcfps,width=meta['width'],height=meta['height'],fit=fit)
    if ready or force or max(meta['width'],meta['height'])>1920:
        out=folder/(key+('.webm' if alpha else '.mp4'))
        if ready is not None:
            out=Path(ready)
            if out.parent.resolve()!=folder.resolve() or not out.is_file():raise ValueError('代理不在当前工程内')
        else:proxy(path,out,fps,alpha)
        info.update(proxyUrl=url+'px-'+key,forceProxy=force)
        ref['proxy']=out.name
        # Also provide a full-resolution seek surface for short UHD SDR rushes.
        # A media error or missing space leaves the original + proxy available.
        if (not ready and not short_gop and not alpha and max(meta['width'],meta['height'])>1920 and
                meta['width']*meta['height']<=4096*2160 and meta['duration']<=30 and
                meta.get('color_transfer') in ('bt709','unknown',None) and
                meta.get('color_space') in ('bt709','unknown',None) and
                meta.get('color_primaries') in ('bt709','unknown',None) and
                meta.get('color_range') not in ('pc','jpeg') and
                os.environ.get('YINGXU_SEEK','1')!='0'):
            from . import layer_seek
            import shutil
            seek=folder/('seek-'+key+'.mp4')
            try:
                if shutil.disk_usage(folder).free>3*1024**3:
                    layer_seek.build(path,seek,fps,info['frames'],meta['width'],meta['height'])
                    ref['seek']=seek.name
                    info['forceProxy']=False
            except (OSError,ValueError,subprocess.SubprocessError):
                pass
    return info,ref

def build(p,folder,task):
    from . import layer_sources as ls, color_grade, render
    folder=Path(folder)
    folder.mkdir(parents=True,exist_ok=True)
    plate,items,spans,notes=ls.layout(p)
    assets={a['id']:a for a in p['assets']}
    items=[i for i in items if i['kind']!='video']
    notes=[n for n in notes if '画中画' not in n]
    w,h,fps=p['width'],p['height'],p['fps']
    files={};library={};indexed={}
    def add(a,fit):
        entry=(a.get('id'),fit)
        if entry not in indexed:
            key='src'+str(len(library)+1)
            library[key],files[key]=register(p['id'],folder,key,a['path'],fps,fit)
            indexed[entry]=key
        return indexed[entry]
    pos=0
    preserved=[]
    for n,s in enumerate(plate['scenes']):
        task.update(3+int(n*70/len(plate['scenes'])),'索引原片与生成代理')
        a=assets[s['asset_id']]
        fit=s.get('fit') or s.get('fit_mode') or p.get('fit_mode','contain')
        if s.get('redactions') or s.get('reverse') or a['kind'] not in ('image','video'):
            raise ValueError('当前片段需要专用的遮挡或动画处理，请返回原精剪工程。')
        end=pos+s['frames']
        offset=round(fps*s.get('source_in',0))
        grade=color_grade.resolve_effective_grade(p,s,a)
        special=(s.get('speed',1)!=1 or s.get('denoise') or s.get('stabilize') or
                 s.get('mosaic') or s.get('hero_titles') or s.get('lighting') or
                 s.get('exposure') or s.get('zoom',1)!=1 or s.get('transition') or
                 color_grade.has_color_transform(grade) or grade.get('sharpen',0) or
                 (s.get('motion') or {}).get('kind','none')!='none')
        name=a['name'][:90]
        if special:
            # Isolate only the processed shot. Never bake titles or detachable overlays into it.
            preserved.append(n+1)
            key='processed'+str(n)
            clean=dict(plate,scenes=[dict(r,overlays=[]) for r in plate['scenes']])
            baked=render.render_project(p['id'],task,start=pos/fps,seconds=s['frames']/fps,
                      quality='high',layer_plate=(clean,folder/key))
            library[key],files[key]=register(p['id'],folder,key,baked,fps)
            name='原效果 · '+name
            library[key]['name']=name
            files[key]=str(baked.relative_to(folder)) if not files[key].get('proxy') else files[key]
            offset=0
        else:
            key=add(a,'contain' if fit=='contain' else 'cover')
            if s.get('saturation',1)!=1:
                items.append(dict(id=f'grade-{n}',kind='grade',start=pos,end=end,saturation=s['saturation']))
        items.append(dict(id=f'v-{n}',kind='video',start=pos,end=end,name=name,
                       locked=bool(s.get('locked')),source=key,offset=offset))
        for j,o in enumerate(s.get('overlays') or []):
            mat=assets[o['asset_id']]
            source=add(mat,'contain')
            width=round(o.get('w',.3)*w);height=round(o.get('h',.3)*h)
            if o.get('border_width'):notes.append('画中画边框未迁移，可使用兼容底片模式保留。')
            items.append(dict(kind='overlay',id=f'ov-{n}-{j}',name=mat['name'][:100],source=source,
                 start=max(pos,pos+round(fps*o.get('start',0))),end=min(end,pos+round(fps*o.get('end',s['frames']/fps))),
                 offset=round(fps*o.get('source_in',0)),opacity=o.get('opacity',1),
                 x=round(o.get('x',.05)*w+width/2),y=round(o.get('y',.05)*h+height/2),w=width,h=height,z=min(100,j+1)))
        pos=end
    if preserved:notes.append(f'{len(preserved)} 个含旧运镜、变速、遮挡或复杂颜色的镜头已单独保留为「原效果」媒体，其他镜头直接引用源文件。')
    notes.append('代理只影响预览，导出读取原始或保留效果的镜头。换镜后请核对独立的同期声。')
    return ls.finish(p,folder,task,None,items,spans,notes,files,library,True)

def first(p,folder,path):
    from .media_reuse61 import digest, layer_signatures
    path=Path(path)
    if not path.is_absolute() or not path.is_file():raise ValueError('请选择本机视频或图片')
    folder.mkdir(parents=True,exist_ok=True)
    fps=p['fps']
    before=reference(path)
    signature=digest(path)
    meta=media.probe(path) if path.suffix.lower() in media.VIDEO else None
    m,f=register(p['id'],folder,'take',path,fps,'contain',known=meta)
    f['reuse_hashes']=layer_signatures(folder,f,signature)
    resolve(before)
    frames=m['frames'] if meta else round(fps*5)
    items=[dict(kind='video',id='shot1',start=0,end=frames,source='take',name=path.name[:110])]
    lib={'take':m};refs={'take':f}
    if meta and meta['has_audio']:
        count=round(frames/fps*48000)
        dst=folder/'sync.wav'
        media.run(['ffmpeg','-v','error','-nostdin','-i',path,'-vn','-ac','2','-ar','48000',
                   '-af',f'aresample=48000,apad,atrim=end_sample={count}','-c:a','pcm_s24le',dst],timeout=3600)
        lib['sync']=dict(kind='audio',name='同期声',frames=frames,
                          url=f'/api/projects/{p["id"]}/layers/files/{folder.name}/sync')
        refs['sync']=dst.name
        items.append(dict(kind='fx',id='sound1',source='sync',start=0,end=frames,name='同期声'))
    return dict(width=p['width'],height=p['height'],fps=fps,frames=frames,media=lib,items=items,direct=True),refs,[
         '从本机素材直接起剪。独立时间线长度由首条素材确定。换镜不改动同期声。']

# Native timeline composition. The camera registry is the only authority for
# original media. A plan never exposes an absolute path, and it never silently
# discards a layer or a secondary grade.
_IDENTITY = [1, 0, 0, 0, 1, 0]
_RGB = [[1,0,0,0], [0,1,0,0], [0,0,1,0]]
_LINEAR = [list(range(256)) for _ in range(3)]
_PLAN_BYTES = 3 * 1024**2


def _inverse(m):
    """OpenCV warpAffine uses source->dest; texture sampling needs dest->source."""
    a,b,x,c,d,y = m
    det = a*d - b*c
    return [d/det, -b/det, (b*y-d*x)/det, -c/det, a/det, (c*x-a*y)/det]


def _rgb_matrix(m):
    # Switch both input and output BGR axes; a code-value bias of 255 is 1.
    return [[r[2],r[1],r[0],r[3]/255.] for r in reversed(m)]


def _flatten(r, fps):
    """Only flatten a full-length opaque v2 source with no extra processing."""
    if r.get('version') != 2:
        return r
    if set(r)-{'version','frames','width','height','fps','layers','grade'}:
        return None
    if len(r['layers']) != 1:
        return None
    n = r['frames']
    layer = r['layers'][0]
    if (type(n) is not int or not 1<=n<=54000 or layer.get('src') != 0 or
            layer.get('start',0) != 0 or layer.get('end',n) != n):
        return None
    head = dict(version=1,width=r['width'],height=r['height'],fps=r['fps'])
    if 'subrecipe' in layer:
        if set(layer)-{'start','end','src','subrecipe'}:
            return None
        single = layer['subrecipe'].copy()
        if any(single[k]!=v for k,v in head.items()):
            return None
    else:
        if set(layer)-{'start','end','src','ids','curves','matrices','color_matrix'}:
            return None
        matrices = layer.get('matrices',_IDENTITY)
        if not isinstance(matrices[0],list):
            matrices = [matrices]*n
        single = dict(**head, source_fps=fps, ids=layer['ids'],
                      matrices=matrices, curves=layer.get('curves',_LINEAR))
        if 'color_matrix' in layer:
            single['color_matrix']=layer['color_matrix']
    if len(single['ids']) != n:
        return None
    if 'grade' in r:
        # Two matrices separated by clipping cannot in general be fused.
        if 'color_matrix' in single:
            return None
        single['color_matrix'] = r['grade']
    return single


def _source_plan(spec, meta, fps, pid=None):
    from . import layer_rebuild, layer_origin, layer_color
    n = meta['frames']
    if (meta.get('kind') != 'video' or type(n) is not int or n<=0 or
            spec.get('extra') or spec.get('protected')):
        return None
    color = None
    if spec.get('color'):
        color = layer_color.normalize(spec['color'])
        if any('subject' in mask for mask in color['masks']):
            if not pid:return None
            from . import layer_live
            for m in color['masks']:
                a=m.get('subject')
                if a and (not a['url'].startswith(f'/api/projects/{pid}/') or abs(a['fps']-fps)>.002 or
                          (a['width'],a['height'])!=(meta['width'],meta['height'])):return None
            layer_live.bind(pid,spec,color)
    if spec['mode'] == 'direct':
        if spec.get('recipe') or spec.get('parts') or spec.get('in_frame',0) not in (0,None):
            return None
        rate = meta['fps']
        if n > 100000 or not 1<=rate<=240:
            return None
        ids = [int(i*rate/fps+1e-7) for i in range(n)]
        if ids[-1]>=meta.get('originFrames',ids[-1]+1):
            return None
        matrices,curves,matrix = [_IDENTITY]*n,_LINEAR,_RGB
    elif spec['mode']=='recipe' and spec.get('rebuilt'):
        recipe = _flatten(layer_rebuild.unpack(spec['recipe']),spec.get('fps'))
        if not recipe or recipe.get('rays') or recipe.get('blend'):
            return None
        if (layer_origin.validate(recipe) != n or
                recipe['width']!=meta['width'] or recipe['height']!=meta['height'] or
                abs(recipe['fps'][0]/recipe['fps'][1]-fps)>.001):
            return None
        ids,rate = recipe['ids'],recipe['source_fps']
        matrices = [_inverse(m) for m in recipe['matrices']]
        curves = recipe['curves'][::-1]
        matrix = _rgb_matrix(recipe.get('color_matrix',_RGB))
    else:
        return None
    return dict(width=meta['width'],height=meta['height'],sourceFps=rate,ids=ids,
                matrices=matrices,curves=curves,color_matrix=matrix,color=color)


def timeline_sources(pid):
    """Build lightweight frame recipes from one consistent project snapshot.

    No original is demuxed on workspace open. Full stream checks and byte
    offsets are requested only when the player reaches a candidate clip.
    """
    import json,re,zlib
    from . import layer_store, layer_camera as cam
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',pid):
        raise ValueError('项目编号无效')
    with core.connect() as db:
        db.execute('BEGIN')
        try:
            row = layer_store._read(db,pid)
            revision = layer_store._revision(db,pid)
        finally:
            db.rollback()
    if not row or row.get('base')!=revision:
        raise ValueError('请先准备当前版本的多轨工程')
    doc=row['doc']
    result=dict(version=doc['version'],clips={})
    # The catalog rejects an entire shared file if any reference is protected.
    # Incomplete recipes also fail closed rather than exposing a clean plate.
    invalid=(ValueError, TypeError, KeyError, IndexError, OverflowError, AttributeError, zlib.error)
    try:
        catalog=cam._catalog(pid,row)
    except invalid:
        return result
    remaining=_PLAN_BYTES-128
    from . import layer_stream,layer_rebuild,layer_artplane
    for cid,entry in catalog.items():
        rates={s['fps'] for _,i,s,_ in entry['entries'] if i==0 and s.get('fps')}
        for key,part,spec,_ in entry['entries']:
            if part!=0:
                continue
            try:
                art=None
                if spec.get('recipe') and spec.get('parts'):
                    r=layer_rebuild.unpack(spec['recipe'])
                    split=layer_artplane.split(spec,r) if r.get('version')==2 else None
                    if split and len(rates)==1:
                        base,art=split
                        spec=dict(spec,recipe=base,fps=next(iter(rates)))
                data=_source_plan(spec,doc['media'][key],doc['fps'],pid)
                if not data:
                    continue
                if art:
                    data['artUrl']=f'/api/projects/{pid}/layers/art/{key}/{doc["version"]}'
                    data['artKind']=art['kind']
                data.update(id=cid,indexUrl=f'/api/projects/{pid}/layers/native/{cid}/index')
                size=len(json.dumps({key:data},separators=(',',':'),allow_nan=False))
            except invalid+(OSError,):
                continue
            if size<=remaining:
                result['clips'][key]=data
                remaining-=size
    # A protected original never receives a camera URL. The local host
    # alone executes its screen recipe and streams the sanitized picture.
    try:
        for k,data in layer_stream.plans(pid,row):
            size=len(json.dumps({k:data},separators=(',',':'),allow_nan=False))
            if size<=remaining and k not in result['clips']:
                result['clips'][k]=data
                remaining-=size
    except invalid:
        pass
    return result


def _validate_stream(path,stamp,index):
    """Trimming assumes CFR frames, unrotated square pixels and SDR video."""
    import av,struct
    from . import layer_camera as cam
    pts=sorted(p[2] for p in index['packets'])
    if any(abs(t*index['fps']/1000000-n)>=.25 for n,t in enumerate(pts)):
        raise ValueError('时间戳偏离固定帧率')
    meta,_=cam._moov(path,stamp[0])
    for kind,payload in cam._boxes(meta):
        if kind!=b'trak':
            continue
        track=dict(cam._boxes(payload))
        if dict(cam._boxes(track[b'mdia']))[b'hdlr'][8:12]!=b'vide':
            continue
        h=track[b'tkhd']
        if struct.unpack_from('>9i',h,52 if h[0] else 40)!=(65536,0,0,0,65536,0,0,0,1073741824):
            raise ValueError('显示矩阵含旋转或缩放')
        break
    with av.open(str(path),options={'probesize':'1048576','analyzeduration':'250000'}) as c:
        v=c.streams.video[0]
        cc=v.codec_context
        if (v.sample_aspect_ratio not in (None,1) or cc.color_range!=1 or
                cc.color_trc!=1 or cc.color_primaries!=1 or cc.colorspace!=1):
            raise ValueError('原片需要额外色彩或像素转换')
    if cam._fingerprint(path)!=stamp:
        raise ValueError('相机原片已变更')


def timeline_index(pid,key):
    """Retain the camera index contract, including DTS order and original PTS."""
    import av,struct
    from . import layer_camera as cam
    item=cam._lookup(pid,key)
    try:
        meta=cam._index(item['path'],item['stamp'])
        _validate_stream(item['path'],item['stamp'],meta)
        return dict(item['public'],**meta,maps=cam._maps(item,meta))
    except (av.FFmpegError,ValueError,TypeError,KeyError,IndexError,AttributeError,
            OSError,ArithmeticError,struct.error):
        return dict(item['public'],supported=False,maps={},note='此原片使用已合成缓存')
