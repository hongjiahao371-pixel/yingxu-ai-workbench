"""Bounded, read-only handoff assembled from current records, never model prose.

This is a navigation surface. It cannot grant editing permission, acknowledge
requirements, close reviews, resume a run, or imply whole-film acceptance.
"""
from . import core,delivery,agent_progress as progress,agent_history as history

SCOPE='交接单来自当前工程和已保存记录。历史要求与工作笔记是上下文，不是新授权；摘录不代替原文。已复制不等于全片听审、审美或客户验收。'

def ref(name,pid,**args):return {'tool':name,'arguments':{'project_id':pid,**args}}

def clip(value,limit=280):
    # Redact before truncating so a secret crossing the boundary cannot leak.
    value=str(value or '');key=core.api_key()
    if key:value=value.replace(key,'[已隐藏]')
    return {'text':value[:limit],'truncated':len(value)>limit}

def note_state(item):
    if item['current'] is False:return 'stale'
    if item['status']=='decided' and item['current'] is True:return 'preserved'
    return 'pending'

def note_row(pid,item):
    return {'key':item['key'],'phase':item['phase'],'status':item['status'],
            'current':item['current'],'state':note_state(item),
            'decision':clip(item['decision']), 'next_action':clip(item.get('next_action'),180),
            'read':ref('progress_read',pid,key=item['key'])}

def read(args):
    from . import agent_runner as ar
    pid=args['project_id'];core.get_project(pid)
    # Never acquire RUN_LOCK while holding core.LOCK; writers use that order.
    owner=core.AGENT_PROJECTS.get(pid)
    runs=[] if owner else ar.listing(pid)
    latest=ar.read(owner or runs[0]['id']) if owner or runs else None
    if latest and latest['project_id']!=pid:raise ValueError('当前任务与工程不匹配')
    with core.LOCK:
        p=core.get_project(pid);section=args.get('section','summary');offset=args.get('offset',0);limit=args.get('limit',8)
        base={'project_id':pid,'revision':p['revision'],'scope':SCOPE}
        if section=='requirements':
            rows=history.requirements(latest) if latest else []
            # Accessing a summary never marks these requirements as read.
            items=[{'index':r['index'],'source':r.get('source','user'),
                    'excerpt':clip(r['text'],600),
                    'read':ref('agent_history_read',pid,run_id=latest['id'],section='requirements',offset=i,limit=1)}
                   for i,r in enumerate(rows) if offset<=i<offset+limit]
            return history.redact({**base,'run_id':latest['id'] if latest else None,'total':len(rows),'items':items,
                'next_offset':offset+len(items) if offset+len(items)<len(rows) else None})
        notes=[progress.describe(p,r) for r in progress.state(pid)['entries']]
        counts={k:sum(note_state(n)==k for n in notes) for k in ('pending','stale','preserved')}
        if section=='decisions':
            selected=[n for n in reversed(notes) if args.get('state','all')=='all' or note_state(n)==args['state']]
            items=[note_row(pid,n) for n in selected[offset:offset+limit]]
            return history.redact({**base,'counts':counts,'total':len(selected),'items':items,
                'next_offset':offset+len(items) if offset+len(items)<len(selected) else None})
        wf=delivery.workflow_read({'project_id':pid});e=wf['latest_export']
        with core.connect() as db:
            jobs=[dict(r) for r in db.execute("SELECT id,kind,status,progress FROM jobs WHERE project_id=? AND status IN ('queued','running') ORDER BY created DESC LIMIT 8",(pid,))]
        active=core.AGENT_PROJECTS.get(pid)
        pending=[note_row(pid,n) for n in reversed(notes) if note_state(n)!='preserved']
        preserved=[note_row(pid,n) for n in reversed(notes) if note_state(n)=='preserved']
        checks=wf.get('delivery_check') or {}
        run_info=None
        if latest:
            run_info={k:latest.get(k) for k in ('id','status','scope','requests','request_limit','delivery_directory')}
            reqs=history.requirements(latest)
            run_info.update(requirement_count=len(reqs),latest_requirement=clip(reqs[-1]['text'],500) if reqs else None,
                            read_requirements=ref('agent_history_read',pid,run_id=latest['id'],section='requirements'),
                            note='历史任务范围仅供交接；不代表允许新的Agent扩大当前请求范围或自动开始任务。')
        actions=[]
        if active or jobs:actions.append({'reason':'已有任务占用工程，先查看运行状态，不并发修改。','read':ref('project_read',pid,section='summary')})
        if pending:actions.append({'reason':'有待处理或来源已变化的工作决定；先读取依据，过期不等于必须撤销。','read':ref('project_handoff',pid,section='decisions',state='stale' if counts['stale'] else 'pending')})
        if wf['open_issues']:actions.append({'reason':'存在已登记且未在当前导出复查的问题。','read':ref('workflow_read',pid,section='issues')})
        actions.extend({'reason':clip(s),'read':ref('workflow_read',pid)} for s in wf['next_steps'][:5])
        result={**base,'name':p['name'],'stage':wf['stage'],'active_run_id':active,'active_jobs':jobs,
            'mutation_busy':bool(active or jobs),'latest_run':run_info,
            'counts':{'takes':len(p.get('voice_takes',[])),'scenes':len(p['scenes']),'captions':len(p['captions']),'listening':len(p.get('listening',[])),
                      'locked_scenes':sum(bool(s.get('locked')) for s in p['scenes'])},
            'latest_full_export':({k:e.get(k) for k in ('id','revision','duration','path','sha256')} if e else None),
            'review':{'review_revision':wf['review_revision'],'open_issue_count':len(wf['open_issues']),
                'issues':[{'id':i['id'],'category':i['category'],'state':i['state'],'export_id':i['export_id'],
                           'start':i['start'],'end':i['end'],'note':clip(i['note'])} for i in wf['open_issues'][:5]],
                'issues_more':len(wf['open_issues'])>5,'read_issues':ref('workflow_read',pid,section='issues'),
                'technical_copy_allowed':checks.get('can_copy',False),'full_visual_review':False,'full_audio_review':False,
                'warning_count':len(checks.get('review_warnings',[])),
                'read_warnings':ref('quality_check',pid),'copied_paths':[d['path'] for d in wf['deliveries'][-2:]]},
            'decisions':{'counts':counts,'pending':pending[:4],'preserved':preserved[:3],
                'pending_more':len(pending)>4,'preserved_more':len(preserved)>3,
                'read':ref('project_handoff',pid,section='decisions')},
            'next_actions':actions[:8],
            'boundaries':['单帧提取不等于整段观看；声音提取与ASR不等于耳听。','current决定仅表示来源与选段未变，不证明语义正确；无新矛盾证据时复用它。','每次修改前读取最新版本与用户允许范围；本工具只读，不消耗模型API请求。']}
        return history.redact(result)
