"""Programme-level edit pass. Each modification is bound to the selected, rendered plan."""
from copy import deepcopy
from . import auto_director as ad, revision_review as rr, story_review as story
from . import action_flow, emotion_curve, source_reuse


def _check(cfg,u,base,new):
    rr.need(not u.get('locked') or base==new,'锁定段落不可改动')
    rr.need(base['id']==new['id'] and len(new['shots'])<=cfg.get('max_shots',6),'段落或镜头数变化超出限制')
    rr.need(sum(x[2]for x in new['shots'])==u['frames'],'段长变化')
    rr.need(all(x[0] in cfg['assets'] and x[0] not in u.get('forbid',[]) and
        x[2]>=cfg.get('min_frames',1) and .6<=x[3]<=2.5 for x in new['shots']),'素材权限、最短镜长或速度不符合要求')
    rr.need(len(new.get('dips',[]))<=2 and len(new.get('fx',[]))<=3,'音频预算超限')
    if base==new:return True
    a,b=ad._row(cfg,u,base),ad._row(cfg,u,new)
    return (ad._confirmed(a,u).issubset(ad._confirmed(b,u)) and
        ad._record(b,u)['errors']<=ad._record(a,u)['errors'] and
        all(x['actual'] is None or (y['actual'] is not None and abs(y['delta'])<=abs(x['delta']))
            for x,y in zip(a['events'],b['events'])))


def inspect(cfg,plan,report):
    """Read-only counterpart for already rendered material."""
    reps=source_reuse.measure(cfg,plan['segments'])
    for u,s,row,rep in zip(cfg['units'],plan['segments'],report['sections'],reps,strict=True):
        row['continuity']=dict(action=action_flow.inspect(cfg,u,s),
            emotion=emotion_curve.inspect(cfg,u,s),reuse=rep)
    return report


def measure(cfg,plan,report,beds,voices,mixes):
    rr.need(report.get('result')==rr.digest(plan),'曲线分析需要对应的剪辑方案')
    for u,s,row,b,v,m in zip(cfg['units'],plan['segments'],report['sections'],beds,voices,mixes,strict=True):
        row['continuity']['emotion']['measured']=emotion_curve.measure(cfg,u,s,b,v,m)
    return report


def decide(cfg,plan,previous,legacy):
    base,audit=story.decide(cfg,plan,previous,legacy)
    data=deepcopy(base);notes=[]
    for u,seg in zip(cfg['units'],data['segments']):
        a=action_flow.inspect(cfg,u,seg);e=emotion_curve.inspect(cfg,u,seg)
        edits=[]
        if not u.get('locked'):
            if u.get('action_windows'):
                trial,detail=action_flow.refine(cfg,u,deepcopy(seg))
                if trial!=seg and _check(cfg,u,seg,trial):
                    for left,right,x in ad.spans(trial['shots']):
                        if x[0] in {event[0]for event in u.get('events',[])}:
                            edits.append(ad.edit('动作衔接',left,f'{x[0]} 原片 {x[1]:.3f} 秒起，{x[3]:.3f} 倍，保留至第 {right-1} 帧'))
                    seg=trial
                a=action_flow.inspect(cfg,u,seg)
            if u.get('emotion'):
                trial,detail=emotion_curve.refine(cfg,u,deepcopy(seg))
                if _check(cfg,u,seg,trial):
                    if trial!=seg:edits.extend(detail.get('edits') or [ad.edit('情绪曲线',0,detail['summary'])])
                    seg,e=trial,detail
        data['segments'][len(notes)]=seg
        notes.append((a,e,edits))
    data['segments'],reuse=source_reuse.refine(cfg,data['segments'])
    _,report=rr.evaluate(cfg,data)
    report.update(engine='0.33',source=rr.digest(plan),previous=rr.digest(previous)if previous else None,
        scope='先比较整段方案，再核对完整动作、音乐曲线和全片用料。已知时刻依赖原片标注，声音需结合导出分轨复核。')
    for j,(u,old,new,initial,row,rep) in enumerate(zip(cfg['units'],base['segments'],data['segments'],
                                      audit['sections'],report['sections'],reuse,strict=True)):
        rr.need(_check(cfg,u,old,new),'整段修订使先前通过的关键证据丢失')
        act,emo,edits=notes[j]
        row['continuity']=dict(action=act,emotion=emo,reuse=rep)
        narrative=deepcopy(initial['narrative'])
        automation=deepcopy(initial['automation'])
        edits.extend(rep.get('edits',[]))
        if new!=old:
            score,flags,hits=story._facts(cfg,u,new)
            reasons='、'.join(dict.fromkeys(z['kind']for z in edits))
            choices=narrative['choices']
            selected=next(v for v in choices if v['selected'])
            selected['selected']=False
            existing=next((v for v in choices if v['sha256']==rr.digest(new)),None)
            if existing is None:
                existing=dict(name='全片复核',plan=deepcopy(new),sha256=rr.digest(new),
                             score=round(max(0,100-score),2),reason='按全片约束复核，'+reasons)
                choices.append(existing)
            existing['selected']=True
            narrative.update(flags=flags,cues=hits,summary=f"比较 {len(choices)} 案 · 采用{existing['name']} · {reasons}")
        automation['edits'].extend(edits)
        automation['after']=ad._record(row,u)
        automation['section_plans']=len(narrative['choices'])
        automation['candidates']+=rep['trials']
        automation['remaining']=[i['text'] for i in row['issues']]+[f['detail'] for item in [narrative,act,emo,rep] for f in item['flags']]
        automation['remaining']+=[n['text'] for t in row['craft'].values() for n in t['notes'] if n['level']=='review']
        automation['status']='review' if automation['remaining'] else 'repaired' if automation['edits'] else 'kept'
        row.update(automation=automation,narrative=narrative,changes=[x['text']for x in automation['edits']],
                   decision='锁定' if u.get('locked') else '自动修订' if automation['edits'] else '保留')
    report['summary']['changes']=sum(len(x['changes'])for x in report['sections'])
    return data,report
