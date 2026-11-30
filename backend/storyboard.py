"""Reviewable shot assignments between compiled narration and the real timeline.

Candidate ranking is local text matching, never a claim of visual understanding.
All times become integer output frames; no speech, listening audio or source is edited.
"""
from __future__ import annotations
import copy, hashlib, json, math, re
from pathlib import Path
from . import core, media
from .intelligence import sentence_units, make_scene, motion_context, token_score
from .reference import style_settings


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()[:24]


def basis(p):
    return digest({**{k:p.get(k) for k in ('fps','voice_duration','captions','listening','audio_ranges','narration','voice_compilation','timing_estimated')},'timing_style':style_settings(p)})


def timeline_basis(p):
    return digest(p.get('scenes', []))


def units(p):
    if not p.get('captions') or not p.get('voice_duration'):
        raise ValueError('先识别并精剪口播，或导入准确字幕；镜头编排不按字数猜时间。')
    if p.get('timing_estimated'):
        raise ValueError('当前字幕时间是估算值，请先导入准确的口播时间。')
    fps=p['fps']; total=round(p['voice_duration']*fps)
    if total<1: raise ValueError('口播长度无效')
    windows=[]
    for i,x in enumerate(p.get('listening', [])):
        a,b=round(x['start']*fps),round(x['end']*fps)
        if not 0<=a<b<=total: raise ValueError('试听窗口超出完整时间线')
        windows.append((a,b,i,x))
    windows.sort(key=lambda x:x[0])
    if any(b[0]<a[1] for a,b in zip(windows,windows[1:])):
        raise ValueError('试听窗口重叠，请先核对口播精剪方案')
    # Retain whole listening windows, even though normal B-roll cuts are shorter.
    cuts={0,total}
    for u in sentence_units(copy.deepcopy(p)):
        t=u['start_frame']
        if not any(a<t<b for a,b,_,_ in windows): cuts.add(t)
    for a,b,_,_ in windows: cuts.update((a,b))
    cuts=sorted(cuts); rows=[]
    for a,b in zip(cuts,cuts[1:]):
        window=next((x for lo,hi,_,x in windows if lo==a and hi==b), None)
        text=''.join(c['text'] for c in p['captions'] if round(c['start']*fps)<b and round(c['end']*fps)>a)
        rows.append({'id':f'u{len(rows)+1:04}', 'index':len(rows), 'start_frame':a, 'frames':b-a,
            'start':a/fps, 'end':b/fps, 'duration':(b-a)/fps, 'text':text,
            'kind':'listening' if window else 'speech', 'listening':copy.deepcopy(window)})
    return rows


def observation_path(pid): return core.project_dir(pid)/'asset_observations.json'


def record_observation(pid, asset_id, seconds, text, model, run_id, expected_fingerprint=None,related_sources=None,structured=None,crop=None):
    """Called only after a real vision response. Observation is not user approval."""
    with core.LOCK:
        p=core.get_project(pid); asset=next((a for a in p['assets'] if a['id']==asset_id),None)
        if not asset: return
        fp=core.fingerprint(asset['path'])
        if expected_fingerprint is not None and fp!=expected_fingerprint: return
        from .frame_comparison import related_current
        if not related_current(p,related_sources or []):return
        dest=observation_path(pid)
        rows=json.loads(dest.read_text('utf8')) if dest.is_file() else []
        rows.append({'asset_id':asset_id,'fingerprint':fp,
            'seconds':seconds,'text':str(text)[:3000],'model':model,'run_id':run_id,'created':core.now(),'related_sources':copy.deepcopy(related_sources or []),
            'structured':copy.deepcopy(structured),'crop':crop,'identity_verified':False})
        core.write_json(dest,rows[-2000:])


def observations(p):
    dest=observation_path(p['id'])
    from .frame_comparison import related_current
    rows=json.loads(dest.read_text('utf8')) if dest.is_file() else []
    return [x for x in rows if related_current(p,x.get('related_sources',[]))]


def latest_views(rows):
    """Search the latest observation of each actual view; keep raw history intact."""
    seen=set();result=[]
    for row in reversed(rows):
        key=digest({k:row.get(k) for k in ('asset_id','fingerprint','seconds','crop')})
        if key in seen:continue
        seen.add(key);result.append(row)
    return list(reversed(result))


def asset_info(p, a, observed):
    try: fp=core.fingerprint(a['path'])
    except OSError: fp=None
    samples=latest_views([x for x in observed if x['asset_id']==a['id'] and x['fingerprint']==fp])[-8:]
    samples=[x if x.get('structured') else {**x,'text':'旧版未结构化观察，仅留记录；品牌、数量与型号未经核对，需重新抽帧。',
        'identity_verified':False,'status':'legacy_unstructured'} for x in samples]
    fresh=bool(fp and (not a.get('fingerprint') or a['fingerprint']==fp))
    return {'id':a['id'],'name':a['name'],'kind':a['kind'],'duration':a.get('duration',0),
        'available':bool(fp),'fresh':fresh,'fingerprint':fp,'excluded':bool(a.get('excluded')),
        'description':a.get('description',''),'tags':a.get('tags',[]),
        'evidence':a.get('evidence','') if fresh else '', 'observations':samples,
        'visual_status':'仅有抽帧观察，需核对选段' if samples or (fresh and a.get('ai_reviewed')) else '尚无视觉解读记录',
        'thumbnail_url':f'/api/projects/{p["id"]}/assets/{a["id"]}/thumb' if a.get('thumbnail') else None,
        'media_url':f'/api/projects/{p["id"]}/assets/{a["id"]}/media',
        'motion':motion_context(a) if fp else {},'log_profile':a.get('log_profile'),'lut_ready':bool(a.get('lut'))}


def candidates(p, unit, limit=8):
    observed=observations(p); rows=[]
    for a in p['assets']:
        if a.get('excluded') or a['kind'] not in ('image','video','graphic'): continue
        info=asset_info(p,a,observed)
        if not info['fresh']: continue
        seconds=unit['duration']; preferred=max(0,float(a.get('motion_start',0)))
        if a['kind']=='image': source_in=0
        else:
            if media.available_video_frames(a,0,p['fps'])<unit['frames']: continue
            fitting=[r for r in info['motion'].get('suggested_ranges',[]) if r['end']-r['start']>=seconds]
            if fitting and not a.get('motion_start_manual'): source_in=fitting[0]['start']
            else: source_in=min(preferred,max(0,a['duration']-seconds))
        text=unit['text']+' '+(unit.get('listening') or {}).get('product','')
        # A hallucinated brand must not silently become authoritative retrieval
        # metadata. Observations remain available for explicit visual review.
        description=a.get('description','')
        score=token_score(dict(a,description=description),text)
        # Model names need exact tokens: MR4 should not get MR4BT's product bonus.
        wanted=set(re.findall(r'(?<![A-Za-z0-9])[A-Za-z]+[A-Za-z0-9-]*',text.lower()))
        known=set(re.findall(r'(?<![A-Za-z0-9])[A-Za-z]+[A-Za-z0-9-]*',(a['name']+' '+description+' '+' '.join(a.get('tags',[]))).lower()))
        score+=10*len(wanted & known)
        listening=unit.get('listening') or {}
        if listening.get('asset_id')==a['id']:
            source_in=listening['source_in'];score+=100
            if media.available_video_frames(a,source_in,p['fps'])<unit['frames']: continue
        rows.append({**info,'source_in':round(source_in,6),'score':score,
            'match_basis':'对应试听实拍' if listening.get('asset_id')==a['id'] else '文字匹配候选' if score else '仅满足时长，未找到文字匹配',
            'duration':a.get('duration',0),'fit_seconds':seconds})
    return sorted(rows,key=lambda r:(-r['score'],r['name'],r['id']))[:limit]


def status(p, rows):
    draft=p.get('storyboard') or {}; saved=draft.get('assignments',{}); issues=[]
    stale=bool(draft and draft.get('basis')!=basis(p))
    applied=bool(draft.get('applied_revision') is not None)
    timeline_changed=bool(draft and not applied and draft.get('timeline_basis')!=timeline_basis(p))
    if stale: issues.append({'severity':'error','text':'口播或试听时间已变，旧镜头编排不能直接使用；请重新编排。'})
    if timeline_changed: issues.append({'severity':'error','text':'时间线已被其他操作修改；请重新编排，避免覆盖新改动。'})
    assets={a['id']:a for a in p['assets']}; complete=0
    for u in rows:
        if stale: continue
        row=saved.get(u['id'])
        if not row: continue
        try: validate_assignment(p,u,row,assets,check_fingerprint=True)
        except ValueError as e: issues.append({'severity':'error','unit_id':u['id'],'text':str(e)});continue
        complete+=1
    missing=[u['id'] for u in rows if stale or u['id'] not in saved]
    if missing: issues.append({'severity':'error','text':f'还有 {len(missing)} 段未选择画面。'})
    for prev,cur in zip(rows,rows[1:]):
        if stale: break
        a,b=saved.get(prev['id']),saved.get(cur['id'])
        if a and b and a['asset_id']==b['asset_id'] and cur['kind']!='listening':
            issues.append({'severity':'review','unit_id':cur['id'],'text':'相邻段落使用同一素材，请核对是否需要换景别。'})
    if any(s.get('locked') for s in p['scenes']): issues.append({'severity':'error','text':'时间线有锁定镜头，不能整体替换。'})
    if not p.get('voice_compilation') and p.get('narration'):
        issues.append({'severity':'review','text':'口播尚无精剪映射；本步骤不会自动删除重录。'})
    return {'total':len(rows),'assigned':complete,'saved_assignment_count':len(saved),'missing':missing,'stale':stale,'timeline_changed':timeline_changed,
        'applied':applied,'applied_revision':draft.get('applied_revision'),'issues':issues,
        'can_apply':bool(rows) and not applied and not any(x['severity']=='error' for x in issues),
        'review_scope':'文字匹配与时间检查。text 是与镜头时间相交的完整字幕；同一句跨越多个镜头时，相邻单元会重复展示该句，这不等于音轨重复，不可据此删除口播。抽帧记录不等于逐帧审片，声音仍需回听。'}


def read(args):
    p=core.get_project(args['project_id']); section=args.get('section','summary')
    try: rows=units(p)
    except ValueError as e:
        if section!='summary': raise
        return {'project_id':p['id'],'revision':p['revision'],'total':0,'assigned':0,'can_apply':False,
            'issues':[{'severity':'error','text':str(e)}],'items':[],'basis':basis(p)}
    result={'project_id':p['id'],'revision':p['revision'],'basis':basis(p),**status(p,rows)}
    if section in ('next','reuse'):
        from . import storyboard_focus
        return storyboard_focus.next_batch(p,rows,result,args.get('limit',5)) if section=='next' else storyboard_focus.reuse(p,rows,args)
    if section=='candidates':
        u=next((u for u in rows if u['id']==args.get('unit_id')),None)
        if not u: raise ValueError('镜头单元不存在')
        return {**result,'unit':u,'items':candidates(p,u,args.get('limit',8))}
    if section=='units':
        start=args.get('offset',0); stop=start+args.get('limit',20); saved=(p.get('storyboard') or {}).get('assignments',{})
        result.update(items=[{**u,'assignment':None if result['stale'] else saved.get(u['id'])} for u in rows[start:stop]],next_offset=stop if stop<len(rows) else None)
    return result


def validate_assignment(p,unit,row,assets,check_fingerprint=False):
    a=assets.get(row.get('asset_id'))
    if not a or a.get('excluded') or a['kind'] not in ('image','video','graphic'): raise ValueError('需要选择未排除的视频、图片或示意素材；请用 project_read(section=assets) 读取真实 asset_id，不能猜测或缩写编号')
    try: fp=core.fingerprint(a['path'])
    except OSError: raise ValueError('选中的素材文件不可访问') from None
    if a.get('fingerprint') and a['fingerprint']!=fp: raise ValueError('原素材已变化，请重新扫描后选片')
    if check_fingerprint and row.get('fingerprint')!=fp: raise ValueError('选段保存后原素材已变化，请重新选择')
    start=row.get('source_in')
    if isinstance(start,bool) or not isinstance(start,(int,float)) or not math.isfinite(start) or start<0: raise ValueError('素材入点必须是非负秒数')
    if a['kind'] in ('video','graphic'):
        available=media.available_video_frames(a,start,p['fps'])
        if unit['frames']>available:
            raise ValueError(f'选段超出素材可用帧数：入点 {start:.3f}s，需要 {unit["frames"]} 帧，剩余 {available} 帧（输出 {p["fps"]} fps）；不使用循环、变速或定格补足')
    if a['kind']=='image' and start!=0: raise ValueError('图片入点应为 0')
    reason=row.get('reason','')
    if not isinstance(reason,str) or not 2<=len(reason.strip())<=1000: raise ValueError('请写明选用理由（2–1000 字）')
    listening=unit.get('listening') or {}
    if listening.get('asset_id')==a['id'] and abs(start-listening['source_in'])>.5/p['fps']:
        raise ValueError('试听画面需与该实录音轨的入点保持同步')
    return fp


def checked_project(args):
    pid=args['project_id']; core.ensure_idle(pid); p=core.get_project(pid)
    if p['revision']!=args['expected_revision']: raise ValueError('工程版本冲突，请重新读取后修改')
    return p


def save_plan(args):
    with core.TASK_LOCK,core.LOCK:
        p=checked_project(args); rows=units(p); current=status(p,rows)
        if not args.get('reset') and (current['stale'] or current['timeline_changed'] or current['applied']):
            raise ValueError('旧编排已经过期或写入时间线；重新编排需 reset=true')
        q=copy.deepcopy(p)
        draft={} if args.get('reset') else copy.deepcopy(p.get('storyboard') or {})
        if not draft: draft={'basis':basis(p),'timeline_basis':timeline_basis(p),'assignments':{},'created':core.now()}
        lookup={u['id']:u for u in rows}; assets={a['id']:a for a in p['assets']}; seen=set()
        for row in args.get('assignments',[]):
            ident=row['unit_id']
            if ident not in lookup: raise ValueError('镜头单元不存在')
            if ident in seen: raise ValueError('同一镜头单元不能重复分配')
            seen.add(ident)
            try:fp=validate_assignment(p,lookup[ident],row,assets)
            except ValueError as exc:
                raise ValueError(f'镜头 {ident}，素材 {str(row.get("asset_id",""))[:80]}：{exc}。本批分镜未保存。') from None
            draft['assignments'][ident]={k:row[k] for k in ('asset_id','source_in','reason')}
            draft['assignments'][ident]['fingerprint']=fp
        for ident in args.get('remove',[]):
            if ident not in lookup or ident in seen: raise ValueError('删除的镜头单元无效或与本次分配重复')
            draft['assignments'].pop(ident,None)
        q['storyboard']=draft; result={'revision':p['revision'],**status(q,rows),'dry_run':bool(args.get('dry_run'))}
        # A partial draft is useful; can_apply only describes completeness, not whether it can be saved.
        if not args.get('dry_run'):
            core.commit_change(p,q,'保存镜头编排'); result['revision']=q['revision']
        return result


def apply_plan(args):
    with core.TASK_LOCK,core.LOCK:
        p=checked_project(args); rows=units(p); result=status(p,rows)
        if not result['can_apply']:
            raise ValueError('镜头编排尚不能写入时间线：'+('方案已写入，请先重新编排' if result['applied'] else '；'.join(x['text'] for x in result['issues'] if x['severity']=='error')[:1000]))
        if p['scenes'] and not args.get('replace_existing'): raise ValueError('已有时间线，需要明确 replace_existing=true；旧版本会保留')
        q=copy.deepcopy(p); saved=q['storyboard']['assignments']; scenes=[]
        for u in rows:
            row=saved[u['id']]
            scenes.append(make_scene(u|{'text':u['text']},row['asset_id'],row['source_in'],note=row['reason'],storyboard_unit=u['id']))
        q['scenes']=scenes; q.pop('audio_scene_basis',None)
        issues=media.validate_plan(q); errors=[i for i in issues if i['severity']=='error']
        if errors: raise ValueError('时间线检查未通过：'+'；'.join(i['text'] for i in errors)[:1000])
        response={'revision':p['revision'],'scenes':len(scenes),'frames':sum(s['frames'] for s in scenes),'issues':issues,'dry_run':bool(args.get('dry_run'))}
        if not args.get('dry_run'):
            q['storyboard']['applied_revision']=p['revision']+1
            q['plan_origin']='逐段镜头编排';q['status']='初剪已组装，待检查';q['issues']=issues
            core.commit_change(p,q,'把镜头编排写入时间线');response['revision']=q['revision']
        return response
