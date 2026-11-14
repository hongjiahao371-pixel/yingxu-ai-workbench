"""Durable editorial decisions, distinct from verified delivery/issue acceptance.

Notes bind to exact takes and source evidence; unrelated edits do not erase them.
No note closes an issue, changes a timeline, or proves human audio perception.
"""
from __future__ import annotations
import copy,json,re
from . import core,narration,narration_local_review as local

VISUAL_INSTRUCTION=' 画面编排优先storyboard_read(next)，每批最多8单元，inspect_frame真实观察后立即保存，再取下一批。project_read(asset_overview,has_observations=false,kind=video)可找未观察来源，query会搜索已有有效观察；不要只用最先看过的几段素材轮播。每批后或apply前读storyboard_read(reuse)，核对原片重叠使用。单只外观不明不能猜产品型号；通用产品特写不能冒充实际佩戴/操作演示。'
SCOPE='调用者的工作决定，不是自动验收或听审证明；不得替代 workflow/delivery_check，也不关闭任何问题。current仅表示关联来源及选段未变化。'
INSTRUCTION=' 每解决一个局部问题（包括决定暂不修改）立即用progress_record记录key、phase、decision、basis和关联take_ids/asset_ids；存在的局部ASR证据用source_review_ids引用。不把ASR判断写成听审通过。progress_read及检查点保留这些决定；current=true且status=decided的事项，除非出现新的矛盾证据，不要从头重复调查，应执行next_action。来源/剪点变化的记录自动标为过期，须重新核对。笔记不能代替完成交付检查。'

INSTRUCTION+=VISUAL_INSTRUCTION

def folder(pid):return core.project_dir(pid)/'agent_progress'

def state(pid):
    path=folder(pid)/'notes.json'
    return json.loads(path.read_text('utf8')) if path.is_file() else {'version':1,'entries':[]}

def binding(p,tids,aids,rids,phase=None):
    if tids and not narration.draft_current(p,p.get('narration_draft')):raise ValueError('口播草案来源已变化')
    takes={t['take_id']:t for t in (p.get('narration_draft') or {}).get('takes',[])}
    assets={a['id']:a for a in p['assets']}
    if any(t not in takes for t in tids):raise ValueError('记录关联的选段不存在')
    if any(a not in assets for a in aids):raise ValueError('记录关联的素材不存在')
    result={'takes':{t:copy.deepcopy(takes[t]) for t in tids},'assets':{}}
    if tids or rids:
        _,fp,caps=narration.source_state(p)
        if not caps:raise ValueError('记录需要当前原始口播识别')
        result['narration']={'fingerprint':fp,'transcript_signature':narration.digest(caps)}
    for aid in aids:
        a=assets[aid]
        result['assets'][aid]={'fingerprint':core.fingerprint(a['path']),
                              'settings':{k:a.get(k) for k in ('path','excluded','log_profile','lut')}}
    result['reviews']={}
    for rid in rids:
        report=local.load(p,rid)
        if not tids or not any(takes[t]['source_start']<report['end'] and takes[t]['source_end']>report['start'] for t in tids):
            raise ValueError('局部复核未关联到记录中的选段')
        result['reviews'][rid]=narration.digest(report)
    if phase=='listening':result['inserts_signature']=narration.digest((p.get('narration_draft') or {}).get('inserts',[]))
    return result

def describe(p,row):
    out={k:copy.deepcopy(v) for k,v in row.items() if k!='binding'}
    if not row['take_ids'] and not row['asset_ids']:
        out.update(current=None,binding_status='unbound_plan')
        return out
    try:current=binding(p,row['take_ids'],row['asset_ids'],row['source_review_ids'],row['phase'])==row['binding']
    except (ValueError,OSError):current=False
    out.update(current=current,binding_status='current' if current else 'stale')
    return out

def read(args):
    with core.LOCK:
        p=core.get_project(args['project_id']);rows=state(p['id'])['entries']
        if args.get('key'):rows=[x for x in rows if x['key']==args['key']]
        if args.get('phase'):rows=[x for x in rows if x['phase']==args['phase']]
        offset=args.get('offset',0);limit=args.get('limit',8)
        items=[describe(p,row) for row in rows[offset:offset+limit]]
    return {'project_id':p['id'],'revision':p['revision'],'total':len(rows),'items':items,
            'next_offset':offset+len(items) if offset+len(items)<len(rows) else None,'scope':SCOPE}

def record(args):
    with core.TASK_LOCK,core.LOCK:
        p=core.get_project(args['project_id']);core.ensure_idle(p['id'])
        if args['expected_revision']!=p['revision']:raise ValueError('工程版本已变化，请读取当前版本')
        key=args['key']
        if not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}',key):raise ValueError('工作记录key格式无效')
        tids=args.get('take_ids',[]);aids=args.get('asset_ids',[]);rids=args.get('source_review_ids',[])
        if args['status']=='decided' and not tids and not aids:raise ValueError('decided记录必须关联实际选段或素材')
        for field in ('decision','basis'):
            if not args[field].strip():raise ValueError(field+'不能为空')
        bound=binding(p,tids,aids,rids,args['phase'])
        row={k:args.get(k,'') for k in ('key','phase','status','decision','basis','next_action')}
        row.update(id=core.uid(),project_id=p['id'],revision=p['revision'],created=core.now(),
                   author_run=getattr(core.AGENT_CONTEXT,'owner',None),take_ids=tids,asset_ids=aids,
                   source_review_ids=rids,binding=bound)
        data=state(p['id']);entries=data['entries'];existing=next((i for i,x in enumerate(entries) if x['key']==key),None)
        if existing is None and len(entries)>=200:raise ValueError('工作记录最多200项，请更新已有key')
        if existing is not None:entries.pop(existing)
        entries.append(row)
        # Audit first, then atomically replace the latest pointers. A failed save
        # never acknowledges the note and cannot erase the previous saved notes.
        core.write_json(folder(p['id'])/'history'/(row['id']+'.json'),row)
        core.write_json(folder(p['id'])/'notes.json',data)
        return {'project_id':p['id'],'revision':p['revision'],'entry':describe(p,row),'scope':SCOPE}

def checkpoint(p):
    rows=state(p['id'])['entries'];items=[];size=0
    for row in reversed(rows):
        item=describe(p,row)
        item={k:item[k] for k in ('key','phase','status','current','take_ids','asset_ids','decision','next_action')}
        cost=len(core.dump(item))
        if size+cost>10000:break
        items.insert(0,item);size+=cost
    return {'total':len(rows),'items':items,'omitted_count':len(rows)-len(items),
            'read_tool':'progress_read；可按key或phase读取完整依据，未展示的记录不等于待重做。','scope':SCOPE}
