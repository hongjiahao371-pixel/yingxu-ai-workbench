"""Small, source-bound repair packets; no model decisions or project mutations."""
from __future__ import annotations
import copy
from . import core,narration,narration_local_review as local


def review_index(p):
    """Current evidence only. Existing reports survive model context compaction."""
    rows=[]
    for path in sorted(local.folder(p['id']).glob('*.json')):
        try:r=local.load(p,path.stem)
        except (ValueError,OSError):continue
        rows.append({'review_id':r['id'],'start':r['start'],'end':r['end'],
                     'segment_count':len(r['captions'])})
    return rows


def read(args):
    p=core.get_project(args['project_id']);draft=p.get('narration_draft')
    if not narration.draft_current(p,draft):raise ValueError('没有当前来源的口播草案')
    takes=draft['takes'];tid=args.get('take_id')
    index=next((i for i,t in enumerate(takes) if t['take_id']==tid),None)
    if index is None:raise ValueError('take_context 需要现有 take_id')
    take=takes[index];start=args.get('start',max(0,take['source_start']-1))
    start=narration.number(start,0,draft['source_duration'],'局部取证起点')
    seconds=narration.number(args.get('seconds',min(12,draft['source_duration']-start)),.2,30,'局部取证时长')
    end=min(start+seconds,draft['source_duration'])
    rid=args.get('review_id')
    report=local.load(p,rid) if rid else None
    if report and (report['start']>=end or report['end']<=start):raise ValueError('所选复核与取证窗口没有交集')
    candidates=[x for x in review_index(p) if x['start']<end and x['end']>start]
    _,fp,original=narration.source_state(p)
    evidence=report['captions'] if report else original
    rows=[]
    for c in evidence:
        if c['start']>=end or c['end']<=start:continue
        words=[[w['start'],w['end'],w['text']] for w in c.get('words',[]) if w['start']<end and w['end']>start]
        rows.append({'id':c.get('id'),'start':c['start'],'end':c['end'],
                     'text':c['text'],'words':words})
    nearby=takes[max(0,index-1):index+2]
    overlaps=[t for t in takes if t['source_start']<end and t['source_end']>start and t not in nearby]
    return {'project_id':p['id'],'revision':p['revision'],'draft_id':draft['id'],
            'take_index':index,'take':copy.deepcopy(take),
            'previous_take':copy.deepcopy(takes[index-1]) if index else None,
            'next_take':copy.deepcopy(takes[index+1]) if index+1<len(takes) else None,
            'other_overlapping_takes':copy.deepcopy(overlaps),
            'window':[start,end],'source_fingerprint':fp,'transcript_signature':narration.digest(original),
            'evidence_basis':'local_review' if report else 'original_transcript',
            'review_id':rid,'review_bounds':[report['start'],report['end']] if report else None,
            'available_reviews':candidates,'segments':rows,'word_columns':['start','end','text'],
            'word_timing_candidates':local.timing_candidates(evidence,start,end),
            'scope':'单段剪辑证据，不是自动选段或听审。先按此包修一个问题再继续，避免堆叠全篇逐字数组。',
            'patch_rules':['已有 take 用原 take_id/sentence_id 更新；不要复用别段 sentence_id。',
                           '更新现有 take 不传 after_take_id 可保留位置；只有插入/明确调序才传。',
                           '使用局部复核时，整段必须在 review_bounds 内，并填 source_review_id 与 reason。',
                           '长 take 超出复核窗口时应扩大局部复核（最多30秒）或依据各自证据拆段；不能忽略剩余原音。',
                           '新拆段使用新的 sentence_id；必要时局部读取邻段检查文字和重叠。',
                           '异常单字长时可能吞掉了重录。与剪后ASR冲突时，用更短且互不重叠的窗口分别复核；不能凭本包只写一遍声称慢读误判。']}
