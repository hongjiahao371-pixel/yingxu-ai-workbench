"""Compile a normal workbench timeline into an executable finishing plan.

No project Python, generated shell command, or model request is involved.
The editable project stays intact; only a versioned production snapshot is added.
"""
from __future__ import annotations
import copy
from pathlib import Path
from . import core,media,production as pr,editorial,narration,caption_layout


def mix_basis(p):
    return pr.digest({k:p.get(k) for k in ('sound_design','audio_scene_basis')})


def input_paths(p):
    assets={a['id']:a for a in p['assets']};paths=set()
    for s in p['scenes']:
        a=assets[s['asset_id']];paths.add(a['path'])
        if a.get('lut'):paths.add(a['lut'])
    audio=p.get('mix_path') if p['audio_mode']=='mixed' else narration.audio_path(p)
    if audio:paths.add(audio)
    if p['audio_mode']!='mixed':
        music=(p.get('sound_design') or {}).get('music',{'mode':'selected'})
        for key in (('narration','music') if music['mode']=='selected' else ('narration',)):
            if p.get(key):paths.add(p[key])
        for item in p.get('listening',[]):paths.add(assets[item['asset_id']]['path'])
        for item in (p.get('sound_design') or {}).get('music',{}).get('segments',[]):paths.add(assets[item['asset_id']]['path'])
        for item in (p.get('sound_design') or {}).get('cues',[]):
            if item['type']=='asset':paths.add(assets[item['asset_id']]['path'])
    return sorted({str(Path(path).resolve()) for path in paths})


def timeline_plan(p):
    assets={a['id']:a for a in p['assets']};converted={};scenes=[];pos=0
    tests={(round(x['start']*30),round(x['end']*30)):x for x in p.get('listening',[])}
    for i,s in enumerate(p['scenes']):
        a=assets[s['asset_id']];end=pos+s['frames']
        g=copy.deepcopy(s.get('finishing_grade') or {'profile':'neutral','rgb_gains':[1,1,1],'midtone_delta':0})
        g.update(brightness=float(s.get('exposure',0))*.2,saturation=float(s.get('saturation',1)),denoise=bool(s.get('denoise')))
        g['stabilization']=(g.get('stabilization','vidstab') if g.get('stabilization')!='none' else 'vidstab') if s.get('stabilize') else 'none'
        row={'path':str(Path(a['path']).resolve()),'duration':a['duration'],'width':a['width'],'height':a['height'],'grade':g}
        if a['kind']!='video':row['kind']=a['kind']
        if a['kind']=='graphic':
            from .generated_graphics import VERSION,load
            row.update(graphic_version=VERSION,graphic_spec=load(a['path']))
        if a.get('lut'):row['lut']=str(Path(a['lut']).resolve())
        ident='N'+pr.digest(row)[:18];row['id']=ident;converted[ident]=row
        scene={'index':i,'scene_id':s['id'],'asset':ident,'source_in':s['source_in'],'start_frame':pos,'end_frame':end,
               'start':pos/30,'end':end/30,'kind':'footage','fit':'contain','editorial_labels':copy.deepcopy(s.get('labels',[])),'editorial_title':s.get('title','')}
        if s.get('crop'):scene['crop']=copy.deepcopy(s['crop'])
        if s.get('redactions'):scene['redactions']=copy.deepcopy(s['redactions'])
        if (pos,end) in tests:
            item=tests[(pos,end)];scene.update(kind='listening',group='recording',product=item['product'],title=p.get('finishing_test_titles',{}).get(s['id'],item.get('group') or '音质实录'))
            scene.pop('editorial_labels');scene.pop('editorial_title')
        scenes.append(scene);pos=end
    groups=[];run=[]
    def finish():
        if len(run)<2:return
        group_id=len(scenes)+len(groups)
        first,last=run[0],run[-1]
        groups.append(dict(id=group_id,scenes=[s['index'] for s in run],asset=first['asset'],source_in=first['source_in'],start_frame=first['start_frame'],end_frame=last['end_frame']))
        for s in run:s.update(base_group=group_id,base_start_frame=s['start_frame']-first['start_frame'])
    for s in scenes:
        previous=run[-1] if run else None
        if previous and not (s['asset']==previous['asset'] and s.get('crop')==previous.get('crop') and abs(s['source_in']-(previous['source_in']+(previous['end_frame']-previous['start_frame'])/30))<.002):
            finish();run=[]
        run.append(s)
    finish()
    return {'engine':pr.ENGINE,'width':1920,'height':1080,'fps':30,'total_frames':pos,'assets':converted,'scenes':scenes,
            'captions':copy.deepcopy(p['captions']),'continuity_groups':groups,'audio':'','lut':None,
            'caption_suppression':copy.deepcopy(p.get('caption_suppression',[]))+[[a/30,b/30] for a,b in tests],
            'label_style':editorial.style_for(p),'caption_size':p.get('caption_size',48),'origin':'workbench',
            **({'caption_style':copy.deepcopy(p['caption_style'])} if caption_layout.fixed(p) else {})}


def preflight(p):
    issues=[]
    from .content_audit import summary as content_summary
    content=content_summary(p)
    if any(content['counts'].values()):issues.append({'severity':'review','code':'content_candidates','text':'文稿顺序、型号拼写或镜头描述存在候选；先 content_audit 逐项核对，再决定是否渲染。','counts':content['counts']})
    # The fixed-baseline path is measured by media.validate_plan at project size.
    if not caption_layout.fixed(p):
        issues.extend(caption_layout.issues(p.get('captions',[]),p.get('caption_size',48)))
    from . import sound_coverage
    coverage=sound_coverage.report(p);issues.extend(coverage['issues'])
    def error(text):issues.append({'severity':'error','text':text})
    if p.get('suspended_sound_design'):error('声音方案仍在暂存，先完成镜头修改并 sound_plan(action=restore,cues=[]) 恢复，不能遗漏原配乐音效导出')
    if p.get('production'):error('已有精剪计划。修改源时间线前先返回编辑；已有导出与历史版本会保留。')
    if (p['width'],p['height'],p['fps'])!=(1920,1080,30):error('精剪制作目前需要 1920×1080、30 fps 工程')
    try:issues.extend(media.validate_plan(p))
    except (KeyError,ValueError,TypeError,OSError) as e:error('工程字段不完整：'+str(e))
    if p['audio_mode']=='narration' and not p.get('voice_compilation'):error('先执行口播精剪，核对重录与尾字，再准备精剪制作')
    if p['audio_mode']=='mixed' and not p.get('mix_path'):error('请选择完整混音文件')
    assets={a['id']:a for a in p['assets']};boundaries=set();pos=0
    for i,s in enumerate(p['scenes']):
        boundaries.add((pos,pos+s['frames']));pos+=s['frames'];a=assets.get(s.get('asset_id'),{})
        if a.get('kind') not in ('video','image','graphic'):error(f'镜头 {i+1} 需要视频、静态图或示意素材')
        if s.get('speed',1)!=1:error(f'镜头 {i+1} 含变速，精剪转换暂不能保留倍率，请从普通时间线直接预览或导出')
        if s.get('overlays'):error(f'镜头 {i+1} 含画中画或透明叠层，精剪转换无法保留，请从普通时间线直接预览或导出')
        if a.get('kind') in ('image','graphic') and s.get('stabilize'):error(f'镜头 {i+1} 是静态图或示意动画，请关闭增稳')
        if a.get('kind')=='graphic' and (s.get('exposure',0) or s.get('saturation',1)!=1 or s.get('denoise') or a.get('lut') or s.get('finishing_grade',{}).get('midtone_delta',0) or s.get('finishing_grade',{}).get('rgb_gains',[1,1,1])!=[1,1,1]):error(f'镜头 {i+1} 的示意动画使用自身配色，请勿叠加实拍调色')
        if not a.get('width') or not a.get('height'):error(f'镜头 {i+1} 缺少视频尺寸，请重新扫描素材')
        if s.get('mosaic'):error(f'镜头 {i+1} 含隐私遮挡，本精剪入口尚不支持，不能忽略后导出')
        if a.get('log_profile') in ('dlog','dlog2','dlog_m') and not a.get('lut'):error(f'镜头 {i+1} 的 Log 素材尚未指定还原 LUT')
        if s.get('finishing_grade',{}).get('profile','neutral')!='neutral':error(f'镜头 {i+1} 含不兼容的旧项目调色，不能当作新片默认值')
    for item in p.get('listening',[]):
        span=(round(item['start']*30),round(item['end']*30))
        if span[1]-span[0]!=300 or span not in boundaries:error('每款试听需要独占一个完整 10 秒镜头，请先调整镜头编排')
    plan=None;stamps=[]
    if not any(x['severity']=='error' for x in issues):
        try:
            plan=timeline_plan(p);pr.validate(plan,p)
            for path in input_paths(p):stamps.append(pr.stamp(path))
        except (ValueError,KeyError,OSError,TypeError) as e:error(str(e))
    issues.append({'severity':'review','text':'按已选镜头、LUT 和调色参数制作；仍需核对镜头语义、曝光与真实声音。'})
    return {'revision':p['revision'],'can_prepare':not any(x['severity']=='error' for x in issues),'issues':issues,
            'scenes':len(p['scenes']),'continuous_groups':len(plan['continuity_groups']) if plan else 0,'listening':len(p.get('listening',[])),
            'duration':pos/p['fps'],'dependencies':stamps,'requires_external_project_script':False,'music_coverage':sound_coverage.summary(coverage)}


def read(args):return preflight(core.get_project(args['project_id']))


def collect_dependencies(m,paths):
    from . import production_graphics as gfx
    from .label_renderer import face_for
    strong={m['audio'],gfx.FONT,gfx.REG,'C:/Windows/Fonts/arial.ttf','C:/Windows/Fonts/arialbd.ttf',str(core.APP/'presets/tech-review/style.json')}
    if caption_layout.fixed(m):
        from .caption_fixed import Settings
        strong.add(str(Settings.from_project(m).face.path))
    for sample in ('产品','Product'):strong.add(face_for(sample,m['label_style']))
    strong.update(a['lut'] for a in m['assets'].values() if a.get('lut'))
    strong.update(a['path'] for a in m['assets'].values() if a.get('kind')=='graphic')
    from .graphic_templates import dependencies as graphic_dependencies
    for a in m['assets'].values():
        if a.get('kind')=='graphic':strong.update(graphic_dependencies(a['graphic_spec']))
    if any(a.get('kind')=='graphic' for a in m['assets'].values()):
        from .generated_graphics import FONT,REG
        strong.update((FONT,REG))
    all_paths={str(Path(path).resolve()) for path in paths}|{str(Path(path).resolve()) for path in strong}
    strong={str(Path(path).resolve()) for path in strong};result=[]
    for path in sorted(all_paths):
        d=pr.stamp(path)
        if path in strong:d['sha256']=pr.sha(path)
        result.append(d)
    return result


def prepare(pid,task,revision):
    p=core.get_project(pid)
    if p['revision']!=revision:raise ValueError('工程版本冲突，请重新读取后准备精剪')
    check=preflight(p)
    if not check['can_prepare']:raise ValueError('；'.join(x['text'] for x in check['issues'] if x['severity']=='error'))
    task.check();m=timeline_plan(p);folder=core.project_dir(pid)/'productions'/core.uid();folder.mkdir(parents=True)
    core.write_json(folder/'preflight.json',check);task.update(8,'准备已选口播、BGM、音效与独立试听')
    source=p.get('mix_path');meta=media.probe(source) if source else {}
    ranges=p.get('audio_ranges') or [];duration=m['total_frames']/30
    passthrough=(p['audio_mode']=='mixed' and meta.get('codec')=='aac' and abs(meta['duration']-duration)<.08
                 and (not ranges or (len(ranges)==1 and abs(ranges[0][0])<.0001 and abs(ranges[0][1]-duration)<.08)))
    audio=folder/'locked_audio.m4a'
    if passthrough:
        media.run(['ffmpeg','-v','error','-y','-i',source,'-map','0:a:0','-c:a','copy','-vn',audio],task,300)
        audio_mode='既有 AAC 混音逐包复制'
    else:
        from .render import audio_mix
        mixed=audio_mix(p,task,folder);task.update(70,'保存此次精剪的声音版本')
        media.run(['ffmpeg','-v','error','-y','-i',mixed,'-c:a','aac','-b:a','320k','-ar','48000','-ac','2',audio],task,600)
        audio_mode='由工作台口播、配乐、音效和试听生成 AAC 混音'
    if abs(media.probe(audio)['duration']-duration)>.08:raise ValueError('混音时长与时间线不一致')
    m['audio']=str(audio);task.update(88,'检查制作依赖和连续镜头组')
    for d in check['dependencies']:
        if pr.stamp(d['path'])!=d:raise ValueError('准备过程中来源文件发生变化，未接入精剪计划')
    m['dependencies']=collect_dependencies(m,[d['path'] for d in check['dependencies']]);pr.validate(m,p)
    core.write_json(folder/'production.json',m)
    receipt={'source_revision':revision,'audio_mode':audio_mode,'scenes':len(m['scenes']),'continuous_groups':len(m['continuity_groups']),
             'listening':len(p.get('listening',[])),'input_stamps':check['dependencies'],'review':'自动制作不代表选段、审美或耳听验收'}
    core.write_json(folder/'build.json',receipt)
    task.check()
    with core.LOCK:
        current=core.get_project(pid)
        if current['revision']!=revision or pr.basis(current)!=pr.basis(p) or mix_basis(current)!=mix_basis(p):raise ValueError('准备期间工程已变化，结果未接入')
        q=copy.deepcopy(p);q['production']={'source':str(folder),'origin':'workbench','plan':m,'plan_digest':pr.digest(m),'project_basis':pr.basis(p),'mix_basis':mix_basis(p),'attached_at':core.now()}
        q['status']='精剪已准备，待预览检查';core.commit_change(p,q,'从当前时间线准备精剪制作')
    return {**receipt,'revision':q['revision'],'version_id':q['versions'][-1]['id'],'source':str(folder),'ready':True}


def release(args):
    pid=args['project_id']
    with core.TASK_LOCK,core.LOCK:
        core.ensure_idle(pid);p=core.get_project(pid)
        if p['revision']!=args['expected_revision']:raise ValueError('工程版本冲突，请重新读取')
        state=p.get('production')
        if not state or state.get('origin')!='workbench':raise ValueError('此入口只支持从工作台时间线准备的精剪；导入的旧项目请用历史版本恢复')
        q=copy.deepcopy(p);m=state['plan'];lookup={s['scene_id']:s for s in m['scenes']}
        for s in q['scenes']:
            old=lookup.get(s['id'])
            if not old:continue
            g=copy.deepcopy(m['assets'][old['asset']]['grade'])
            s.update(finishing_grade=g,exposure=g.get('brightness',0)/.2,saturation=g['saturation'],denoise=g.get('denoise',False),stabilize=g['stabilization']!='none')
            if old.get('redactions'):s['redactions']=copy.deepcopy(old['redactions'])
            else:s.pop('redactions',None)
        # Keep edited test captions as a separate display override, not evidence
        # about the source recording, and never modify its gain or grouping.
        q['finishing_test_titles']={s['scene_id']:s['title'] for s in m['scenes'] if s['kind']=='listening'}
        q.pop('production');q['status']='已返回编辑；修改后重新准备精剪'
        if args.get('dry_run'):return {'dry_run':True,'can_apply':True,'revision':p['revision'],'preserves_exports':True}
        core.commit_change(p,q,'返回编辑口播、镜头与声音');return {'revision':q['revision'],'version_id':q['versions'][-1]['id'],'preserves_exports':True}
