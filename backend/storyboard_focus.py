"""Bounded next-shot batches and measured source reuse, never semantic approval."""
from __future__ import annotations
import copy
from . import core,storyboard as sb

def next_batch(p,rows,status,limit=5):
    saved=(p.get('storyboard') or {}).get('assignments',{});assets={a['id']:a for a in p['assets']}
    pending=[]
    for u in rows:
        assignment=saved.get(u['id']);valid=False
        if assignment and not status['stale'] and not status['timeline_changed']:
            try:sb.validate_assignment(p,u,assignment,assets,True);valid=True
            except ValueError:pass
        if not valid:pending.append(u)
    return {'project_id':p['id'],'revision':p['revision'],'basis':sb.basis(p),
            'total':len(rows),'assigned':len(rows)-len(pending),'remaining':len(pending),
            'stale':status['stale'],'timeline_changed':status['timeline_changed'],
            'items':copy.deepcopy(pending[:min(limit,8)]),
            'scope':'下一批真实未分配/失效单元；每批观察并保存，再请求next。不先加载全片。text跨单元重复不等于口播重复。',
            'next_action':'先检查候选的真实画面，来源身份不明不能按颜色猜型号；完成这一批storyboard_assign后继续next。' if pending else '全部单元已保存；检查reuse与实际画面语义后再apply。'}

def union_length(ranges):
    merged=[]
    for a,b in sorted(ranges):
        if merged and a<=merged[-1][1]:merged[-1][1]=max(b,merged[-1][1])
        else:merged.append([a,b])
    return sum(b-a for a,b in merged)

def reuse(p,rows,args):
    saved=(p.get('storyboard') or {}).get('assignments',{});assets={a['id']:a for a in p['assets']};groups={};invalid=[]
    observed=sb.observations(p)
    for u in rows:
        a=saved.get(u['id'])
        if not a:continue
        try:sb.validate_assignment(p,u,a,assets,True)
        except ValueError as exc:
            invalid.append({'unit_id':u['id'],'reason':str(exc)});continue
        groups.setdefault(a['asset_id'],[]).append({'unit_id':u['id'],'start':u['start'],'end':u['end'],
                'source_in':a['source_in'],'source_out':a['source_in']+u['duration'],'kind':u['kind']})
    items=[]
    for aid,selections in groups.items():
        if len(selections)<2:continue
        a=assets[aid];static=a['kind']=='image';total=sum(x['end']-x['start'] for x in selections)
        unique=None if static else union_length([(x['source_in'],x['source_out']) for x in selections])
        fp=core.fingerprint(a['path'])
        samples=[o for o in observed if o['asset_id']==aid and o['fingerprint']==fp]
        items.append({'asset_id':aid,'name':a['name'],'kind':a['kind'],'uses':len(selections),
                      'selected_seconds':round(total,3),'unique_source_seconds':None if static else round(unique,3),
                      'overlap_reuse_seconds':None if static else round(max(0,total-unique),3),
                      'observation_count':len(samples),'selections':selections[:12],
                      'omitted_selections':max(0,len(selections)-12),
                      'selection_detail':'storyboard_read(section=units)按next_offset分页，assignment.asset_id匹配本项；完整分配保留在工程中。'})
    items.sort(key=lambda x:(-(x['overlap_reuse_seconds'] or 0),-x['uses'],x['asset_id']))
    offset=args.get('offset',0);limit=min(args.get('limit',6),10);page=[]
    for item in items[offset:offset+limit]:
        if page and len(core.dump(page+[item]))>11000:break
        page.append(item)
    end=offset+len(page)
    return {'project_id':p['id'],'revision':p['revision'],'basis':sb.basis(p),
            'total':len(items),'items':page,'next_offset':end if end<len(items) else None,
            'invalid_count':len(invalid),'invalid_examples':invalid[:8],
            'scope':'按当前选段测量重复使用的原片区间，不等于一定选错；同一产品不同细节可合理复用。没有观察记录不能声称已看过，单帧不能证明整段语义/运动正确。',
            'read_more':'project_read(asset_overview,has_observations=false,kind=video)可找尚未观察的素材；query同时搜索有效视觉观察。'}
