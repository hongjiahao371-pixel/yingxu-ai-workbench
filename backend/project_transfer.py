"""Verified portable snapshots and OTIO source handoff. Never overwrites a project."""
import copy,json,os,re,shutil,threading
from pathlib import Path
from . import core,production as pr
from . import media_reuse61 as reuse

SCHEMA='yingxu-portable-1'
DROP={'exports','versions','chat','notes','storyboard','sound_design_draft','reference_analysis','reference_profile','reference_deep','reference_audio','audio_semantics','progress','evaluation_trial'}

def transform(value,mapping):
    if isinstance(value,str):return mapping.get(value,value)
    if isinstance(value,list):return [transform(x,mapping) for x in value]
    if isinstance(value,dict):return {k:transform(v,mapping) for k,v in value.items()}
    return value

def strings(value):
    if isinstance(value,str):yield value
    elif isinstance(value,list):
        for x in value:yield from strings(x)
    elif isinstance(value,dict):
        for x in value.values():yield from strings(x)

def snapshot(p):
    q={k:copy.deepcopy(v) for k,v in p.items() if k not in DROP}
    q.update(exports=[],versions=[],chat=[],notes=[],roots=[],lut_folder='',reference='')
    return q

def manifest(p,task=None):
    q=snapshot(p);paths={}
    from . import narration_evidence_transfer as evidence
    reviews=evidence.capture(p)
    # Only absolute file paths in this project's frozen snapshot are considered.
    # No settings database, provider key, chat logs or directory recursion.
    def media_paths(value,key=''):
        if isinstance(value,dict):
            for k,v in value.items():yield from media_paths(v,k)
        elif isinstance(value,list):
            for v in value:yield from media_paths(v,key)
        elif isinstance(value,str) and key in ('path','source','narration','music','mix_path','lut','audio','thumbnail','frames','script_path'):yield value
    for value in media_paths(q):
        if len(value)>2000 or '\n' in value:continue
        try:
            path=Path(value)
            if path.is_absolute() and path.is_file():paths[value]=path
        except OSError:continue
    for row in reviews:paths[row['audio_source']]=Path(row['audio_source'])
    required=[a.get('path') for a in q['assets']]
    required += [q.get(k) for k in ('narration','music','mix_path')]
    from .graphic_templates import dependencies
    for a in q['assets']:
        if a.get('lut'):required.append(a['lut'])
        if a.get('kind')=='graphic':required+=dependencies(a.get('graphic_spec',{}))
    if q.get('production'):required += [d['path'] for d in q['production']['plan'].get('dependencies',[])]
    missing=[v for v in required if v and not Path(v).is_file()]
    if missing:raise ValueError('以下工程依赖缺失，先重新连接：'+str(missing[:8]))
    files=[]
    for i,(value,path) in enumerate(paths.items()):
        if task:task.check();task.update(5+50*i/max(1,len(paths)),'核对工程依赖 '+path.name)
        before=pr.stamp(path);sha=pr.sha(path)
        if before!=pr.stamp(path):raise ValueError('打包期间素材变化：'+path.name)
        files.append({'source':value,'name':path.name,'size':path.stat().st_size,'sha256':sha,'fingerprint':core.fingerprint(path),'relative':'media/'+sha+path.suffix.lower()})
    return {'schema':SCHEMA,'created':core.now(),'source_revision':p['revision'],'project':q,'files':files,'source_reviews':reviews}

_package_lock = threading.Lock()


def _matching_package(root, data, files, task):
    """Only an intact portable copy qualifies. No fallback to live originals."""
    for folder in root.iterdir():
        task.check()
        if not re.fullmatch(r'[0-9a-f]{16}',folder.name):
            continue
        try:
            if not folder.is_dir() or reuse._redirect(folder):
                continue
            manifest_path=folder/'project.yingxu.json'
            if reuse._redirect(manifest_path) or manifest_path.stat().st_size>100*1024**2:
                continue
            candidate=json.loads(manifest_path.read_text('utf8'))
            if not isinstance(candidate,dict) or candidate!={**data,'created':candidate.get('created')}:
                continue
            if not (folder/'说明.txt').is_file():
                continue
            if data['includes_media']:
                if files and reuse._redirect(folder/'media'):
                    continue
                for f in files:
                    task.check()
                    path=folder/f['relative']
                    if (reuse._redirect(path) or not path.is_file() or path.stat().st_size!=f['size']
                            or reuse.digest(path)!=f['sha256']):
                        break
                else:
                    return folder
            else:
                return folder
        except (OSError,ValueError,RecursionError):
            continue


def package(pid,task,revision,include_media=True):
    p=core.get_project(pid)
    if p['revision']!=revision:raise ValueError('工程版本已变化')
    data=manifest(p,task)
    data['includes_media']=include_media
    root=core.project_dir(pid)/'packages'
    root.mkdir(exist_ok=True)
    if reuse._redirect(root):raise ValueError('工程包目录不能是重定向路径')
    files=list({f['relative']:f for f in data['files']}.values())
    logical=sum(f['size'] for f in data['files'])
    unique=sum(f['size'] for f in files)

    def check_current():
        task.check()
        if core.get_project(pid)['revision']!=revision:raise ValueError('打包期间工程版本变化，未完成打包')
        if any(core.fingerprint(f['source'])!=f['fingerprint'] for f in data['files']):
            raise ValueError('打包期间素材变化，未完成打包')

    def result(folder, reused):
        written=0 if reused or not include_media else unique
        return {'folder':str(folder),'files':len(data['files']),'bytes':logical,'includes_media':include_media,
                'revision':revision,'reused':reused,'unique_files':len(files),'written_bytes':written,
                'reused_bytes':logical-written if include_media else 0}

    with _package_lock:
        prior=_matching_package(root,data,files,task)
        if prior:
            check_current()
            return result(prior,True)
        # Publish once the whole transaction succeeds. A cancelled job leaves
        # neither a partial package nor a duplicate of the media already read.
        with reuse.staging(root,'生成迁移包') as td:
            draft=Path(td)/'package'
            draft.mkdir()
            if include_media:
                (draft/'media').mkdir()
                for i,f in enumerate(files):
                    task.check()
                    dst=draft/f['relative']
                    shutil.copy2(f['source'],dst)
                    if reuse.digest(dst)!=f['sha256']:raise ValueError('素材复制校验失败')
                    task.update(55+40*(i+1)/len(files),'整理可迁移工程')
            core.write_json(draft/'project.yingxu.json',data)
            (draft/'说明.txt').write_text('在工作台「工程与验收」填写本目录并检查迁移。只在副本导入，不覆盖原工程。\n完整包可整体移动，仅清单包需指定新的素材搜索目录，按 SHA-256 校验。\n复查记录和导出不自动视为已通过。\n',encoding='utf8')
            check_current()
            folder=root/core.uid()
            if os.path.lexists(folder):raise FileExistsError(folder)
            draft.rename(folder)
            return result(folder,False)

def read_package(folder):
    root=Path(folder).resolve();path=root/'project.yingxu.json'
    if not path.is_file() or path.stat().st_size>100*1024**2:raise ValueError('迁移清单不存在或过大')
    data=json.loads(path.read_text('utf8'))
    if data.get('schema')!=SCHEMA or not isinstance(data.get('project'),dict) or not isinstance(data.get('files'),list) or len(data['files'])>20000:raise ValueError('不是有效的映序工程包')
    for f in data['files']:
        if not re.fullmatch('[0-9a-f]{64}',f.get('sha256','')) or type(f.get('size')) is not int or f['size']<0:raise ValueError('依赖摘要无效')
        target=(root/f['relative']).resolve()
        if not target.is_relative_to(root) or target==root:raise ValueError('工程包包含越界路径')
    return root,data

def resolve(data,root,roots):
    if len(roots)>10:raise ValueError('最多搜索十个素材目录')
    index={};wanted={f['size'] for f in data['files']}
    # Walk only explicitly supplied roots. Size filtering happens before hashing.
    for entry in roots:
        base=Path(entry)
        if not base.is_absolute() or not base.is_dir():raise ValueError('素材搜索目录不存在或不是完整路径')
        for folder,dirs,files in os.walk(base,followlinks=False):
            dirs[:]=[d for d in dirs if not Path(folder,d).is_symlink()]
            for name in files:
                path=Path(folder,name)
                try:
                    size=path.stat().st_size
                    if size in wanted:index.setdefault(size,[]).append(path)
                except OSError:continue
    rows=[];mapping={};hashes={}
    for f in data['files']:
        choices=[root/f['relative'],Path(f['source']),*index.get(f['size'],[])]
        found=[]
        for path in choices:
            try:
                if not path.is_file() or path.stat().st_size!=f['size']:continue
                key=str(path.resolve());sha=hashes.setdefault(key,pr.sha(path)) if key not in hashes else hashes[key]
                if sha==f['sha256']:found.append(key)
            except OSError:continue
        found=list(dict.fromkeys(found))
        if found:mapping[f['source']]=found[0]
        rows.append({'name':f['name'],'status':'verified' if found else 'missing','path':found[0] if found else None,'identical_copies':len(found)})
    return rows,mapping

def rebound(data,mapping):
    # Only hash-verified byte-identical files may refresh location fingerprints.
    replacements=dict(mapping)
    for f in data['files']:
        replacements[f['fingerprint']]=core.fingerprint(mapping[f['source']])
    q=transform(data['project'],replacements)
    from .editor_audio import recipe,binding
    original=recipe(data['project'])
    if original and original.get('binding')==binding(data['project']):
        # Paths are refreshed only after the package verified byte-identical media.
        recipe(q)['binding']=binding(q)
    from . import narration,sound_design as sd
    if q.get('voice_compilation'):
        c=q['voice_compilation'];c.update(takes_signature=narration.digest(q.get('voice_takes',[])),listening_signature=narration.digest(q.get('listening',[])))
    if q.get('sound_design'):
        d=q['sound_design'];d.update(timeline_signature=sd.timeline_signature(q),listening_signature=sd._h(q.get('listening',[])))
        # Preserve authored cues, but do not invent transferred reference evidence.
        d['reference_required']=False;d['reference_signature']=''
        for c in d['cues']:c['evidence_segments']=[]
        d['plan_id']=sd._h({k:v for k,v in d.items() if k!='plan_id'})
    if q.get('production'):
        from .production_build import mix_basis
        state=q['production'];m=state['plan']
        for d in m.get('dependencies',[]):d.update(pr.stamp(d['path']))
        state.update(plan_digest=pr.digest(m),project_basis=pr.basis(q))
        if state.get('origin')=='workbench':state['mix_basis']=mix_basis(q)
    return q

def materialize_graphics(q):
    """Rebase frozen image paths inside graphic JSON, without altering the archive."""
    replacements={}
    for a in q['assets']:
        if a.get('kind')!='graphic':continue
        if not re.fullmatch('[a-zA-Z0-9_-]{1,64}',a.get('id','')):raise ValueError('图形素材编号无效')
        old=a['path'];target=core.project_dir(q['id'])/'graphics'/a['id']/'spec.json'
        core.write_json(target,a['graphic_spec']);replacements[old]=str(target)
        replacements[core.fingerprint(old)]=core.fingerprint(target)
    if replacements:
        q=transform(q,replacements)
        if q.get('production'):
            from .production_build import mix_basis
            state=q['production'];m=state['plan']
            for d in m['dependencies']:
                d.update(pr.stamp(d['path']))
                if d.get('sha256'):d['sha256']=pr.sha(d['path'])
            state.update(plan_digest=pr.digest(m),project_basis=pr.basis(q))
            if state.get('origin')=='workbench':state['mix_basis']=mix_basis(q)
    return q

def import_package(args):
    root,data=read_package(args['folder']);rows,mapping=resolve(data,root,args.get('search_roots',[]))
    ready=all(r['status']=='verified' for r in rows)
    from . import narration_evidence_transfer as evidence
    q=None;prepared=[];evidence_error=None
    if ready:
        q=rebound(data,mapping);q.update(id=core.uid(),name=data['project']['name']+' · 迁移副本',revision=0,versions=[],exports=[],created=core.now())
        try:prepared=evidence.prepare(data,q,mapping)
        except (ValueError,KeyError,TypeError,OSError) as exc:evidence_error=str(exc);ready=False
    result={'can_import':ready,'files':rows,'name':data['project'].get('name'),'source_revision':data['source_revision'],
            'source_review_count':len(prepared),'source_review_error':evidence_error}
    if args.get('dry_run',True):return dict(result,dry_run=True)
    if not ready:raise ValueError(evidence_error or '尚有缺失或内容不一致的素材；不会仅按同名文件替换')
    q['migration']={'source_revision':data['source_revision'],'created':core.now(),'manifest':str(root/'project.yingxu.json'),'verified_files':len(rows)}
    q=materialize_graphics(q);q=evidence.materialize(q,prepared)
    if q.get('production'):pr.validate(q['production']['plan'],q)
    core.save_project(q);return dict(result,project_id=q['id'])

def handoff(pid,task,revision,target='otio',mode='source',audio_layout='mix'):
    from .editor_interchange import export_project
    return export_project(pid,task,revision,target,mode,audio_layout)

def source_handoff(pid,task,revision):
    import opentimelineio as otio
    p=core.get_project(pid)
    if p['revision']!=revision:raise ValueError('工程版本已变化')
    if not p['scenes']:raise ValueError('请先编排镜头')
    if p.get('suspended_sound_design'):raise ValueError('声音方案仍在暂存，请先恢复或明确替换')
    if p.get('production'):
        state=pr.status(p,True)
        if not state['ready']:raise ValueError('精剪依赖已变化：'+'；'.join(state['issues']))
    folder=core.project_dir(pid)/'handoffs'/core.uid();folder.mkdir(parents=True)
    fps=p['fps'];rt=otio.opentime.RationalTime;tr=otio.opentime.TimeRange
    timeline=otio.schema.Timeline(name=p['name']);track=otio.schema.Track(name='原片剪点 · 效果见映序工程',kind=otio.schema.TrackKind.Video)
    assets={a['id']:a for a in p['assets']}
    for s in p['scenes']:
        task.check();a=assets[s['asset_id']];path=a.get('path')
        ref=otio.schema.ExternalReference(target_url=Path(path).resolve().as_uri()) if a['kind']!='graphic' and path and Path(path).is_file() else otio.schema.MissingReference()
        clip=otio.schema.Clip(name=a.get('name',s['id']),media_reference=ref,source_range=tr(rt(round(s['source_in']*fps),fps),rt(s['frames'],fps)))
        clip.metadata['yingxu']={'scene_id':s['id'],'labels':s.get('labels',[]),'grade':s.get('finishing_grade',{}),'note':'仅原片剪点；标识、调色、增稳和示意动画需要在映序渲染或目标软件重建。'};track.append(clip)
    timeline.tracks.append(track)
    # Never hand off raw narration as though it were the edited soundtrack.
    # Reuse the verified production mix, or run the same mixer as the renderer.
    if p.get('production'):
        source=Path(p['production']['plan']['audio']);audio=folder/('mix'+source.suffix)
        shutil.copy2(source,audio)
        if pr.sha(source)!=pr.sha(audio):raise ValueError('交接混音复制校验失败')
    else:
        from .render import audio_mix
        audio=audio_mix(p,task,folder)
    from .media import probe
    length=sum(s['frames'] for s in p['scenes'])
    if probe(audio)['duration']+1/fps<length/fps:raise ValueError('交接混音长度不足')
    at=otio.schema.Track(name='完整混音（已按剪点处理）',kind=otio.schema.TrackKind.Audio)
    at.append(otio.schema.Clip(name=at.name,media_reference=otio.schema.ExternalReference(target_url=audio.resolve().as_uri()),source_range=tr(rt(0,fps),rt(length,fps))));timeline.tracks.append(at)
    task.check()
    if core.get_project(pid)['revision']!=revision:raise ValueError('交接期间工程版本已变化，请重新导出')
    path=folder/'timeline.otio';otio.adapters.write_to_file(timeline,str(path));check=otio.adapters.read_from_file(str(path))
    if len(list(check.find_clips()))!=len(list(timeline.find_clips())):raise ValueError('OTIO 回读验证失败')
    core.write_json(folder/'source-map.json',snapshot(p))
    (folder/'说明.txt').write_text('OTIO 包含原素材剪点和已按剪点处理的完整混音；混音保存在此目录。\n复杂效果没有转换为其他软件的原生效果，代码图形以占位片段保留时长。\n画面路径引用原文件，迁移请配合工程包。尚未在第三方剪辑软件逐个验证兼容性。\n',encoding='utf8')
    return {'folder':str(folder),'path':str(path),'video_clips':len(track),'roundtrip_verified':True,'scope':'原片剪点与整轨声音交接；不含可编辑的原生效果转换'}
