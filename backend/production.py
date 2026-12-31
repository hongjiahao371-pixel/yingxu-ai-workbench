"""Executable, declarative finishing plans. Imported Python is never executed.

The earclip-v3 adapter captures one reviewed production; it is not an automatic
grading preset for unrelated cameras/projects. Native plans use the same engine.
"""
from __future__ import annotations
import copy, hashlib, json, math
from pathlib import Path
from . import core, media, caption_layout

ENGINE = 'review-finishing-v1'
KINDS = {'footage','listening','test_intro'}
GROUPS = {'music','bass','vocal','dolby','outdoor','call','leak','recording'}

def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False).encode()).hexdigest()

def sha(path):
    with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def stamp(path):
    p=Path(path).resolve()
    if not p.is_file():raise ValueError('制作依赖不可访问：'+str(p))
    s=p.stat();return {'path':str(p),'size':s.st_size,'mtime_ns':s.st_mtime_ns}

def number(v,lo,hi,name):
    if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or not lo<=v<=hi:
        raise ValueError(name+' 超出允许范围')
    return v

def integer(v,lo,hi,name):
    number(v,lo,hi,name)
    if not isinstance(v,int):raise ValueError(name+' 必须是整数')
    return v

def caption_span(c,fps=30):
    """Half-open visible-frame range; tolerate only floating point roundoff.

    A subtitle beginning between frames first appears on the next frame.
    Computing both endpoints once avoids double-drawing adjacent captions.
    """
    return tuple(math.ceil(c[k]*fps-1e-7) for k in ('start','end'))

def label(l):
    if l is None:return
    if not isinstance(l,dict) or set(l)-{'primary','secondary','x','y','on_light','style'}:raise ValueError('标识字段无效')
    for k in ('primary','secondary'):
        if not isinstance(l.get(k),str) or len(l[k])>100:raise ValueError('标识文字无效')
    number(l.get('x'),80,1840,'标识水平位置');number(l.get('y'),30,850,'标识垂直位置')
    if type(l.get('on_light')) is not bool or l.get('style') not in ('fade','reveal'):raise ValueError('标识样式无效')

def grade(g):
    if not isinstance(g,dict):raise ValueError('缺少调色参数')
    if g.get('profile') not in ('dlog2','test','standard','neutral'):raise ValueError('还原方式无效')
    if not isinstance(g.get('rgb_gains'),list) or len(g['rgb_gains'])!=3:raise ValueError('白平衡参数无效')
    for v in g['rgb_gains']:number(v,.5,2,'白平衡')
    number(g.get('midtone_delta'),-.2,.2,'中间调');number(g.get('saturation'),0,2,'饱和度')
    if g.get('stabilization') not in ('none','vidstab','subpixel'):raise ValueError('增稳方式无效')
    if 'brightness' in g:number(g['brightness'],-.2,.2,'亮度')
    if 'denoise' in g and type(g['denoise']) is not bool:raise ValueError('降噪选项无效')

def validate(m,project=None):
    if m.get('engine')!=ENGINE or (m.get('width'),m.get('height'),m.get('fps'))!=(1920,1080,30):
        raise ValueError('当前精剪引擎仅接受 1920×1080 / 30 fps 的 review-finishing-v1 制作计划')
    assets=m.get('assets',{});scenes=m.get('scenes',[])
    if not assets or not 1<=len(scenes)<=5000:raise ValueError('制作计划缺少素材或镜头')
    total=integer(m.get('total_frames'),1,108000,'总帧数');pos=0
    integer(m.get('caption_size',42),18,120 if caption_layout.fixed(m) else 100,'字幕字号')
    if m.get('caption_style') is not None:
        errors=caption_layout.style_issues(m['caption_style'])
        if errors:raise ValueError(errors[0]['text'])
    allowed={str(Path(a['path']).resolve()).casefold() for a in project['assets']} if project else None
    for key,a in assets.items():
        if not isinstance(key,str) or a.get('id')!=key:raise ValueError('素材编号不一致')
        if allowed is not None and str(Path(a['path']).resolve()).casefold() not in allowed:raise ValueError('制作计划引用了未导入当前项目的素材')
        number(a.get('duration'),0,86400,'素材时长');grade(a.get('grade'))
        if a.get('kind','video') not in ('video','image','graphic'):raise ValueError('制作素材类型无效')
        if a.get('kind') in ('image','graphic') and a['grade']['stabilization']!='none':raise ValueError('静态图与示意画面不使用增稳')
        if a.get('kind')=='graphic':
            from .generated_graphics import validate as validate_graphic,VERSION
            validate_graphic(a.get('graphic_spec'))
            if a.get('graphic_version')!=VERSION:raise ValueError('示意动画版本不兼容')
            if abs(a['duration']-a['graphic_spec']['frames']/30)>.0001:raise ValueError('示意动画时长与源资料不一致，请重新创建素材')
            g=a['grade']
            if g['profile']!='neutral' or g['rgb_gains']!=[1,1,1] or g['midtone_delta'] or g['saturation']!=1 or g.get('brightness',0) or g.get('denoise') or a.get('lut'):raise ValueError('示意动画使用自身配色，不能叠加实拍调色')
    for i,s in enumerate(scenes):
        if s.get('index')!=i or s.get('start_frame')!=pos:raise ValueError('镜头编号或连续帧范围不一致')
        end=integer(s.get('end_frame'),pos+1,total,'镜头结束帧');a=assets.get(s.get('asset'))
        if not a or s.get('kind') not in KINDS:raise ValueError('不支持的素材或镜头类型')
        start=number(s.get('source_in'),0,a['duration'],'素材入点')
        if a.get('kind')=='image':
            if start!=0:raise ValueError('静态图入点必须为 0')
        elif start+(end-pos)/30>a['duration']+.04:raise ValueError(f'镜头 {i} 超出原素材')
        if abs(s.get('start',-1)-pos/30)>.0001 or abs(s.get('end',-1)-end/30)>.0001:raise ValueError('秒数与帧数不一致')
        label(s.get('label'))
        if s.get('fit','stretch') not in ('stretch','contain'):raise ValueError('画面适配方式无效')
        if 'editorial_labels' in s:
            from .editorial import label_issues
            issues=label_issues({'width':1920,'height':1080,'fps':30,'editing_profile':'tech-review-v1','scenes':[{'id':str(i),'frames':end-pos,'labels':s['editorial_labels'],'title':s.get('editorial_title','')}]})
            if issues:raise ValueError(issues[0]['text'])
        if s.get('crop'):
            if a.get('kind')=='graphic':raise ValueError('示意动画不能裁切；请调整其布局参数')
            c=s['crop']
            if len(c)!=4:raise ValueError('裁切参数无效')
            for v in c:integer(v,0,16384,'裁切参数')
            if c[0]<2 or c[1]<2 or c[0]+c[2]>a['width'] or c[1]+c[3]>a['height']:raise ValueError('裁切超出原画面')
        if s['kind']!='footage':
            if s.get('group') not in GROUPS or not isinstance(s.get('title'),str):raise ValueError('试听标题或分组无效')
            if s['kind']=='listening' and (end-pos!=300 or not isinstance(s.get('product'),str)):raise ValueError('每款试听必须为完整 10 秒')
        pos=end
    if pos!=total:raise ValueError('制作计划总帧数不一致')
    seen=set();gids=set()
    for g in m.get('continuity_groups',[]):
        gid=integer(g['id'],len(scenes),1000000,'连续镜头编号')
        if gid in gids:raise ValueError('连续镜头编号重复')
        gids.add(gid);ids=g['scenes']
        if len(ids)<2 or ids!=list(range(ids[0],ids[-1]+1)) or ids[-1]>=len(scenes):raise ValueError('连续镜头必须相邻')
        first=scenes[ids[0]];last=scenes[ids[-1]]
        if (g['start_frame'],g['end_frame'],g['asset'])!=(first['start_frame'],last['end_frame'],first['asset']) or abs(g['source_in']-first['source_in'])>.0001:raise ValueError('连续镜头范围不一致')
        for i in ids:
            if i in seen:raise ValueError('连续镜头重复归组')
            seen.add(i);s=scenes[i];offset=s['start_frame']-first['start_frame']
            if s.get('base_group')!=gid or s.get('base_start_frame')!=offset or s['asset']!=first['asset'] or s.get('crop')!=first.get('crop') or abs(s['source_in']-g['source_in']-offset/30)>.002:raise ValueError('连续镜头的共享增稳偏移不一致')
    if any(i not in seen and ('base_group' in s or s.get('base_start_frame',0)!=0) for i,s in enumerate(scenes)):raise ValueError('镜头引用了不存在的连续增稳组')
    from .production_privacy import validate as validate_privacy
    for s in scenes:validate_privacy(m,s)
    caption_ranges=[]
    for c in m.get('captions',[]):
        number(c['start'],0,total/30,'字幕入点');number(c['end'],c['start']+.001,total/30+.04,'字幕出点')
        if not isinstance(c['text'],str) or len(c['text'])>200:raise ValueError('字幕无效')
        lo,hi=caption_span(c)
        if not 0<=lo<hi<=total:raise ValueError('字幕必须覆盖有效的视频帧')
        caption_ranges.append((lo,hi))
    if caption_layout.fixed(m):
        errors=caption_layout.project_issues(m,m.get('captions',[]))
        if errors:raise ValueError(errors[0]['text'])
    previous_end=0
    for lo,hi in sorted(caption_ranges):
        if lo<previous_end:raise ValueError('字幕在同一视频帧重叠')
        previous_end=hi
    for lo,hi in m.get('caption_suppression',[]):
        number(lo,0,total/30,'字幕隐藏入点');number(hi,lo+.001,total/30+.001,'字幕隐藏出点')
    return m

def basis(p):
    # Generic edits must never be silently ignored by the finishing engine.
    keys=('scenes','captions','assets','fps','width','height','audio_mode','mix_path','narration','music','music_db','sfx_db','auto_sfx','audio_ranges','voice_duration','voice_takes','listening','caption_suppression','caption_size','editing_profile')
    # Omit the new key for legacy plans to preserve their stored signatures.
    if caption_layout.fixed(p):keys+=('caption_style',)
    return digest({k:p.get(k) for k in keys})

def dependency_check(m):
    problems=[]
    for d in m['dependencies']:
        try:
            if stamp(d['path'])!={k:d[k] for k in ('path','size','mtime_ns')}:problems.append('制作依赖已变化：'+d['path'])
            elif d.get('sha256') and sha(d['path'])!=d['sha256']:problems.append('制作依赖校验失败：'+d['path'])
        except (OSError,ValueError):problems.append('制作依赖不可访问：'+d['path'])
    return problems

def status(p,dependencies=False):
    state=p.get('production')
    if not state:return {'attached':False,'render_engine':'通用剪辑引擎'}
    issues=[]
    if basis(p)!=state['project_basis']:issues.append('项目时间线、素材或声音已变更，请重新接入制作计划；不能静默使用旧效果')
    if digest(state['plan'])!=state['plan_digest']:issues.append('制作计划校验失败')
    if dependencies:issues+=dependency_check(state['plan'])
    if any(s.get('redactions') for s in state['plan']['scenes']):
        try:validate(state['plan'],p)
        except (ValueError,OSError) as e:issues.append(str(e))
    if state.get('origin')=='workbench':
        from .production_build import mix_basis
        if state.get('mix_basis')!=mix_basis(p):issues.append('声音设计已变化，请返回编辑并重新准备精剪')
    m=state['plan']
    return {'attached':True,'ready':not issues,'engine':ENGINE,'origin':state.get('origin','imported'),'revision':p['revision'],'issues':issues,'scenes':len(m['scenes']),'continuous_groups':len(m.get('continuity_groups',[])),'duration':m['total_frames']/30,'listening':sum(s['kind']=='listening' for s in m['scenes']),'audio':'锁定本次 AAC 混音，完整导出逐包复制','source':state['source'],'limits':['制作计划不替代口播审听和审美验收','实拍、固定双行标识与试听画面；新片仍需编排和校准']}

def source_asset(p,production_id):
    asset=((p.get('production') or {}).get('plan') or {}).get('assets',{}).get(production_id)
    if not asset:return None
    path=str(Path(asset['path']).resolve()).casefold()
    return next((a for a in p.get('assets',[]) if str(Path(a['path']).resolve()).casefold()==path),None)


def read(args):
    p=core.get_project(args['project_id']);s=status(p,True)
    if not s['attached'] or args.get('section','summary')=='summary':return s
    m=p['production']['plan'];section=args['section'];rows=list(m['assets'].values()) if section=='assets' else m[section]
    lo=args.get('offset',0);hi=lo+args.get('limit',30);items=copy.deepcopy(rows[lo:hi])
    if section in ('assets','scenes'):
        for row in items:
            original=source_asset(p,row['id'] if section=='assets' else row['asset'])
            row['source_asset_id']=original['id'] if original else None
            row['source_asset_name']=original.get('name','') if original else ''
    return {'revision':p['revision'],'total':len(rows),'items':items,'next_offset':hi if hi<len(rows) else None,
            **({'id_usage':'grade 使用制作素材 id；inspect_frame 和 progress_record 使用 source_asset_id。源片抽帧不含调色和标识；检查渲染请用 export_id。'} if section in ('assets','scenes') else {})}

def legacy_plan(folder,p):
    timeline=json.loads((folder/'timeline.json').read_text('utf8'));params=json.loads((folder/'grade_params.json').read_text('utf8'))
    used={s['asset'] for s in timeline['scenes']};assets={}
    for key in used:
        a=timeline['assets'][key];v=next((x for x in a.get('streams',[]) if x['codec_type']=='video'),{})
        aid=int(key[1:]);gp=params[key]
        assets[key]={'id':key,'path':str(Path(a['path']).resolve()),'duration':a['duration'],'width':v.get('width',a.get('width',3840)),'height':v.get('height',a.get('height',2160)),
            'grade':{**{k:gp[k] for k in ('rgb_gains','midtone_delta','saturation')},'profile':'dlog2' if a['folder']=='大疆Pocket4 Pro素材' else 'test' if a['folder']=='云试听时的视频&音频素材' else 'standard',
            'stabilization':'subpixel' if aid in [33,52,59,60,79,84,85,92,102] else 'none' if aid in [54,56,67,71,72,73,101] else 'vidstab'}}
    m={k:timeline[k] for k in ('width','height','fps','total_frames','scenes','captions','continuity_groups')}
    m.update(engine=ENGINE,assets=assets,audio=str(folder/'locked_audio.m4a'),lut=str(folder/'dlog2.cube'),credit='Music: Funkorama, Cipher, Chill Wave by Kevin MacLeod (incompetech.com), CC BY 4.0. Edited and mixed. SFX: Kenney, CC0.')
    return validate(m,p)

def attach(args):
    pid=args['project_id'];folder=Path(args['folder']).resolve()
    with core.TASK_LOCK,core.LOCK:
        core.ensure_idle(pid);p=core.get_project(pid)
        if p['revision']!=args['expected_revision']:raise ValueError('工程版本冲突，请重新读取')
        native=folder/'production.json'
        m=json.loads(native.read_text('utf8')) if native.is_file() else legacy_plan(folder,p)
        if caption_layout.fixed(p) and m.get('caption_style')!=p['caption_style']:
            raise ValueError('固定字幕设置与导入的制作计划不一致，请用当前设置重新准备精剪')
        validate(m,p)
        paths={str(Path(a['path']).resolve()) for a in m['assets'].values()}
        m['dependencies']=[stamp(x) for x in sorted(paths)]
        for path in sorted({m['audio'],*([m['lut']] if m.get('lut') else []),*(a['lut'] for a in m['assets'].values() if a.get('lut'))}):
            d=stamp(path);d['sha256']=sha(path);m['dependencies'].append(d)
        from . import production_graphics as gfx
        fonts=[gfx.FONT,gfx.REG,'C:/Windows/Fonts/arial.ttf','C:/Windows/Fonts/arialbd.ttf']
        if caption_layout.fixed(m):
            from .caption_fixed import Settings
            path=Settings.from_project(m).face.path
            if path not in fonts:fonts.append(path)
        for font in fonts:
            d=stamp(font);d['sha256']=sha(font);m['dependencies'].append(d)
        audio=media.probe(m['audio'])
        if audio['codec']!='aac' or not audio['has_audio'] or audio['width'] or abs(audio['duration']-m['total_frames']/30)>.08:raise ValueError('已确认声音必须是与时间线等长的 AAC 音轨')
        # Existing scene order and source windows must match, not just their count.
        if len(p['scenes'])!=len(m['scenes']) or (p['width'],p['height'],p['fps'])!=(1920,1080,30) or p['captions']!=m['captions']:raise ValueError('请先导入同一版时间线与字幕，再接入制作计划')
        assets={a['id']:a for a in p['assets']}
        for old,new in zip(p['scenes'],m['scenes']):
            if str(Path(assets[old['asset_id']]['path']).resolve()).casefold()!=str(Path(m['assets'][new['asset']]['path']).resolve()).casefold() or old['frames']!=new['end_frame']-new['start_frame'] or abs(old['source_in']-new['source_in'])>.002:raise ValueError('工作台镜头与制作计划不一致')
            new['scene_id']=old['id']
        m.pop('reused_bases',None)
        if args.get('reuse_bases'):
            from .production_render import sources,base_key,verify_clip
            reused={}
            for idx,row in sources(m).items():
                path=folder/'bases'/f'{idx:03}.mp4'
                if not path.is_file():continue
                verify_clip(path,row['end_frame']-row['start_frame'])
                reused[str(idx)]={**stamp(path),'sha256':sha(path),'key':base_key(m,row)}
            m['reused_bases']=reused
        summary={'can_apply':True,'scenes':len(m['scenes']),'continuous_groups':len(m.get('continuity_groups',[])),'duration':m['total_frames']/30,'imported_python_executed':False}
        if args.get('dry_run'):return {**summary,'dry_run':True,'revision':p['revision']}
        q=copy.deepcopy(p);q['production']={'source':str(folder),'plan':m,'plan_digest':digest(m),'project_basis':basis(p),'attached_at':core.now()}
        core.commit_change(p,q,'接入可执行精剪制作计划');core.event(pid,'精剪计划已接入：逐镜头调色、连续增稳、固定标识和已确认声音')
        return {**summary,'revision':q['revision'],'version_id':q['versions'][-1]['id']}

def edit(args):
    pid=args['project_id']
    with core.TASK_LOCK,core.LOCK:
        core.ensure_idle(pid);p=core.get_project(pid)
        if p['revision']!=args['expected_revision']:raise ValueError('工程版本冲突，请重新读取')
        s=status(p,True)
        clearing=all(op['kind']=='redactions' and op['value']==[] for op in args['changes'])
        if not s.get('ready') and not (clearing and s.get('attached') and all(x.startswith('遮挡参考画面已变化') for x in s['issues'])):raise ValueError('制作计划不可编辑：'+'；'.join(s.get('issues',['尚未接入'])))
        q=copy.deepcopy(p);m=q['production']['plan'];changes=[]
        if q['production'].get('origin')=='workbench' and any(op['kind'] in ('label','labels','redactions') for op in args['changes']):
            from .sound_design import sound_scenes
            q['audio_scene_basis']=copy.deepcopy(sound_scenes(p))
        for op in args['changes']:
            if op['kind'] in ('label','labels','test_title','redactions') and any(s['id']==op['id'] and s.get('locked') for s in q['scenes']):raise ValueError('不能修改已锁定镜头')
            if op['kind']=='labels':
                target=next((x for x in m['scenes'] if x['scene_id']==op['id']),None)
                if q['production'].get('origin')!='workbench' or not target or target['kind']!='footage':raise ValueError('多组标识编辑仅支持工作台准备的实拍镜头')
                target.pop('label',None);target['editorial_labels']=copy.deepcopy(op['value']);target['editorial_title']=''
                scene=next(x for x in q['scenes'] if x['id']==op['id']);scene['labels']=copy.deepcopy(op['value']);scene['title']=''
            elif op['kind']=='label':
                target=next((x for x in m['scenes'] if x['scene_id']==op['id']),None)
                if not target or target['kind']!='footage':raise ValueError('请选择实拍镜头；试听标题使用 test_title')
                label(op['value']);target['label']=op['value'];scene=next(x for x in q['scenes'] if x['id']==op['id'])
                target.pop('editorial_labels',None);target.pop('editorial_title',None)
                l=op['value'];scene['labels']=[] if l is None else [dict(primary=l['primary'],secondary=l['secondary'],x=l['x']/1920,y=l['y']/1080,on_light=l['on_light'],emphasis=True,start=0,end=scene['frames']/30)]
            elif op['kind']=='grade':
                if op['id'] not in m['assets']:raise ValueError('制作素材编号不存在')
                locked={s['id'] for s in q['scenes'] if s.get('locked')}
                if any(s['scene_id'] in locked and s['asset']==op['id'] for s in m['scenes']):raise ValueError('此素材用于已锁定镜头，不能修改其调色')
                grade(op['value'])
                if q['production'].get('origin')=='workbench' and op['value']['profile']!='neutral':raise ValueError('新片应使用 neutral 与已选 LUT，不能盲套旧项目调色')
                m['assets'][op['id']]['grade']=op['value']
            elif op['kind']=='redactions':
                from .production_privacy import from_reference
                target=next((x for x in m['scenes'] if x['scene_id']==op['id']),None)
                if not target:raise ValueError('遮挡镜头不存在')
                value=from_reference(p,m,target,op['value']);scene=next(x for x in q['scenes'] if x['id']==op['id'])
                for row in (target,scene):
                    if value:row['redactions']=copy.deepcopy(value)
                    else:row.pop('redactions',None)
            elif op['kind']=='test_title':
                target=next((x for x in m['scenes'] if x['scene_id']==op['id']),None)
                if not target or target['kind'] not in ('listening','test_intro') or not isinstance(op['value'],str) or len(op['value'])>100:raise ValueError('试听标题无效')
                target['title']=op['value']
            else:raise ValueError('不支持的制作修改')
            changes.append({'kind':op['kind'],'id':op['id']})
        validate(m,q)
        from .visual_editor import guard
        guard(p,q)
        if args.get('dry_run'):return {'dry_run':True,'can_apply':True,'changes':changes,'revision':p['revision']}
        q['production']['plan_digest']=digest(m);q['production']['project_basis']=basis(q)
        if q['production'].get('origin')=='workbench':
            from .production_build import mix_basis
            q['production']['mix_basis']=mix_basis(q)
        core.commit_change(p,q,'精剪制作参数修改');return {'revision':q['revision'],'changes':changes,'version_id':q['versions'][-1]['id']}
