"""Replay a real, user-approved edit from its earlier revision in a fresh project."""
import copy,json,re
from pathlib import Path
from . import core,production as pr,project_transfer as transfer,timeline_view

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
        'model_runs':[{k:r.get(k) for k in ('id','model','requests','usage','created','updated','status')} for r in runs],
        'automatic_match':valid and all(c['status']=='pass' for c in checks),'human_review':'待核对实际成片；指标一致不等于审美或听感一致。'}
    core.write_json(core.project_dir(p['id'])/'evaluations'/(result['id']+'.json'),result);return result
