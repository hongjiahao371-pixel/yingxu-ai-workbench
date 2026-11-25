"""Bound, local review progress for resumed/compacted export tasks.

No new model call, diagnostic receipt, disposition or quality approval is made.
"""
import json
from . import core,delivery,agent_finish_checks,diagnostic_review


def pending_batch(project,view,limit=5,max_chars=12000):
    pending=[r for r in view['items'] if r['status'] in diagnostic_review.ACTIONABLE]
    rows=[]
    for row in pending[:limit]:
        if len(core.dump(rows+[row]))>max_chars:break
        rows.append(row)
    return {'revision':view['revision'],'review_revision':view['review_revision'],
        'snapshot':view['snapshot'],'items':rows,'remaining':len(pending)-len(rows),
        'full_batch_read':{'tool':'diagnostic_read','arguments':{
            'project_id':project['id'],'status':'actionable','offset':0,'limit':limit}},
        'note':'这是当前尚未保存有效判断的具体候选。先对本批记录有依据的判断，或只取得缺少的特定依据，再取下一批；已读完的全套检查不要从头重复读取。不修改、超出修改范围或未听审必须保留未解决状态。此摘要不补记检查阅读回执。'}


def observations(run,project,latest,limit=12):
    if not latest:return []
    from . import agent_history
    proofs={e['id']:e for e in delivery.state(project['id'])['evidence']
            if e['kind']=='frame' and e['export_id']==latest['id']
            and delivery.evidence_current(project,e)}
    observed=set(run.get('visually_observed_evidence',[]));rows=[];seen=set()
    for step in reversed(run.get('history_steps',[])):
        if step['tool']!='inspect_frame' or not step['succeeded']:continue
        try:
            data=json.loads((agent_history.folder(run['id'])/f"step_{step['index']:06d}.json").read_text('utf8'))
        except (OSError,ValueError):continue
        result=data.get('result',{});ident=result.get('evidence_id')
        if ident not in proofs or ident not in observed or ident in seen:continue
        text=result.get('visual_review','')
        if not text:continue
        seen.add(ident)
        rows.append({'evidence_id':ident,'export_id':latest['id'],'seconds':proofs[ident]['start'],
            'question':str(data.get('arguments',{}).get('question',''))[:200],
            'observation_excerpt':text[:450],'observation_truncated':len(text)>450,
            'full_observation':{'tool':'agent_history_read','arguments':{
                'project_id':project['id'],'run_id':run['id'],'section':'result','step':step['index']}}})
        if len(rows)>=limit:break
    return list(reversed(rows))


def snapshot(run,project,workflow):
    report=agent_finish_checks.report(run,project,workflow)
    run['finish_checks']=report
    view=diagnostic_review.view(project)
    saved=[r for r in view['items'] if r.get('decision_current') and r['status'] in ('deferred','not_an_error')]
    saved.sort(key=lambda r:r['decision']['created'])
    latest=workflow.get('latest_export')
    return {'current_checks':report,'pending_batch':pending_batch(project,view),
        'recorded_decisions':[{'id':r['id'],'check':r['check'],'status':r['status'],
            'note':r['decision']['note'][:220],'note_truncated':len(r['decision']['note'])>220,
            'start':r['candidate'].get('start'),'end':r['candidate'].get('end')} for r in saved[-12:]],
        'recorded_decisions_total':len(saved),'recorded_decisions_omitted':max(0,len(saved)-12),
        'observed_export_frames':observations(run,project,latest),
        'next_steps':report['pending'],
        'note':'从 current_checks 的未读页及 diagnostic_read(status=actionable) 接续。已保存判断或已解读帧可从历史取回具体依据；除非发现矛盾或新问题，不从头重复抽帧。仅保留最多12项近期记录，未列出的历史记录不等于尚未执行。deferred 仍未解决；读取、观察与记录均不代表质量通过。'}
