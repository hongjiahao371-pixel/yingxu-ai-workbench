"""Artifact-bound review records and verified, non-overwriting delivery.

Extracting a frame/audio span is evidence of extraction, never of perception.
User/Agent assessments are recorded separately from automatic file checks.
"""
from __future__ import annotations
import json,math,shutil
from pathlib import Path
from . import core,production as pr,editorial


def state_path(pid):return core.project_dir(pid)/'delivery_review.json'


def state(pid):
    path=state_path(pid)
    return json.loads(path.read_text('utf8')) if path.is_file() else {'revision':0,'evidence':[],'issues':[],'checks':{},'deliveries':[]}


def save(pid,data):
    data['revision']+=1;core.write_json(state_path(pid),data)


def entry(p,eid):
    e=next((e for e in p['exports'] if e['id']==eid),None)
    if not e or not Path(e['path']).is_file():raise ValueError('找不到实际导出文件')
    return e


def register_evidence(p,e,kind,start,end,before_stamp):
    """Called by real extraction tools only, after successful extraction."""
    with core.LOCK:
        if pr.stamp(e['path'])!=before_stamp:raise ValueError('提取过程中导出文件已变化，请重试')
        s=state(p['id']);payload={'export_id':e['id'],'export_revision':e['revision'],'stamp':before_stamp,'kind':kind,'start':start,'end':end}
        ident=pr.digest(payload)[:24]
        if not any(x['id']==ident for x in s['evidence']):
            s['evidence'].append({'id':ident,**payload,'created':core.now(),'scope':'实际提取记录，不代表已完成目视或听审'})
            save(p['id'],s)
        return ident


def evidence_current(p,item):
    try:
        e=entry(p,item['export_id'])
        return e['revision']==p['revision'] and pr.stamp(e['path'])==item['stamp']
    except (ValueError,OSError):return False


def same_render_family(p,proof_export_id,target_export_id):
    """A preview may review its full export, but not a different renderer build.

    Repairing an engine need not change the editing revision. Reusing that
    revision alone could clear a defective old export using a corrected one.
    Legacy reports without a build can only review their own exact artifact.
    """
    if proof_export_id==target_export_id:return True
    try:
        a=entry(p,proof_export_id);b=entry(p,target_export_id)
        def quality(e):
            q=json.loads(Path(e.get('quality') or Path(e['path']).parent/'quality.json').read_text('utf8'))
            if q.get('sha256')!=e.get('sha256'):return {}
            return q
        qa,qb=quality(a),quality(b)
        return bool(qa.get('renderer_build') and qa['renderer_build']==qb.get('renderer_build')
            and a['revision']==b['revision'] and a.get('engine')==b.get('engine')
            and qa.get('plan_digest')==qb.get('plan_digest'))
    except (OSError,ValueError,KeyError,TypeError):return False


def unresolved(p,s,target_export_id=None):
    if target_export_id is None:
        target_export_id=next((e['id'] for e in reversed(p['exports']) if e.get('kind')=='完整成片' and e['revision']==p['revision']),None)
    result=[]
    for issue in s['issues']:
        resolution=issue.get('resolution')
        proof=next((x for x in s['evidence'] if resolution and x['id']==resolution['evidence_id']),None)
        valid=proof and evidence_current(p,proof)
        if valid and target_export_id:valid=same_render_family(p,proof['export_id'],target_export_id)
        if not valid:result.append({**issue,'state':'needs_recheck' if resolution else 'open'})
    return result


def review_update(args):
    with core.TASK_LOCK,core.LOCK:
        core.ensure_idle(args['project_id']);p=core.get_project(args['project_id']);s=state(p['id'])
        if p['revision']!=args['expected_revision'] or s['revision']!=args['expected_review_revision']:raise ValueError('工程或复查记录已变化，请重新读取 workflow_read')
        note=args['note'].strip()
        if not 2<=len(note)<=2000:raise ValueError('请具体记录发现的问题或复查结论（2–2000 字）')
        e=entry(p,args['export_id']);action=args['action']
        if action=='report':
            start=args.get('start',0);end=args.get('end',start)
            if not all(type(v) in (int,float) and math.isfinite(v) for v in (start,end)) or not 0<=start<=end<=e['duration']:raise ValueError('问题时刻超出该导出文件')
            issue={'id':core.uid(),'category':args.get('category','visual'),'note':note,'export_id':e['id'],'export_revision':e['revision'],'start':start,'end':end,'created':core.now(),'history':[]}
            from .timeline_view import anchors
            try:issue['anchor']=anchors(p,e,start,end,args.get('rect'))
            except ValueError as exc:
                if args.get('rect') is not None:raise
                issue['anchor_error']=str(exc)
            s['issues'].append(issue)
        else:
            issue=next((x for x in s['issues'] if x['id']==args.get('issue_id')),None)
            proof=next((x for x in s['evidence'] if x['id']==args.get('evidence_id')),None)
            if not issue:raise ValueError('问题编号不存在')
            if not proof or proof['export_id']!=e['id'] or not evidence_current(p,proof):raise ValueError('解决问题需要当前版本导出的真实抽帧/音频依据，请先 inspect_frame 或 sound_audition')
            if issue['category']=='audio' and proof['kind']!='audio':raise ValueError('声音问题需要实际音频片段，图片不能替代')
            if issue['category']=='visual' and proof['kind']!='frame':raise ValueError('画面问题需要实际抽帧，音频不能替代')
            if e['revision']==issue['export_revision']:
                original=entry(p,issue['export_id']);offset=e.get('start',0);old_offset=original.get('start',0)
                if proof['end']+offset<issue['start']+old_offset or proof['start']+offset>issue['end']+old_offset:raise ValueError('复查依据没有覆盖问题时刻')
            # New edits may shift the timeline: the supplied note must explain recheck.
            resolution={'export_id':e['id'],'evidence_id':proof['id'],'note':note,'created':core.now(),'scope':'调用者提供的局部复查结论；提取依据不证明全片审阅'}
            issue['history'].append(resolution);issue['resolution']=resolution
        save(p['id'],s)
        return {'revision':p['revision'],'review_revision':s['revision'],'issue_id':issue['id'],'open_issues':len(unresolved(p,s))}


def check(args):
    p=core.get_project(args['project_id']);eid=args['export_id'];s=state(p['id']);blockers=[];actual_hash=None;stamp=None
    try:e=entry(p,eid)
    except ValueError as exc:return {'project_id':p['id'],'revision':p['revision'],'export_id':eid,'can_copy':False,'blockers':[str(exc)],'file_verified':False}
    if e.get('kind')!='完整成片':blockers.append('选中的是预览或失败结果，请先完整导出')
    if e['revision']!=p['revision']:blockers.append('导出版本不是当前工程版本，请重新导出；旧文件仍可在导出记录中查看')
    is46=(p.get('revision_inputs') or {}).get('schema',{}).get('edition') in (46,47)
    if is46 or (p.get('revision_review') and p['revision_review'].get('revision')==p['revision']):
        from . import revision_review
        rr=revision_review.read(p)
        if rr.get('engine') in ('0.46','0.47') or is46:
            from .quality46 import delivery_issues
            blockers.extend(delivery_issues(rr,e.get('sha256'),p.get('revision_inputs') or {}))
        if rr['summary']['errors']:blockers.append('剪辑复核尚有动作、源片或图注冲突，需先修正并重新检查。')
    project_report=editorial.quality_report(p)
    blockers.extend(x['text'] for x in project_report['issues'] if x['severity']=='error')
    try:
        quality_path=Path(e.get('quality') or Path(e['path']).parent/'quality.json')
        q=json.loads(quality_path.read_text('utf8'));stamp=pr.stamp(e['path'])
        if q.get('full_decode') is not True or q.get('rendered_from_revision')!=e['revision']:blockers.append('缺少与该导出版本一致的完整解码检查')
        if q.get('frames')!=round(e['duration']*p['fps']):blockers.append('导出检查帧数不一致')
        expected=e.get('sha256');reported=q.get('sha256')
        if not expected or expected!=reported:blockers.append('导出缺少一致的原始文件哈希，请重新渲染生成检查记录')
        if p.get('production'):
            if q.get('plan_digest')!=p['production']['plan_digest']:blockers.append('制作计划与导出记录不一致')
            if q.get('audio_bitstream_identical') is not True:blockers.append('锁定音轨逐包检查未通过')
        prior=s['checks'].get(eid)
        if args.get('verify_file',True):
            actual_hash=pr.sha(e['path'])
            if pr.stamp(e['path'])!=stamp:raise ValueError('校验过程中成片文件已变化')
            if actual_hash!=expected:blockers.append('实际成片与导出时哈希不同，文件已变化')
        elif prior and prior.get('stamp')==stamp and prior.get('sha256')==expected:actual_hash=prior['sha256']
        else:blockers.append('尚未校验实际文件，请执行 delivery_check(verify_file=true)')
    except (OSError,ValueError,KeyError,TypeError) as exc:blockers.append('成片检查失败：'+str(exc))
    opened=unresolved(p,s,eid)
    if opened:blockers.append(f'还有 {len(opened)} 个已登记问题没有在当前版本复查')
    from . import diagnostic_review
    diagnostics=None
    if diagnostic_review.path(p['id']).is_file():
        diagnostics=diagnostic_review.summary(p)
        if diagnostics['unresolved'] or diagnostics['checks_unavailable']:
            blockers.append(f"问题处理队列还有 {diagnostics['unresolved']} 项未解决，{diagnostics['checks_unavailable']} 项检查待更新；请修复或复核后再交接")
    if core.get_project(p['id'])['revision']!=p['revision']:blockers.append('校验过程中工程已变化，请重新检查')
    current=[x for x in s['evidence'] if x['export_id']==eid and evidence_current(p,x)]
    result={'project_id':p['id'],'revision':p['revision'],'export_id':eid,'export_revision':e['revision'],
            'can_copy':not blockers,'file_verified':bool(actual_hash and actual_hash==e.get('sha256')),'sha256':actual_hash,'stamp':stamp,
            'blockers':list(dict.fromkeys(blockers)),'open_issues':opened,'review_warnings':[x for x in project_report['issues'] if x['severity']!='error'],
            'extracted_frames':sum(x['kind']=='frame' for x in current),'extracted_audio_spans':sum(x['kind']=='audio' for x in current),
            'full_visual_review':False,'full_audio_review':False,'diagnostic_dispositions':diagnostics,
            'scope':'可复制表示当前版本与技术检查通过、登记问题有复查记录；不代表全片审美、听感或客户验收。'}
    if args.get('verify_file',True) and result['file_verified']:
        with core.LOCK:
            fresh=state(p['id']);fresh['checks'][eid]={'stamp':stamp,'sha256':actual_hash,'created':core.now()};save(p['id'],fresh)
    return result


def workflow_read(args):
    p=core.get_project(args['project_id']);s=state(p['id']);section=args.get('section','summary')
    if section!='summary':
        rows=s.get(section,[]);offset=args.get('offset',0);end=offset+args.get('limit',30)
        return {'revision':p['revision'],'review_revision':s['revision'],'total':len(rows),'items':rows[offset:end],'next_offset':end if end<len(rows) else None}
    latest=next((e for e in reversed(p['exports']) if e.get('kind')=='完整成片' and e['revision']==p['revision']),None)
    opened=unresolved(p,s);quality=editorial.quality_report(p)
    checks=check({'project_id':p['id'],'export_id':latest['id'],'verify_file':False}) if latest else None
    copied=[]
    for d in s['deliveries']:
        try:
            if latest and d['export_id']==latest['id'] and pr.stamp(d['path'])==d.get('destination_stamp'):copied.append(d)
        except (ValueError,OSError):pass
    stage='editing'
    if quality['ready_for_render']:stage='ready_to_render'
    if latest:stage='exported'
    if checks and checks['can_copy']:stage='technically_checked'
    if copied and checks and checks['can_copy']:stage='copied'
    next_steps=[]
    if not p['assets']:next_steps.append('扫描素材，读取真实素材编号')
    if p.get('narration') and not p.get('voice_compilation') and p['audio_mode']!='mixed':next_steps.append('选择正确完整口播并执行 narration_compile')
    if (p.get('narration_draft') or {}).get('ready_to_compile') is False:next_steps.append('继续分批口播草案，核对全篇后 finalize=true，再执行 narration_compile')
    if p.get('voice_compilation'):
        from . import narration_verification
        verification=narration_verification.read({'project_id':p['id']})
        if not verification['current']:next_steps.append('运行 narration_verify 重新识别实际精剪口播，再分页核对文字差异；不替代听审')
    if not p['scenes']:next_steps.append('完成 storyboard 编排并写入时间线')
    music=quality.get('music_coverage',{})
    if music.get('gap_count'):
        next_steps.append('用 sound_read(section=coverage) 定位未配乐时间；确认留白意图，已有有效分段方案用 sound_plan(action=fill_gaps,cues=[]) 只添加缺口，保留原配乐音效，再复查覆盖')
    if music.get('state') in ('stale','suspended'):
        next_steps.append('声音方案已过期或暂存：sound_read 核对原方案，必要时 production_release，恢复或修订配乐音效后重新准备精剪')
    if any(quality.get('content_audit',{}).get('counts',{}).values()):next_steps.append('运行 content_audit 定位文稿错序、型号拼写和镜头描述候选；核对后返修，有意改编需说明依据')
    if not quality['ready_for_render']:next_steps.append('处理 quality_check 中的错误')
    if quality['ready_for_render'] and not latest:next_steps.append('准备精剪并完整导出当前版本')
    if latest and not (checks or {}).get('file_verified'):next_steps.append('对当前完整成片运行 delivery_check')
    if opened:next_steps.append('根据问题修订，再提取当前导出对应画面/音频并记录复查')
    if checks and checks['can_copy'] and not copied:next_steps.append('核对实际画面与声音后，用 deliver_export 复制到指定目录')
    return {'project_id':p['id'],'revision':p['revision'],'review_revision':s['revision'],'stage':stage,'latest_export':latest,
            'structure_ready':quality['ready_for_render'],'issues':quality['issues'],'music_coverage':music,'open_issues':opened,'delivery_check':checks,
            'deliveries':copied[-5:],'next_steps':next_steps,'scope':'状态来自实际工程、导出和记录，不使用模型的完成声明；copied 也不等于客户已验收。'}


def deliver(args):
    # Prevent concurrent project edits/new jobs throughout verification and copy.
    with core.TASK_LOCK,core.LOCK:
        core.ensure_idle(args['project_id']);p=core.get_project(args['project_id'])
        result=check({'project_id':p['id'],'export_id':args['export_id'],'verify_file':True})
        if not result['can_copy']:raise ValueError('暂不能交付：'+'；'.join(result['blockers']))
        e=entry(p,args['export_id']);source=Path(e['path']);dest=Path(args['destination'])
        if not dest.is_absolute():raise ValueError('成片目录需要绝对路径')
        dest.mkdir(parents=True,exist_ok=True);target=dest/source.name
        if target.exists():target=dest/(source.stem+'_'+core.uid()[:8]+source.suffix)
        # Exclusive creation prevents even a concurrent naming collision from overwriting.
        created=False
        try:
            with source.open('rb') as src,target.open('xb') as dst:
                created=True;shutil.copyfileobj(src,dst,4*1024*1024)
            sha=pr.sha(target)
            if sha!=result['sha256'] or pr.stamp(source)!=result['stamp']:raise ValueError('复制期间文件变化或校验失败，未登记交付')
            receipt={'export_id':e['id'],'revision':e['revision'],'path':str(target),'sha256':sha,'destination_stamp':pr.stamp(target),'current_project_revision':p['revision'],'created':core.now(),'check':result}
            core.write_json(target.with_suffix('.检查.json'),receipt)
        except Exception:
            if created:target.unlink(missing_ok=True)  # Only this newly-created single file, never a directory.
            raise
        s=state(p['id']);s['deliveries'].append(receipt);save(p['id'],s)
        core.event(p['id'],'当前版本成片已复制并校验：'+str(target));return receipt
