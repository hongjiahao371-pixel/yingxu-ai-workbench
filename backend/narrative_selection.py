"""Source-time relevance and same-brief, render-first comparisons."""
from copy import deepcopy
import math
from . import auto_director as ad, story_review as story, aesthetic_review as visual
from . import revision_review as rr, continuity, source_reuse, visual_novelty, edit_craft


def relevance(cfg,u,s):
    """Primary, illustrative and untagged sources are distinct."""
    fps=cfg['fps'];lib=cfg['assets'];rows=[];den=num=0.;notes=[]
    for g in u.get('intent',[]):
        j=g['cue']
        rr.need(type(j)==int and 0<=j<len(u['cues']),'未知语句')
        a,b,title=u['cues'][j]
        target=set(g.get('direct',[]));context=set(g.get('support',[]))
        rr.need(0<=a<b<=u['frames'] and (target or context),'缺少语句用途')
        primary=extra=0;first=None
        for l,r,x in ad.spans(s['shots']):
            k,t,n,v,*_=x;asset=lib[k];roles=set(asset.get('roles',()))
            left,right=story._inside(asset,(l,r,x),fps)
            if not roles.intersection(target|context):continue
            valid=[]
            for role in roles.intersection(target):
                start,end=asset.get('role_bounds',{}).get(role,(None,None))
                if start is None:valid.append((left,right));continue
                rr.need(not asset.get('still') and asset['start']<=start<end<=asset['end'],'用途时段超出素材')
                valid.append((max(left,l+round((start-t)*fps/v)),min(right,l+round((end-t)*fps/v))))
            spans=[(max(a,p),min(b,q)) for p,q in valid if story._hits(a,b,p,q)]
            count=sum(q-p for p,q in edit_craft.merge(spans))
            primary+=count
            if spans and first is None:first=min(p for p,q in spans)-a
            if roles.intersection(context):extra+=max(0,story._hits(a,b,left,right)-count)
        if not target:notes.append(dict(frame=a,text='「'+title+'」缺直接实录，画面仅作示例'))
        w=float(g.get('weight',1))
        rr.need(math.isfinite(w) and 0<w<=4,'语句权重无效')
        late=max(0,first-round(.18*fps)) if first is not None else 0
        num+=w*max(0,primary+.55*extra-.35*late)
        den+=w*(b-a)
        rows.append(dict(cue=j,frame=a,frames=b-a,direct=primary,support=extra,delay=first,illustrative=not target))
        if target and primary<.62*(b-a):
            notes.append(dict(frame=a,text=f'「{title}」直接对应 {primary}/{b-a} 帧，辅助画面 {extra} 帧'))
    return dict(score=round(100*num/den,2) if den else None,cues=rows,notes=notes)


def moderate(costs,cfg,u,s,notes):
    m=relevance(cfg,u,s)
    notes.extend(m['notes'])
    if m['score'] is not None:costs['语义对应']=round(.42*(100-m['score']),3)
    for k,f in [('细节清晰度',.28),('画面信息',.4),('运镜衔接',.5),
                ('相邻照片节奏',.25),('照片停留',.4),('镜头辨认',.5)]:
        if k in costs:costs[k]*=f


def acceptable(cfg,u,a,b):
    if a==b:return True
    if u.get('locked') or a.get('locked') or (u.get('preserve_shots') and a['shots']!=b['shots']):return False
    def pins(s):
        return [(l,r,x) for l,r,x in ad.spans(s['shots']) if cfg['assets'][x[0]].get('locked')]
    if pins(a)!=pins(b):return False
    base=ad._row(cfg,u,a);trial=ad._row(cfg,u,b)
    if not ad._confirmed(base,u).issubset(ad._confirmed(trial,u)):return False
    if ad._record(trial,u)['errors']>ad._record(base,u)['errors']:return False
    old,new=[visual._cost(cfg,u,v) for v in (a,b)]
    for x,y in zip(old[3]['events'],new[3]['events'],strict=True):
        if any(x[k] and not y[k] for k in ('complete','entered','cleared')):return False
    for x,y in zip(base['events'],trial['events'],strict=True):
        if x['actual'] is not None and (y['actual'] is None or abs(y['delta'])>max(abs(x['delta']),min(2,u.get('motion_slack',0)))):return False
    def reading(s):return max((x[2] for x in s['shots'] if cfg['assets'][x[0]].get('reading')),default=0)
    if reading(b)<min(reading(a),round(cfg['fps']*3.5))-round(cfg['fps']*.08):return False
    m,n=[relevance(cfg,u,v) for v in (a,b)]
    for x,y in zip(m['cues'],n['cues'],strict=True):
        if x['direct']>=.7*x['frames'] and y['direct']<.4*x['frames']:return False
    return True


def _candidate(cfg,u,s,name,proof=None,section=None):
    facts=relevance(cfg,u,s);costs=visual._cost(cfg,u,s)[0]
    if proof is not None:
        rr.need(type(section['blocked'])==bool and math.isfinite(section['penalty']) and section['penalty']>=0,'成片检查结果无效')
    penalty=section['penalty'] if section else 0
    special={}
    if cfg.get('edition') in (40,41,42,43,44,45,46,47):
        from .cut_guard import details,rate
        profile=details(cfg,u,s)
        special['craft40']=profile
        costs['开场与对位']=rate(profile)
    if cfg.get('edition') in (41,42,43,44,45,46,47):
        from . import story_arc
        special['arc41']=story_arc.profile(cfg,u,s)
        costs['叙事落点']=special['arc41']['penalty']
    return dict(name=name,**special,**({'content':section['content']} if section and 'content'in section else {}),relevance=facts['score'],cues=facts['cues'],penalty=penalty,
        score=round(max(0.,100-sum(costs.values())-penalty),3),hash=proof['sha256'] if proof else '',
        plan=rr.digest(s),flags=section['flags'] if section else [],blocked=section['blocked'] if section else False)


def decide(cfg,plan,previous,legacy,opener=None):
    draft,report=visual.decide(cfg,plan,None,legacy)
    if cfg.get('edition') in (36,37,38,39,40,41,42,43,44,45,46,47):
        from .story_safety import bind
        if cfg['edition'] in (39,40,41,42,43,44,45,46,47):
            from . import editorial_balance as balance
            draft,notes=balance.refine(cfg,draft)
            if cfg['edition'] in (40,41,42,43,44,45,46,47):
                from .cut_guard import refine
                refine(cfg,draft,notes)
        traces={}
        if cfg['edition'] in (41,42,43,44,45,46,47):
            from .opening_trials import review
            traces=review(cfg,draft,notes,opener,plan)
        if cfg['edition'] in (43,44,45,46,47):
            from . import source_schedule, tutorial_clarity
            draft,scheduling=source_schedule.schedule(cfg,draft)
            if cfg['edition'] in (46,47):
                from . import quality46
                draft['segments'],allocated=quality46.schedule(cfg,draft['segments'])
                for dest,events in zip(scheduling,allocated,strict=True):
                    dest.extend(events)
            draft,tutorial=tutorial_clarity.improve(cfg,draft)
            for log,a,b in zip(notes,scheduling,tutorial,strict=True):log.extend(a+b)
        draft,report=bind(cfg,plan,draft,report)
        if cfg['edition'] in (46,47):
            quality46.decorate(cfg,draft,report,allocated)
        for i,trace in traces.items():report['sections'][i]['trials41']=trace
        if cfg['edition'] in (39,40,41,42,43,44,45,46,47):balance.annotate(report,notes)
        if cfg['edition']==47:
            from .minimax47 import annotate
            annotate(cfg,draft,report)
        report['source']=rr.digest(plan)
    report.update(engine="0."+str(cfg["edition"]),previous=rr.digest(previous) if previous else None,
                  scope='仅完成单稿纠错。初剪和复审均须渲染后再选。')
    for u,s,row in zip(cfg['units'],draft['segments'],report['sections'],strict=True):
        row['screening']=dict(stage='待渲染',winner='',reasons=['尚未比较两个成片'],
            candidates=[_candidate(cfg,u,s,'复审' if previous else '初剪')],final=None)
    return draft,report


def _verify(cfg,pair):
    from . import render_evidence
    plan,audit,path=pair
    rr.need(audit.get("engine")=="0."+str(cfg["edition"]) and audit.get('result')==rr.digest(plan),'候选方案不匹配')
    for u,s in zip(cfg['units'],plan['segments'],strict=True):
        rr.need(visual._valid(cfg,u,s),'候选超预算或已越界')
    proof=render_evidence.inspect(path,cfg,plan,audit)
    rr.need(proof['sha256']==audit['video'] and len(proof['sections'])==len(cfg['units']),'渲染证据与文件不符')
    if cfg.get('edition') in (36,37,38,39,40,41,42,43,44,45,46,47):
        from .story_safety import add_content
        add_content(cfg,plan,audit,path,proof)
    if cfg.get('edition') in (46,47):
        from .quality46 import evaluate_render
        evaluate_render(cfg,plan,proof,path)
    return proof


def preview(cfg,plan,report,path):
    proof=_verify(cfg,(plan,report,path))
    for u,s,row,m in zip(cfg['units'],plan['segments'],report['sections'],proof['sections'],strict=True):
        h=row['screening']
        rr.need(len(h['candidates'])==1,'候选数量不符')
        h['candidates']=[_candidate(cfg,u,s,h['candidates'][0]['name'],proof,m)]
        h.update(stage='待比较',reasons=['本稿已渲染，等待另一稿'])
    return proof


def _repeat(cfg,seq):
    vis=visual_novelty.measure(cfg,seq);rep=source_reuse.measure(cfg,seq)
    return [min(3,v['penalty']*.25+6*r['overlap_frames']/u['frames'])
            for v,r,u in zip(vis,rep,cfg['units'],strict=True)]


def choose(cfg,draft,revision,*,panel=None):
    """Each argument is (plan, corresponding verified report, rendered file)."""
    rr.need(cfg.get('edition') in (35,36,37,38,39,40,41,42,43,44,45,46,47),'需使用 0.35 至 0.47 的配置')
    pairs=draft,revision
    rr.need(revision[1].get('previous')==rr.digest(draft[0]),'复审未关联本轮初剪')
    proofs=[_verify(cfg,p) for p in pairs]
    rr.need(proofs[0]['size']==proofs[1]['size'],'两稿渲染规格不同')
    votes=panel.review(cfg,cfg['units'],[x[2] for x in pairs]) if panel and cfg['edition'] in (42,43,44,45,46,47) else None
    sections=[];options=[];eligible=[]
    for i,u in enumerate(cfg['units']):
        a,b=[p[0]['segments'][i] for p in pairs]
        cand=[_candidate(cfg,u,s,name,proof,proof['sections'][i]) for s,name,proof in zip((a,b),('初剪','复审'),proofs)]
        old,new=cand;why=[]
        rr.need(not (old['blocked'] and new['blocked']),f"第 {i+1} 段两稿均有严重异常，停止自动出片")
        allowed=[0,1]
        if not acceptable(cfg,u,a,b):
            allowed=[0];why.append('保护锁定、已通过的关键证据、动作或阅读时长')
        guard=[]
        if cfg['edition'] in (36,37,38,39,40,41,42,43,44,45,46,47):
            from .story_safety import guards
            guard=guards(cfg,u,a,b,old,new)
            if cfg['edition'] in (40,41,42,43,44,45,46,47):
                from .cut_guard import guard as protect
                guard.extend(protect(old,new))
            if cfg['edition'] in (41,42,43,44,45,46,47):
                from . import story_arc
                guard.extend(story_arc.protect(old,new))
            if guard:allowed=[0];why+=guard
        allowed=[q for q in allowed if not cand[q]['blocked']]
        rr.need(bool(allowed),f"第 {i+1} 段无法在保护条件内安全选稿")
        if old['blocked'] or new['blocked']:why.append('排除实测严重异常稿')
        if cfg['edition'] in (44,45,46,47):
            from .action_comparison import compare as confirmed_options
            safe,_=confirmed_options(u,cand,list(allowed))
            eligible.append(safe)
            if (u.get('opening')or {}).get('evidence'):
                from .opening_story import profile as evidence
                for c,seg in zip(cand,(a,b),strict=True):
                    c['story44']=evidence(cfg,u,seg)
        best=max(cand[q]['score'] for q in allowed)
        allowed=[q for q in allowed if cand[q]['score']>=best-1.5]
        sections.append(dict(guard=guard,stage='待合成',winner='',reasons=why,candidates=cand,final=None))
        if cfg['edition'] in (38,39,40,41,42,43,44,45,46,47):
            from .action_comparison import compare
            allowed, review = compare(u, cand, allowed)
            sections[-1]['action_review'] = review
            if review['applied']:
                why.append(review['summary'])
        if cfg['edition'] in (40,41,42,43,44,45,46,47) and len(allowed)==2 and a!=b and new['score']<old['score']-.2 and not old['blocked']:
            allowed=[0]
            why.append('复审没有实测增益，保留综合表现较好的初剪')
        if votes:
            from .performance_cut import ranked
            if (cfg['edition'] in (43,44,45,46,47) and len(allowed)==2 and u.get('tutorial_hints')
                    and votes[i][0]['total']==votes[i][1]['total']
                    and votes[i][1]['grades'][2]>=votes[i][0]['grades'][2]):
                from .tutorial_clarity import utility
                for v,c,seg in zip(votes[i],cand,(a,b),strict=True):
                    c['panel42']=v
                    c['tutorial43']=round(utility(cfg,u,seg),3)
                why.append('教程视觉同分，保留两个安全候选比较信息覆盖和跨段重复')
            else:
                allowed=ranked(allowed,cand,votes[i],why)
        options.append(allowed)
    # Bounded joint search over complete rendered sections, no new shots.
    beam=[(0,[],[])]
    for i,allowed in enumerate(options):
        trial=[]
        for value,order,seq in beam:
            for q in allowed:
                extended=seq+[pairs[q][0]['segments'][i]]
                sub=dict(cfg,units=cfg['units'][:i+1])
                repeat=_repeat(sub,extended)[-1]
                c=sections[i]['candidates'][q]
                merit=.22*c.get('tutorial43',0)
                trial.append((value+c['score']+merit-repeat+(.55 if q and cfg['edition'] not in (40,41,42,43,44,45,46,47) else 0),order+[q],extended))
        beam=sorted(trial,key=lambda x:(x[0],x[1]),reverse=True)[:32]
    _,order,chosen=beam[0]
    if cfg['edition'] in (44,45,46,47):
        from .continuity44 import choose as review_sequence
        order,chosen=review_sequence(cfg,pairs,sections,eligible,order)
        if cfg['edition'] in (46,47):
            from .continuity44 import within_limit
            from .quality46 import get_reference
            rr.need(within_limit(cfg,chosen,get_reference(cfg)),
                    '联合选稿超过参考片的相邻重放或全片重复上限')
    if cfg['edition'] in (43,44,45,46,47):
        from . import local_assembly
        for i,(q,u,screen) in enumerate(zip(order,cfg['units'],sections,strict=True)):
            source=[p[0]['segments'][i] for p in pairs]
            original=[p[1]['sections'][i] for p in pairs]
            chosen[i],screen['local43']=local_assembly.assemble(cfg,u,source,original,screen,q,acceptable)
            if cfg['edition'] in (46,47) and screen['local43']['changed']:
                from . import binding46
                def unsupported(seg):
                    return {v['label'] for v in binding46.inspect(cfg,u,seg) if v['state']!='supported'}
                if unsupported(chosen[i])-unsupported(source[q]):
                    chosen[i]=deepcopy(source[q])
                    label=screen['candidates'][q]['name']
                    screen['local43']=dict(changed=False,picture=label,sound=label,labels=label,
                        before=rr.digest(source[q]),after=rr.digest(source[q]),reason='新图注缺少当前画面支持，保留整段')
                    screen['reasons'].append(screen['local43']['reason'])
    result=deepcopy(dict(revision[0],segments=chosen))
    styles=[{k:pairs[q][0].get(k) for k in ('accent','font') if k in pairs[q][0]} for q in order]
    if any(s!=styles[0] for s in styles):result['section_styles']=styles
    elif styles:result.update(styles[0])
    _,report=rr.evaluate(cfg,result)
    report.update(engine="0."+str(cfg["edition"]),source=revision[1]['source'],previous=rr.digest(draft[0]),
                  scope='已比较两稿实片。需复查最终合成文件。')
    continuity.inspect(cfg,result,report)
    visual.inspect(cfg,result,report)
    for i,(q,screen,row,u,s) in enumerate(zip(order,sections,report['sections'],cfg['units'],chosen,strict=True)):
        old=deepcopy(pairs[q][1]['sections'][i])
        if 'trials41' in old:row['trials41']=old['trials41']
        if 'editorial39' in old:row['editorial39']=old['editorial39']
        c=screen['candidates'];screen['winner']=c[q]['name']
        screen['reasons'].append(f"初剪、复审的语句对应 {c[0]['relevance']} / {c[1]['relevance']}，实片扣分 {c[0]['penalty']} / {c[1]['penalty']}")
        if votes:
            val=c[q]['panel42']
            rec=row.setdefault('editorial39',{'summary':'成片视觉复评','items':[]})
            rec['items'].append(dict(kind='视觉复评',action='keep',frame=val['frame'],text=val['reason']))
        if cfg['edition'] in (44,45,46,47) and screen['continuity44']['changed']:
            pass
        elif c[0]['plan']==c[1]['plan']:screen['reasons'].append('两稿段落方案一致')
        elif len(options[i])==2:
            if cfg['edition'] in (38,39,40,41,42,43,44,45,46,47):
                screen['reasons'].append(('近分时结合全片重复实测，最终选用' if cfg['edition'] in (40,41,42,43,44,45,46,47) else '近分时兼顾全片重复和复审偏好，最终选用')+screen['winner'])
            else:screen['reasons'].append('近分时兼顾全片重复，优先保留作者复审')
        elif len(screen['reasons'])==1:screen['reasons'].append('取语句对应、可读性及成片联合评分更高的一稿')
        row.update(linkage=old.get('linkage',[]),screening=screen,decision='采用'+screen['winner'],narrative=old['narrative'],
                   changes=old['changes'],automation=old['automation'])
        row['aesthetics'].update(decision=row['decision'],reasons=screen['reasons'],candidates=2,
           previous=draft[1]['sections'][i]['aesthetics']['chosen'],proposed=revision[1]['sections'][i]['aesthetics']['chosen'])
        if cfg['edition'] in (43,44,45,46,47):
            local_assembly.annotate(row,screen,s)
        row['automation']['after']=ad._record(row,u)
    report['summary']['changes']=sum(len(r['changes']) for r in report['sections'])
    if cfg['edition'] in (46,47):
        from .quality46 import decorate
        decorate(cfg,result,report,[pairs[q][1]['sections'][i].get('quality46',{}).get('allocation',[])
                                    for i,q in enumerate(order)])
    if cfg['edition']==47:
        from .minimax47 import annotate
        sources=[]
        for i,q in enumerate(order):
            selected=[pairs[q][1]['sections'][i]]
            if sections[i]['local43']['labels']!=sections[i]['winner']:
                selected.append(pairs[1-q][1]['sections'][i])
            sources.append(selected)
        annotate(cfg,result,report,sources)
    return result,report


def finish(cfg,plan,report,path):
    proof=_verify(cfg,(plan,report,path))
    if cfg.get('edition') in (46,47):
        from .quality46 import conclude
        blocked=conclude(cfg,plan,report,proof)
        rr.need(not blocked,'合成成片未通过防退步复核。'+'。'.join(blocked))
    changes=[]
    for i,(row,s,m) in enumerate(zip(report['sections'],plan['segments'],proof['sections'],strict=True)):
        sc=row['screening']
        best=next(c for c in sc['candidates'] if c['name']==sc['winner'])
        if cfg.get('edition') not in (43,44,45,46,47):rr.need(best['plan']==rr.digest(s),'选稿后段落已变化')
        if cfg.get('edition') in (43,44,45,46,47):
            receipt=sc.get('local43',{})
            rr.need(receipt.get('after')==rr.digest(s) and receipt.get('before')==best['plan']
                    and receipt.get('picture')==sc['winner'],f"第 {i+1} 段组合与送审计划不符")
            if receipt.get('changed'):
                rr.need(not m['content'].get('missed') and not m['content'].get('conflicts'),
                        f"第 {i+1} 段组合后实测图注或画面未通过")
        rr.need(not m['blocked'] and m['penalty']<=best['penalty']+2,
                f"第 {i+1} 段合成后异常增加，需人工复查")
        if cfg['edition'] in (36,37,38,39,40,41,42,43,44,45,46,47):
            before=best['content'];after=m['content']
            rr.need(after['conflicts']<=before['conflicts'] and
                    not set(after['missed']).difference(before['missed']),f"第 {i+1} 段重合成后出现新增内容退步")
        patch = dict(stage='已复核', final={**m,'hash':proof['sha256']})
        if cfg['edition'] in (38,39,40,41,42,43,44,45,46,47):
            from .action_comparison import finish as check_actions
            patch['action_review'] = check_actions(cfg['units'][i],best,m['content'],sc.get('action_review'),i+1)
        changes.append((sc,patch))
    if cfg.get('edition') in (44,45,46,47):
        from .continuity44 import check_render
        check_render(cfg,plan,changes,path)
    for sc,patch in changes:sc.update(patch)
    return proof
