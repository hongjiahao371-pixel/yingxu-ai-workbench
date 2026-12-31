"""Judge sustained support, missing bridges and payoffs across the whole passage."""
from copy import deepcopy
from . import auto_director as ad, opening_review, editorial_balance as bal


def profile(cfg,u,s):
    fps=cfg['fps'];track=[];arcs=[];notes=[];penalty=0.
    for l,r,x in ad.spans(s['shots']):
        asset=cfg['assets'][x[0]]
        track.extend(opening_review._roles_at(asset,x,fps,i) for i in range(r-l))
    for beat in u.get('intent',[]):
        a,b,title=u['cues'][beat['cue']]
        priority=set(beat.get('direct',()))
        related=set(beat.get('support',()))
        # Without direct evidence, give a sustained illustration the same credit.
        hold=run=gap=missing=0
        for roles in track[a:b]:
            run=run+1 if roles & (priority or related) else 0
            missing=0 if roles & (priority|related) else missing+1
            hold=max(hold,run);gap=max(gap,missing)
        ok=hold>=min(round(.64*fps),round((b-a)*.52))
        if gap>max(fps*.54,(b-a)*.47):
            notes.append(dict(frame=a,text=f'「{title}」有连续 {gap} 帧缺少相关画面标注'))
            penalty+=1.4
        if arcs and not arcs[-1]['supported'] and not ok:penalty+=1.7
        arcs.append(dict(frame=a,end=b,title=title,hold=hold,gap=gap,illustrative=not priority,supported=ok))
    if arcs and not arcs[-1]['supported']:penalty+=1.3
    payoffs=[]
    for p in u.get('response_windows',[]):
        a,b=p['range'];target=set(p.get('subject_roles',p['roles']))
        n=sum(bool(q&target) for q in track[a:b]);best=0
        for l,r,x in ad.spans(s['shots']):
            for lo,hi,*_ in cfg['assets'][x[0]].get('moments',()):
                start=l+round((lo-x[1])*fps/x[3]);end=l+round((hi-x[1])*fps/x[3])
                best=max(best,sum(bool(q&target) for q in track[max(l,a,start):max(0,min(b,end,r))]))
        ok=best>=min(b-a,round(fps*.25))
        payoffs.append(dict(frame=a,frames=n,moment=best,ok=ok))
        if not ok:
            penalty+=1.3 if n else 3.4
            notes.append(dict(frame=a,text=p['text']+'缺主角回应动作，留意是否一直停在设备上'))
    for l,r,x in ad.spans(s['shots']):
        asset=cfg['assets'][x[0]]
        if asset.get('reading') or asset.get('screen') or u.get('events'):continue
        if sum(l<a['frame']<r for a in arcs)>=2 and r-l>3*fps:
            if not any(max(x[1],lo)<min(x[1]+(r-l)*x[3]/fps,hi) for lo,hi,*_ in asset.get('moments',())):
                penalty+=1.1
                notes.append(dict(frame=l,text='单镜跨过多次口播变化，未标出对应动作，核对是否应留长镜'))
    count=sum(x['supported'] for x in arcs)
    summary=f'连续画面接住 {count}/{len(arcs)} 句，含 {sum(x["illustrative"] for x in arcs)} 句示例。'
    if arcs:summary+='末句有连续落点' if arcs[-1]['supported'] else '请核对收尾'
    else:summary='未配置分句用途'
    return dict(cues=arcs,responses=payoffs,notes=notes,penalty=round(min(10,penalty),2),summary=summary)


def tune(cfg,u,s,plan):
    """Only use authorized, unused shots in response windows that lack a payoff."""
    out=deepcopy(s);notes=[]
    if u.get('locked') or s.get('locked') or u.get('events') or u.get('preserve_shots') or u.get('confirmed_fx') or s.get('confirmed_fx'):
        return out,notes
    for idx,pin in enumerate(u.get('response_windows',())):
        old=profile(cfg,u,out)
        if old['responses'][idx]['ok']:continue
        a,b=pin['range'];pool=pin.get('pool',[])
        used={x[0] for seg in plan['segments'] for x in seg['shots']}
        tries=[]
        for j,(l,r,x) in enumerate(ad.spans(out['shots'])):
            if bal.hit(a,b,l,r)<.5*cfg['fps'] or l<a-.25*cfg['fps']:continue
            if not bal.movable(cfg,u,out,x[0]):continue
            if any(bal.hit(l,r,m,n) for m,n,*_ in out.get('labels',[])):continue
            for k in pool:
                if k not in u.get('alternates',()) or k in used or not bal.movable(cfg,u,out,k):continue
                asset=cfg['assets'][k]
                for lo,hi,*_ in asset.get('moments',()):
                    dur=(r-l)/cfg['fps']
                    low,high=asset.get('subject_range',[asset['start'],asset['end']])
                    t=round(max(low,min(high-dur,(lo+hi-dur)/2)),5)
                    if t+dur>high:continue
                    trial=deepcopy(out)
                    trial['shots'][j]=[k,t,r-l,1,*x[4:]]
                    if not bal.safe(cfg,u,out,trial):continue
                    rec=profile(cfg,u,trial)
                    if rec['responses'][idx]['ok'] and rec['penalty']<old['penalty']:
                        tries.append((rec['penalty'],-int(hi-lo<1.6),trial,l,k,t))
        if tries:
            _,_,out,frame,k,t=min(tries,key=lambda z:z[:2])
            notes.append(dict(frame=frame,action='apply',kind='叙事回应',text=f'在原剪点用 {k} 第 {t:.2f} 秒的主角实拍接住递进，不提前展示结果'))
    return out,notes


def protect(a,b):
    if a['blocked'] or b['blocked']:return []
    x,y=a['arc41'],b['arc41'];reasons=[]
    if any(p['ok'] and not q['ok'] for p,q in zip(x['responses'],y['responses'],strict=True)):
        reasons.append('复审丢失递进中的主角回应，保留有实拍支撑的初剪')
    if x['cues'] and x['cues'][-1]['supported'] and not y['cues'][-1]['supported'] and y['penalty']>x['penalty']+1.5:
        reasons.append('复审削弱了前后呼应并丢失末句落点')
    return reasons
