"""Replay a real, user-approved edit from its earlier revision in a fresh project."""
import json,re
from . import core,project_transfer as transfer,timeline_view

FACETS=('narration','listening','labels','color','sound','shots')

def folder():
    path=core.DATA/'edit_evaluations';path.mkdir(exist_ok=True);return path
def load(ident):
    if not re.fullmatch('[a-f0-9]{16}',ident):raise ValueError('验收案例编号无效')
    path=folder()/(ident+'.json')
    if not path.is_file():raise ValueError('验收案例不存在')
    return json.loads(path.read_text('utf8'))
def listing(args=None):
    return {'items':[{k:v for k,v in json.loads(p.read_text('utf8')).items() if k not in ('baseline','initial')} for p in sorted(folder().glob('*.json'))],
        'scope':'用户确认的目标版本与起始版本组成一个真实任务；自动指标不代替审美或听感判断。'}

def facets(p):
    plan=(p.get('production') or {}).get('plan',{});targets={s.get('scene_id'):s for s in plan.get('scenes',[])}
    labels=[];colors=[]
    for s in p['scenes']:
        t=targets.get(s['id'],{});labels.append({'id':s['id'],'labels':t.get('editorial_labels',s.get('labels',[])),'title':t.get('title',s.get('title'))})
        g=plan.get('assets',{}).get(t.get('asset'),{}).get('grade')
        colors.append({'id':s['id'],'grade':g or s.get('finishing_grade'),'exposure':s.get('exposure',0),'saturation':s.get('saturation',1),'stabilize':s.get('stabilize',False),'denoise':s.get('denoise',False)})
    d=p.get('sound_design') or {}
    return {'narration':{'takes':[{k:t.get(k) for k in ('take_id','sentence_id','source_start','source_end','start','end','text')} for t in p.get('voice_takes',[])],'ranges':p.get('audio_ranges',[])},
        'listening':p.get('listening',[]),'labels':labels,'color':colors,
        'sound':{'music_db':p['music_db'],'sfx_db':p['sfx_db'],'cues':d.get('cues',[]),'music':d.get('music',{})},
        'shots':[{k:s.get(k) for k in ('id','asset_id','source_in','frames')} for s in p['scenes']]}

def capture(args):
    p=core.get_project(args['project_id'])
    if p['revision']!=args['expected_revision']:raise ValueError('工程版本已变化')
    if args.get('approved') is not True:raise ValueError('请明确确认当前版本是本案例的目标版本')
    initial=timeline_view.at_revision(p,args['from_revision'])
    if initial['revision']>=p['revision']:raise ValueError('起始版本须早于已确认的目标版本')
    if not args['instruction'].strip() or not args['name'].strip():raise ValueError('请填写案例名称与任务要求')
    selected=args.get('facets',list(FACETS))
    if not selected or set(selected)-set(FACETS):raise ValueError('验收维度无效')
    item={'id':core.uid(),'name':args['name'][:80],'instruction':args['instruction'][:6000],'facets':selected,'created':core.now(),
        'source_project_id':p['id'],'from_revision':initial['revision'],'target_revision':p['revision'],'baseline':transfer.manifest(p),'initial':transfer.manifest(initial),'trials':[]}
    core.write_json(folder()/(item['id']+'.json'),item)
    return {k:v for k,v in item.items() if k not in ('baseline','initial')}

def trial(args):
    case=load(args['case_id']);data=case['initial'];rows,mapping=transfer.resolve(data,folder(),[])
    if any(r['status']!='verified' for r in rows):raise ValueError('案例依赖已移动或改变，不能重放原始任务')
    q=transfer.rebound(data,mapping);q.update(id=core.uid(),name='验收副本 · '+case['name'],revision=0,versions=[],exports=[],created=core.now())
    from . import narration_evidence_transfer as evidence
    prepared=evidence.prepare(data,q,mapping)
    q['evaluation_trial']={'case_id':case['id'],'created':core.now()};q=transfer.materialize_graphics(q)
    q=evidence.materialize(q,prepared);core.save_project(q)
    with core.LOCK:
        case=load(case['id']);case['trials'].append(q['id']);core.write_json(folder()/(case['id']+'.json'),case)
    return {'project_id':q['id'],'revision':0,'instruction':case['instruction'],'case_id':case['id'],'model_called':False}

def _comparison(expected, actual, valid):
    if not valid:
        return 'stale_baseline'
    if not expected and not actual:
        return 'not_available'
    return 'match' if expected == actual else 'different'


def _timing(project):
    spans = [(c['start'], c['end']) for c in project.get('captions', [])]
    return (spans, project.get('caption_suppression', []), project.get('fps')) if spans else None


def _narration(project):
    # A new take ID need not change what was used or when it was played.
    takes = [tuple(t.get(k) for k in ('source_start', 'source_end', 'start', 'end', 'text', 'speed'))
             for t in project.get('voice_takes', [])]
    ranges = project.get('audio_ranges', [])
    if not takes and not ranges:
        return None
    mode = project.get('audio_mode', 'narration')
    source = project.get('mix_path' if mode == 'mixed' else 'narration')
    return mode, source, takes, ranges, project.get('voice_duration')


def _task_status(runs, case, project, export):
    """A review stop alone is not proof of an export or a completed task."""
    if not runs:
        return 'not_run'
    if any(r.get('status') in ('queued', 'running') for r in runs):
        return 'running'
    run = runs[0]  # agent_runner.listing returns newest first.
    status = run.get('status')
    if status in ('budget', 'stopped', 'interrupted', 'error'):
        return status
    if status != 'review':
        return 'incomplete'
    if run.get('continuation_stalled'):
        return 'stalled'
    if run.get('final_revision') != project['revision']:
        return 'stale'
    if run.get('scope') != 'full' or run.get('instruction', '').strip() != case['instruction'].strip():
        return 'incomplete'
    if run.get('completion_target') != 'export':
        return 'review'
    checks = run.get('finish_checks') or {}
    if not export or checks.get('revision') != project['revision'] or checks.get('export_id') != export['id']:
        return 'incomplete'
    if checks.get('complete') is not True or checks.get('pending') != []:
        return 'incomplete'
    dispositions = checks.get('dispositions') or {}
    if dispositions.get('unresolved') or dispositions.get('checks_unavailable'):
        return 'incomplete'
    return 'completed'


def _assessment(case, project, valid, runs, export, technical, quality, labels, checks):
    baseline = case['baseline']['project']
    text = _comparison([c['text'] for c in baseline.get('captions', [])],
                       [c['text'] for c in project.get('captions', [])], valid)
    timing = _comparison(_timing(baseline), _timing(project), valid)
    narration = _comparison(_narration(baseline), _narration(project), valid)
    task = _task_status(runs, case, project, export)
    verified = (export and technical.get('can_copy') is True and technical.get('file_verified') is True
                and technical.get('export_id') == export['id']
                and technical.get('revision') == technical.get('export_revision') == project['revision'])
    tech = 'verified' if verified else ('blocked' if export else 'missing_export')
    blockers, notes = [], []
    if not valid:
        blockers.append('目标版本依赖已变动，请先恢复基准素材。')
    if task != 'completed':
        blockers.append({
            'budget': '请求预算已用完，本轮尚未完成。',
            'not_run': '当前副本尚无运行记录。',
            'running': '任务仍在运行。',
            'stale': '任务结束后工程版本已变化。',
            'stalled': '任务因没有进展而停止。',
            'review': '本轮以待复核结束，未验证完整导出流程。',
        }.get(task, '本轮没有完成与当前案例对应的导出和检查流程。'))
    if not verified:
        blockers.append('当前版本尚无完整导出。' if not export else '完整成片尚未通过文件与交付检查。')
    if quality.get('ready_for_render') is not True or any(x['severity'] == 'error' for x in quality.get('issues', [])):
        blockers.append('工程质量检查仍有错误。')
    if any(x.get('passed') is not True for x in labels):
        blockers.append('标识检查未通过，请核对对应镜头。')
    for name, status in (('逐条字幕文字', text), ('字幕时序或隐藏区间', timing), ('口播选段或时间映射', narration)):
        if status == 'different':
            blockers.append(name + '与目标版本有差异，需要先核对。')
        elif status == 'not_available':
            notes.append('两版均无可对照的' + name + '。')
    if any(c['facet'] == 'shots' and c['status'] == 'different' for c in checks):
        notes.append('选镜与目标版本不同，盲评时核对画面证据、动作和节奏。')
    if any(x.get('warnings') for x in labels):
        notes.append('标识有排版提示，请检查实际画面。')
    if any(x['severity'] == 'review' for x in quality.get('issues', [])):
        notes.append('工程质量报告含待核对项目。')
    if len(runs) > 1:
        notes.append('此副本有多次任务记录，任务状态取最近一次。比较模型时应分别从起始版本创建副本。')
    notes.append('工程数据无法验证实际听感和画面效果，需观看成片并试听。')
    return {'caption_text': text, 'caption_timing': timing, 'narration': narration,
            'task': task, 'technical': tech, 'ready_for_blind_review': not blockers,
            'blockers': blockers, 'review_notes': notes, 'quality_accepted': False}


def evaluate(args):
    p=core.get_project(args['project_id']);case=load(args['case_id'])
    if p.get('evaluation_trial',{}).get('case_id')!=case['id'] or p['id'] not in case['trials']:raise ValueError('该工程不是本案例的试验副本')
    rows,_=transfer.resolve(case['baseline'],folder(),[])
    valid=all(r['status']=='verified' for r in rows)
    a,b=facets(case['baseline']['project']),facets(p)
    checks=[{'facet':k,'status':('pass' if a[k]==b[k] else 'different') if valid else 'stale_baseline','expected_items':len(a[k]),'actual_items':len(b[k])} for k in case['facets']]
    from . import editorial,agent_runner,visual_editor,delivery
    quality=editorial.quality_report(p);label_checks=[]
    for s in p['scenes']:
        if any(x['id']==s['id'] and x['labels'] for x in b['labels']):
            try:label_checks.append(visual_editor.check({'project_id':p['id'],'scene_id':s['id']}))
            except ValueError as exc:label_checks.append({'scene_id':s['id'],'error':str(exc)})
    export=next((e for e in reversed(p['exports']) if e['revision']==p['revision'] and e.get('kind')=='完整成片'),None)
    technical=delivery.check({'project_id':p['id'],'export_id':export['id']}) if export else {'can_copy':False,'reason':'当前版本尚无完整导出'}
    runs=agent_runner.listing(p['id'])
    result={'id':core.uid(),'case_id':case['id'],'project_id':p['id'],'revision':p['revision'],'created':core.now(),'baseline_dependencies_verified':valid,
        'checks':checks,'quality':quality,'label_checks':label_checks,'export_check':technical,
        'model_runs':[{k:r.get(k) for k in ('id','model','requests','usage','created','updated','status','request_limit','allow_vision','completion_target','starting_revision','final_revision')} for r in runs],
        'assessment':_assessment(case,p,valid,runs,export,technical,quality,label_checks,checks),
        'automatic_match':valid and all(c['status']=='pass' for c in checks),'human_review':'待核对实际成片；指标一致不等于审美或听感一致。'}
    core.write_json(core.project_dir(p['id'])/'evaluations'/(result['id']+'.json'),result);return result
