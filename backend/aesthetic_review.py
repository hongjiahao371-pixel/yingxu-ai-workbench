"""Second-pass comparison of edits, independent of model identity and past ratings.

All changes stay within a single take or this editor's own previous cut. Scores
are within-section heuristics. The timebase is the timeline fps, not source fps.
"""
from copy import deepcopy
from . import auto_director as ad, action_flow, continuity, revision_review as rr
from . import story_review as story, source_reuse, visual_novelty, emotion_curve


def _cost(cfg,u,s):
    fps=cfg['fps']; lib=cfg['assets']
    story_loss,flags,hits=story._facts(cfg,u,s)
    items=list(ad.spans(s['shots']))
    notes=[]; costs={}
    def add(k,p,f,text):
        if p>.01:
            costs[k]=costs.get(k,0)+p
            notes.append(dict(frame=int(f),text=text))
    if story_loss:
        costs['叙事与声音']=story_loss
        notes.extend(dict(frame=q['frame'],text=q['detail']) for q in flags)
    still_run=[]
    for i,(l,r,x) in enumerate(items):
        key,t,n,v,move,tr=x
        asset=lib[key];dur=n/fps
        if asset.get('reading'):
            want=asset.get('read_seconds',min(3.5,u['frames']/fps*.68))
            add('正文阅读',max(0,want-dur)*5.5,l,f'正文仅 {dur:.2f} 秒，核对末行能否读完')
        elif asset.get('still') and not u.get('montage'):
            visible=dur-(6 if tr=='fade' else 3 if tr=='snap' else 0)/fps
            quick=min(1.24,.45*u['frames']/fps)
            add('照片辨认',max(0,quick-visible)*17,l,f'{key} 除去切入只留 {visible:.2f} 秒')
            add('照片停留',max(0,dur-3.35)*(3 if move in ('in','out') else 5),l,f'{key} 停留 {dur:.2f} 秒，核对是否在等下一句')
            if still_run:
                old=still_run[-1]
                ratio=max(dur,old)/min(dur,old)
                add('相邻照片节奏',min(9,max(0,ratio-2.1)*3),l,f'前后两张照片各 {old:.2f}、{dur:.2f} 秒')
            still_run.append(dur)
        else:
            if not u.get('events') and not u.get('montage'):
                add('镜头辨认',max(0,.76-dur)*9,l,f'{key} 仅 {dur:.2f} 秒，核对首次出现能否辨认')
            if not u.get('montage'):
                limit=1.23 if u.get('events') else 1.35
                add('动作速度',max(0,v-limit)**2*31,l,f'{key} 以 {v:g} 倍播放，核对动作是否自然')
            if asset.get('visual',{}).get('soft') and not (cfg.get('edition') in (35,36,37,38,39,40,41,42,43,44,45,46,47) and asset.get('screen')):
                soft=sum(story._hits(t,t+n*v/fps,a,b)*fps/v for a,b in asset['visual']['soft'])
                add('细节清晰度',min(7,soft/n*12),l,f'{key} 约 {round(soft)} 帧落在细节偏弱区')
        if not asset.get('still') or asset.get('reading'):still_run=[]
        if i and not u.get('events') and not u.get('montage'):
            y=items[i-1][2]; prev=lib[y[0]]
            if prev.get('roles') and set(prev['roles'])==set(asset.get('roles',[])) and move==y[4] and not asset.get('still'):
                add('画面信息',1.6,l,'相邻镜头用途与运镜相同，是否增加了信息？')
            if {y[4],move}=={'in','out'} and min(n,y[2])/fps<1.7:
                add('运镜衔接',2,l,'短镜头连续推拉，核对视线是否稳定')
    for a,b,place,kind,text in s.get('labels',[]):
        chars=rr.clean(text)
        want=min(2.1,.28+len(chars)*.14)
        add('图注阅读',max(0,want-(b-a)/fps)*6,a,'图注停留过短，检查能否一次读完')
        if len(chars)>1 and any(chars in rr.clean(c) and story._hits(a,b,l,r) for l,r,c in u['cues']):
            add('画面信息',3,a,'额外图注重复当前口播')
    for m in u.get('emotion',[]):
        if m['type']!='quiet' or not (s.get('music') or [0])[0]:continue
        a,b=m['range']
        for l,r,db in s.get('dips',[]):
            if story._hits(l,r,a,b):
                add('情绪收放',max(0,abs(db)-abs(m.get('db',-10))-3)*.6,l,'配乐收低明显，回听转折是否断开')
    action=action_flow.inspect(cfg,u,s)
    for e in action['events']:
        if not e['complete']:add('动作完整',15,e['target'],e['word']+' 的起势或收尾不完整')
        elif e['delta']:add('动作时机',.28*abs(e['delta']),e['actual'],f"{e['word']} 接触与报读相差 {e['delta']:+d} 帧")
    if cfg.get('edition') in (35,36,37,38,39,40,41,42,43,44,45,46,47):
        from .narrative_selection import moderate
        moderate(costs,cfg,u,s,notes)
    return costs,notes,hits,action


def _profile(cfg,u,s,index,repeats,local):
    costs,notes,_,_=local
    costs=costs.copy();notes=notes.copy()
    if index['penalty']:
        costs['近似构图']=index['penalty']
        spans=list(ad.spans(s['shots']))
        for p in index['pairs'][:3]:
            notes.append(dict(frame=spans[p['shot']][0],text=f"与第 {p['prior_section']+1} 段第 {p['prior_shot']+1} 镜构图相近，回看是否有新信息"))
    if repeats['overlap_frames']:
        costs['同源复用']=min(8,14*repeats['overlap_frames']/u['frames'])
    if cfg.get('edition') in (35,36,37,38,39,40,41,42,43,44,45,46,47):
        for key in ('近似构图','同源复用'):
            if key in costs:costs[key]*=.32
    return dict(score=round(max(0,100-sum(costs.values())),2),sha256=rr.digest(s),
                penalties={k:round(v,2) for k,v in costs.items()},notes=notes,novelty=index)


def _shift(cfg,u,s):
    """Try alternate boundaries on adjacent shots. Keep the outer source endpoints."""
    fps=cfg['fps']; minimum=cfg.get('min_frames',15)
    seq=list(ad.spans(s['shots']))
    for i,(a,b,x) in enumerate(seq[:-1]):
        _,c,y=seq[i+1]
        left=cfg['assets'][x[0]];right=cfg['assets'][y[0]]
        if left.get('locked') or right.get('locked'):continue
        if not (left.get('still') or right.get('still') or min(x[2],y[2])<fps*.8):continue
        cuts={a+round(fps*1.4),c-round(fps*1.4),(a+c)//2}
        cuts.update(j for j,_,_ in u.get('cues',[]) if a<j<c)
        for k in sorted(cuts):
            if k==b or min(k-a,c-k)<minimum:continue
            cand=deepcopy(s);l,r=cand['shots'][i:i+2]
            l[2]=k-a;r[2]=c-k
            if not right.get('still'):r[1]=round(y[1]+(k-b)*y[3]/fps,6)
            if any(not lib.get('still') and (q[1]<lib['start'] or q[1]+q[2]*q[3]/fps>lib['end']+.000001)
                   for q,lib in [(l,left),(r,right)]):continue
            yield '调整相邻镜长',cand


def _gentle(cfg,u,s):
    # Only for explicitly flexible word anchors, never for frame-locked actions.
    allowed=min(int(u.get('motion_slack',0)),u.get('tolerance',3),2)
    if allowed<=0:return
    events=action_flow.inspect(cfg,u,s)['events']
    if len(events)<2 or not all(e['complete'] for e in events):return
    for i,(x,y) in enumerate(zip(events,events[1:])):
        if x['end_frame']!=y['start_frame'] or max(x['speed'],y['speed'])<1.4:continue
        for d in range(1,allowed+1):
            marks=deepcopy(u['events'])
            for e,off in [(x,-d),(y,d)]:
                j=next(m for m,z in enumerate(marks) if z[0]==e['asset'] and z[1]==e['at'])
                marks[j]=[*marks[j][:2],e['target']+off,marks[j][3]]
            if any(not 0<=m[2]<u['frames'] for m in marks):continue
            t,_=action_flow.refine(cfg,dict(u,events=marks),s)
            yield '平衡动作速度',t


def _alternatives(cfg,u,s):
    if u.get('locked') or u.get('preserve_shots') or s.get('locked'):return
    if u.get('events'):
        yield from _gentle(cfg,u,s)
        return
    if not u.get('montage'):yield from _shift(cfg,u,s)
    for i,(a,b,x) in enumerate(ad.spans(s['shots'])):
        key,t,n,v,move,tr=x
        src=cfg['assets'][key]
        if src.get('locked'):continue
        if not src.get('still') and v>1.35 and not u.get('montage'):
            z=deepcopy(s);z['shots'][i][3]=1.
            yield '恢复正常速度',z
        if src.get('reading') and (move!='still' or tr!='cut'):
            z=deepcopy(s);z['shots'][i][4:]=['still','cut']
            yield '稳定阅读画面',z
        if not u.get('recall') or src.get('reading') or src.get('screen') or src.get('repeatable') or key in u.get('reuse_ok',[]):continue
        for k in sorted(set(u.get('alternates',[]))&set(cfg['assets'])):
            alt=cfg['assets'][k]
            if k==key or k in u.get('forbid',[]) or alt.get('locked') or alt.get('screen'):continue
            if alt.get('preview_ok',True)!=src.get('preview_ok',True):continue
            if not set(alt.get('roles',[]))&set(src.get('roles',[])):continue
            q=ad._fit(k,n,cfg,story._range(alt))
            if not q:continue
            q[4:]=x[4:]
            z=deepcopy(s);z['shots'][i]=q
            yield '同主题换镜',z

def _valid(cfg,u,s):
    if u['id']!=s.get('id') or not 1<=len(s['shots'])<=cfg.get('max_shots',6):return False
    if sum(x[2] for x in s['shots'])!=u['frames']:return False
    if any(len(s.get(k,[]))>cap for k,cap in [('fx',3),('labels',3),('focus',3),('dips',2)]):return False
    for key,t,n,v,m,tr in s['shots']:
        a=cfg['assets'].get(key)
        if not a or key in u.get('forbid',[]) or n<cfg.get('min_frames',1) or not .6<=v<=2.5:return False
        if a.get('still') and (t or v!=1):return False
        if not a.get('still') and (t<a['start'] or t+n*v/cfg['fps']>a['end']+1e-5):return False
    return True


def _pass(cfg,u,old,new,base,trial,first,other):
    """Reject loss of known evidence even if the weighted sum would improve."""
    if old==new:return True
    if u.get('locked') or old.get('locked'):return False
    if u.get('preserve_shots') and old['shots']!=new['shots']:return False
    if not ad._confirmed(base,u).issubset(ad._confirmed(trial,u)):return False
    if any(b>a for a,b in zip(base['after'][:2],trial['after'][:2])):return False
    slack=min(2,u.get('motion_slack',0),u.get('tolerance',3))
    for a,b in zip(base['events'],trial['events']):
        if a['actual'] is not None and (b['actual'] is None or abs(b['delta'])>max(abs(a['delta']),slack)):return False
    for a,b in zip(first[3]['events'],other[3]['events']):
        if any(a[k] and not b[k] for k in ('complete','entered','cleared')):return False
    # Don't pay for better pacing with lost continuous evidence or a late reveal.
    tol=round(cfg['fps']*.10)
    for a,b in zip(first[2],other[2]):
        if a['covered']-b['covered']>tol or b['delay']-a['delay']>tol:return False
    for a,b in zip(base['craft']['timing']['matches'],trial['craft']['timing']['matches']):
        if a['longest']>b['longest']+tol:return False
    reading=lambda s:max((x[2] for x in s['shots'] if cfg['assets'][x[0]].get('reading')),default=0)
    if reading(new)<min(reading(old),round(cfg['fps']*3.5))-tol:return False
    return True


def _summaries(cfg,segments,cache):
    vis=visual_novelty.measure(cfg,segments)
    rep=source_reuse.measure(cfg,segments)
    return [_profile(cfg,u,s,v,r,cache(j,s)[1]) for j,(u,s,v,r) in
            enumerate(zip(cfg['units'],segments,vis,rep,strict=True))]


def inspect(cfg,plan,report):
    """Read-only audit, including CLI use without --auto."""
    rr.need(report.get('result')==rr.digest(plan),'审片方案与输入不符')
    profiles=_summaries(cfg,plan['segments'],lambda j,s:(None,_cost(cfg,cfg['units'][j],s)))
    for row,p in zip(report['sections'],profiles,strict=True):
        row['aesthetics']=dict(decision='仅分析',chosen=p,proposed=p,previous=None,reasons=['未改动时间线'],candidates=1)
    return report


def decide(cfg,plan,previous,legacy):
    # Score the revision without giving its proposer the previous plan as a
    # shortcut. The previous plan competes intact only after that independent pass.
    light={k:v for k,v in cfg.items() if k!='novelty'}
    if previous is not None:rr.need(len(previous['segments'])==len(cfg['units']),'初剪段数不一致')
    for u in cfg['units']:
        rr.need(type(u.get('motion_slack',0))==int and 0<=u.get('motion_slack',0)<=2,'动作余量须为 0 至 2 帧')
    candidate,source=continuity.decide(light,plan,None,legacy)
    proposed=candidate['segments']
    selected=deepcopy(proposed)
    priors=previous['segments'] if previous else [None]*len(selected)
    cache={}
    def facts(i,s):
        h=i,rr.digest(s)
        if h not in cache:
            u=cfg['units'][i];cache[h]=ad._row(light,u,s),_cost(light,u,s)
        return cache[h]
    before=_summaries(cfg,proposed,facts)
    # Use the same surrounding shots for every head-to-head comparison.
    def evaluate(i,s):
        seq=selected.copy();seq[i]=s
        return _summaries(cfg,seq,facts)
    summary=[];traces=[]
    for i,(u,old,prior,r) in enumerate(zip(cfg['units'],proposed,priors,source['sections'],strict=True)):
        rr.need(_valid(cfg,u,old),'修订超出素材或段落限制')
        locked=u.get('locked') or old.get('locked')
        seen=set();rejected=[];tally=[]
        def allowed(a,b):
            return _pass(cfg,u,a,b,facts(i,a)[0],facts(i,b)[0],facts(i,a)[1],facts(i,b)[1])
        use_prior=False
        if prior is not None and not locked:
            rr.need(_valid(cfg,u,prior),'初剪素材、段落或预算与本轮不符')
            prior_row=facts(i,prior)[0]
            use_prior=not prior_row['after'][0] and (u.get('recall') or
                {x[0] for x in prior['shots']}<={x[0] for x in plan['segments'][i]['shots']})
        baseline=evaluate(i,old)
        prev=evaluate(i,prior) if use_prior else None
        if use_prior and u.get('preserve_shots') and prior['shots']!=old['shots']:
            prev=None;use_prior=False
        # If the submitted timing was safe, do not lose it for a small
        # difference in a style heuristic. Preserve technical and audio fixes.
        soft=cfg.get('edition') in (35,36,37,38,39,40,41,42,43,44,45,46,47)
        if soft and not locked and not u.get('events'):
            from .narrative_selection import acceptable
            original=dict(old,shots=deepcopy(plan['segments'][i]['shots']))
            if (_valid(cfg,u,original) and acceptable(cfg,u,old,original)
                and not ad._record(facts(i,original)[0],u)['errors']
                and evaluate(i,original)[i]['score']+2.5>=baseline[i]['score']):
                prior=original;prev=evaluate(i,original);use_prior=True
        anchor=prior if use_prior else old
        benchmark=prev or baseline
        def total(profiles):
            return profiles[i]['score']+sum(p['score'] for p in profiles[i+1:])
        winner=anchor;name=('保留提交剪点' if soft else '本人初剪') if use_prior else '修订提案'
        best=total(benchmark)
        def consider(label,s):
            nonlocal winner,name,best
            h=rr.digest(s)
            if h in seen:return
            seen.add(h)
            if not _valid(cfg,u,s) or not allowed(anchor,s) or (s!=prior and not allowed(old,s)):
                rejected.append(h);return
            if soft:
                from .narrative_selection import acceptable
                if not acceptable(cfg,u,anchor,s):rejected.append(h);return
            profiles=evaluate(i,s);value=total(profiles)
            tally.append(dict(name=label,sha256=h,score=profiles[i]['score'],net=round(value-total(benchmark),3)))
            if s==anchor:return
            # Don't offload a regression onto a subsequent section. Scores
            # inside the tie band favour the verified first draft.
            if profiles[i]['score']<benchmark[i]['score'] or any(
               b['score']+1.25<a['score'] for a,b in zip(benchmark[i+1:],profiles[i+1:])):return
            threshold=.8 if use_prior else .35
            if soft and not u.get('events'):
                threshold=2.5 if label!='同主题换镜' else 5.
                if profiles[i]['score']<benchmark[i]['score']+threshold:return
            if value>best+.05 and value>=total(benchmark)+threshold:
                winner,name,best=s,label,value
        consider(name,anchor)
        consider('修订提案',old)
        if not locked:
            for ch in r['narrative']['choices']:
                q=ch['plan']
                if q['shots']!=old['shots'] and not u.get('events'):
                    consider('整段备选',dict(old,shots=q['shots']))
            for _ in range(2):
                start=winner
                for label,q in _alternatives(light,u,start):consider(label,q)
                if start==winner:break
        selected[i]=deepcopy(winner)
        decision=('锁定' if locked else '首轮选优' if previous is None else '两稿一致' if prior==old==winner
                  else '保留初剪' if winner==prior else '采用修订' if winner==old else '另选方案')
        explanations=[]
        if use_prior and not allowed(prior,old):explanations.append('修订会损失已确认的叙事覆盖、动作或阅读时长')
        if previous and not use_prior and not locked:explanations.append('初剪未通过本轮素材或质量限制')
        if decision=='保留初剪':explanations.append('满足保护条件的修订未达到换稿所需的净改善')
        if decision=='两稿一致':explanations.append('本段经统一纠错后两轮选择相同')
        if soft and winner==prior and use_prior:explanations.append('保留提交剪点，风格偏好不足以换镜')
        if winner!=anchor:explanations.append(f'{name}，计入后续相似画面后改善 {best-total(benchmark):.2f} 分')
        if not explanations:explanations.append('保持锁定段落' if locked else '保留现有剪法')
        traces.append(dict(decision=decision,reasons=explanations,proposed=baseline[i],previous=prev[i] if prev else None,
                           candidates=len(seen),rejected=len(rejected),eligible=tally,method=name))
    final=_summaries(cfg,selected,facts)
    result=dict(candidate,segments=selected)
    _,report=rr.evaluate(cfg,result)
    report.update(engine='0.34',source=rr.digest(plan),previous=rr.digest(previous) if previous else None,
                  scope='比较本人的两次方案，保护连续证据、阅读和动作，检查相似构图。分数仅供同段筛选。')
    continuity.inspect(cfg,result,report)
    for i,(u,s,orig,row,trace) in enumerate(zip(cfg['units'],selected,source['sections'],report['sections'],traces,strict=True)):
        trace.update(chosen=final[i],submitted=before[i])
        row['aesthetics']=trace
        block=deepcopy(orig['narrative']);choices=block['choices']
        h=rr.digest(s)
        for c in choices:c['selected']=c['sha256']==h
        loss,flags,cues=story._facts(cfg,u,s)
        if not any(c['selected'] for c in choices):
            choices.append(dict(selected=True,name=trace['method'],sha256=h,plan=deepcopy(s),score=round(max(0,100-loss),2),
                                reason='。'.join(trace['reasons'])))
        assert sum(c['selected'] for c in choices)==1
        pick=next(c for c in choices if c['selected'])
        block.update(summary=f"采用{pick['name']} · 逐句匹配 {sum(x['covered'] for x in cues)}/{sum(x['frames'] for x in cues)} 帧",
                     flags=flags,cues=cues)
        row['narrative']=block
        audit=deepcopy(orig['automation'])
        edits=audit['edits'] if s==proposed[i] else []
        if s!=proposed[i]:edits.append(ad.edit('审美复核',0,trace['decision']+'，'+'。'.join(trace['reasons'])))
        rep=row['continuity']['reuse']
        old=orig['continuity']['reuse']
        rep.update(before_frames=old.get('before_frames',old['overlap_frames']),trials=old.get('trials',0),edits=[])
        rep['saved_frames']=rep['before_frames']-rep['overlap_frames']
        remaining=[q['text'] for q in row['issues']]+[q['text'] for q in final[i]['notes']]
        remaining.extend(q['detail'] for v in row['continuity'].values() for q in v['flags'])
        remaining.extend(z['text'] for t in row['craft'].values() for z in t['notes'] if z['level']=='review')
        audit.update(edits=edits,remaining=list(dict.fromkeys(remaining)),after=ad._record(row,u),section_plans=len(choices),
                     status='review' if remaining else 'repaired' if edits else 'kept')
        row.update(changes=[e['text'] for e in edits],automation=audit,decision=trace['decision'])
    report['summary']['changes']=sum(len(r['changes']) for r in report['sections'])
    return result,report
