"""Deterministic, source-bounded alternatives for the compact director format.

No model, file or network access. The caller supplies all clip identities, observed
source intervals and timing constraints. The input edit is never mutated.
"""
from copy import deepcopy
from math import floor
from . import revision_review as rr, edit_craft, decision_sound, visual_decisions


def spans(shots):
    t=0
    for obj in shots:
        yield t,t+obj[2],obj
        t+=obj[2]


def edit(kind,frame,text):
    return dict(kind=kind,frame=frame,text=text)


def _sub(config,unit):
    return dict(config,units=[unit])


def _row(config,unit,seg):
    return rr.evaluate(_sub(config,unit),dict(segments=[seg]))[1]['sections'][0]


def _record(r,u):
    matches=r['craft']['timing']['matches']
    return dict(actions=sum(e['actual'] is not None and abs(e['delta'])<=u.get('tolerance',3) for e in r['events']),
                targets=len(r['events']),passed=sum(m['ok'] for m in matches),total=len(matches),
                errors=sum(i['level']=='error' for i in r['issues']))


def _confirmed(row,u):
    passing=set()
    for j,e in enumerate(row['events']):
        if e['actual'] is not None and abs(e['delta'])<=u.get('tolerance',3):passing.add(('event',j))
    for k,items in [('beat',row['craft']['timing']['matches']),('need',row['evidence'])]:
        for j,m in enumerate(items):
            if m['ok']:passing.add((k,j))
    return passing


def _headroom(s,u,config):
    # Measured contact time may round onto the next cut. Require real handles,
    # including the unrounded position and a little settling time after contact.
    fps=config['fps'];margin=u.get('lead',4);tail=u.get('tail',5)
    deficit=0
    for key,at,target,_ in u.get('events',[]):
        best=margin+tail
        for a,b,x in spans(s['shots']):
            if x[0]!=key:continue
            pos=a+(at-x[1])*fps/x[3]
            if a<=target<b and a-.001<=pos<b:
                best=min(best,max(0,margin-(round(pos)-a))+max(0,tail-(b-round(pos))))
        deficit+=best
    return deficit


def _rank(s,r,u,config):
    evidence=sum(not x['ok'] for x in r['evidence'])
    matches=r['craft']['timing']['matches']
    short=sum(not x['ok'] for x in matches)
    deficit=sum(max(0,goal['min']-m['longest']) for goal,m in zip(u.get('beats',[]),matches) if 'min' in goal)
    jump=sum(x['code']=='transition' for x in r['issues'])
    return (*r['after'],_headroom(s,u,config),short,evidence,deficit,jump,*visual_decisions._cost(u,r,list(spans(s["shots"])),config["assets"],config["fps"]))


def _fit(key,count,config,source=None,like=None):
    asset=config['assets'][key]
    if asset.get('still'):
        return [key,0,count,1,like[4] if like else 'still','cut']
    lo,hi=asset['start'],asset['end']
    if source:lo=max(lo,source[0]);hi=min(hi,source[1])
    rate=min(like[3] if like else 1,floor((hi-lo)*config['fps']*10000/count)/10000)
    if rate<.6:return None
    last=hi-count*rate/config['fps']
    if last<lo-1e-5:return None
    candidates=[w['start'] for w in asset.get('windows',[]) if lo<=w['start']<=last]
    t=like[1] if like else candidates[0] if candidates else lo
    return [key,round(max(lo,min(t,last)),6),count,rate,like[4] if like else 'still','cut']


def _replace(shots,left,right,new,config):
    # Preserve the same source frames outside the replacement, even at non-unit speed.
    m=config.get('min_frames',1);fps=config['fps']
    before=[];after=[]
    for l,r,obj in spans(shots):
        if r<=left:before.append(obj)
        elif l>=right:after.append(obj)
        else:
            if l<left:
                if left-l<m:return
                keep=deepcopy(obj);keep[2]=left-l
                before.append(keep)
            if r>right:
                if r-right<m:return
                keep=deepcopy(obj);keep[2]=r-right;keep[5]='cut'
                if not config['assets'][keep[0]].get('still'):
                    keep[1]=round(keep[1]+(right-l)*keep[3]/fps,6)
                after.append(keep)
    return before+new+after


def _action_variants(config,u,s):
    marks=sorted(u.get('events',[]),key=lambda x:x[2])
    if not marks:return
    assets=config['assets'];fps=config['fps'];n=u['frames']
    if len({m[2]for m in marks})!=len(marks):return
    keys={x[0]for x in marks}
    if keys.intersection(u.get('forbid',[])):return
    existing=[x for x in spans(s['shots']) if x[2][0] in keys]
    if not existing and not u.get('recall'):return
    if any(key not in assets or assets[key].get('still')for key in keys):return
    start=existing[0][0]if existing else 0
    stop=existing[-1][1]if existing else n
    m=config.get('min_frames',1);lead=u.get('lead',4);tail=u.get('tail',5)
    pts=[z[2]for z in marks]
    if not u.get('recall') and not keys.issubset({x[2][0]for x in existing}):return
    start=max(0,min(start,pts[0]-lead))
    stop=min(n,max(stop,pts[-1]+tail+2))
    if 0<start<m:start=0
    if 0<n-stop<m:stop=n
    mids=[round((a+b)/2)for a,b in zip(pts,pts[1:])]
    previous=[i[1]for i in existing[:-1]]
    options=[]
    if len(previous)==len(mids):
        options.append([max(a+tail+1,min(old,b-lead-2))for old,a,b in zip(previous,pts,pts[1:])])
    options.append(mids)
    for l,r in [(start,stop),(0,n)]:
        for internal in options:
            boundaries=[l,*internal,r]
            if any(b-a<m for a,b in zip(boundaries,boundaries[1:])):continue
            seq=[]
            for j,(key,at,f,_) in enumerate(marks):
                a,b=boundaries[j:j+2]
                if not a<=f<b:break
                asset=assets[key]
                rates=[existing[j][2][3]] if j<len(existing) and existing[j][2][0]==key else []
                rates+=[1,.85,.7,.6]
                if f>a:rates.insert(1,floor((at-asset['start'])*fps/(f-a)*10000)/10000)
                for v in rates:
                    if not .6<=v<=2.5:continue
                    src=at-(f-a)*v/fps
                    if src>=asset['start']-1.e-6 and src+(b-a)*v/fps<=asset['end']+1e-6:
                        seq.append([key,round(max(asset['start'],src),6),b-a,v,'still','cut'])
                        break
                else:break
            if len(seq)==len(marks):
                candidate=_replace(s['shots'],l,r,seq,config)
                if candidate:yield candidate,l,'按原片接触点调整同组镜头的起势、出点和入点，动作之间用直切'


def _goals(config,u,s,row):
    seen={x[0]for x in s['shots']}; ban=set(u.get('forbid',[]))
    for kind,goals,matches in [('beat',u.get('beats',[]),row['craft']['timing']['matches']),
                               ('need',u.get('needs',[]),row['evidence'])]:
        for goal,match in zip(goals,matches):
            if match['ok']:continue
            a,b=goal['range'];size=goal.get('min',1)
            if not 0<=a<b<=u['frames']:continue
            eligible=[k for k in goal['assets'] if k not in ban and k in config['assets'] and
                      (k in seen or u.get('recall',False))]
            eligible.sort(key=lambda k:k not in seen)
            # Try the spoken interval, natural sentence and existing shot boundaries.
            intervals=[(a,b)]
            if kind=='need' and b-a>2*size:
                intervals=[(max(a,l),min(b,r)) for l,r,_ in u['cues'] if min(b,r)-max(l,a)>=size]+intervals
            existing=list(spans(s['shots']))
            intervals+=[(l,r)for l,r,_ in existing if min(r,b)-max(l,a)>=size]
            if kind=='beat':
                edges=[0]+[r for _,r,_ in existing]
                left=max(v for v in edges if v<=a);right=min(v for v in edges if v>=b)
                intervals.extend([(left,b),(a,right),(left,right)])
            for key in eligible[:12]:
                src=goal.get('source_by_asset',{}).get(key,goal.get('source'))
                like=next((x for x in s['shots'] if x[0]==key),None)
                for l,r in dict.fromkeys(intervals):
                    if r-l<max(size,config.get('min_frames',1)):continue
                    shot=_fit(key,r-l,config,src,like)
                    if shot is None:continue
                    c=_replace(s['shots'],l,r,[shot],config)
                    if not c:continue
                    why='补选' if key not in seen else '调整'
                    yield c,l,f'{why} {key} 到 {l}–{r} 帧，核对「{goal["text"]}」'


def _distance(original,new):
    """Prefer small changes on an objective tie. Do not optimise by FX count."""
    changed=sum(max(0,min(r,b)-max(l,a)) for l,r,x in spans(original)
                for a,b,y in spans(new) if x[0]!=y[0])
    repeated=sum(a[0]==b[0] for a,b in zip(new,new[1:]))
    return (repeated,changed,abs(len(new)-len(original)))


def _search(config,u,seg):
    now=deepcopy(seg);row=_row(config,u,now);logs=[];trials=0
    for _ in range(10):
        current=_rank(now,row,u,config);passed=_confirmed(row,u);best=None
        for variants in (_action_variants(config,u,now),_goals(config,u,now,row),
                         visual_decisions.variants(config,u,now,list(spans(now["shots"])))):
            for shots,frame,why in variants:
                if len(shots)>config.get('max_shots',6) or shots==now['shots']:continue
                if sum(x[2] for x in shots)!=u['frames']:continue
                if any(x[0] in u.get('forbid',[]) for x in shots):continue
                if trials>=600:break
                trials+=1
                proposal=dict(now,shots=shots)
                test=_row(config,u,proposal)
                if not passed.issubset(_confirmed(test,u)):continue
                rank=_rank(proposal,test,u,config)
                if rank>=current:continue
                score=(rank,_distance(now['shots'],shots))
                if best is None or score<best[0]:best=(score,proposal,test,frame,why)
        if best is None:break
        _,now,row,frame,why=best
        logs.append(edit('画面',frame,why))
    return now,row,logs,trials

def _normalize(config,u,seg):
    # Fixed-length, timecode-based plan. Handle small arithmetic slips, not unknown media.
    n=u['frames']; minlen=config.get('min_frames',1)
    s=deepcopy(seg);logs=[]
    rr.need(0<len(s['shots'])<=config.get('max_shots',6),'镜头数量不在预算范围')
    rr.need(all(len(x)==6 and x[0] in config['assets'] and rr.finite(x[1]) and type(x[2])==int
                and x[2]>0 and rr.finite(x[3]) and .6<=x[3]<=2.5 for x in s['shots']),'未知素材或无效镜头')
    rr.need(not any(x[0] in u.get('forbid',[]) for x in s['shots']),'本段含明确禁用素材')
    if config.get('edition') in (39,40,41,42,43,44,45,46,47) and s.get('labels') and not seg.get('locked'):
        # Empty optional graphics have no valid frame. Never guess a replacement.
        protected=u.get('confirmed_labels',s.get('confirmed_labels',[]))
        kept=[]
        for item in s['labels']:
            if (isinstance(item,list) and len(item)==5 and type(item[0])==type(item[1])==int
                    and item[1]<=item[0] and protected is not True
                    and not (isinstance(protected,list) and item in protected)):
                logs.append(edit('图注',min(n-1,max(0,item[0])),f'撤下无有效帧的图注（{item[0]} 至 {item[1]} 帧），保留原字幕'))
            else:kept.append(item)
        s['labels']=kept
    diff=n-sum(x[2] for x in s['shots'])
    if abs(diff)>max(4,n*.1) and config.get('edition')==47:
        from .minimax47 import recover_clock
        fixed=recover_clock(config,u,s)
        if fixed:
            s['shots']=fixed
            logs.append(edit('时长',0,f'原稿合计 {n-diff} 帧，依照逐镜实拍动作和报读点核回 {n} 帧，素材次序不变'))
            diff=0
    if diff or any(x[2]<minlen for x in s['shots']):
        rr.need(abs(diff)<=max(4,n*.1) and n>=len(s['shots'])*minlen,'总时长与口播偏差过大，请重排镜头')
        for x in s['shots']:x[2]=max(minlen,x[2])
        diff=n-sum(x[2] for x in s['shots'])
        for obj in sorted(s['shots'],key=lambda x:-x[2]):
            used=max(diff,minlen-obj[2]);obj[2]+=used;diff-=used
            if not diff:break
        logs.append(edit('时长',0,'重新分配镜头尾部帧数，保持锁定口播与最短镜长'))
    for l,r,x in spans(s['shots']):
        a=config['assets'][x[0]]
        if a.get('still') and (x[1]!=0 or x[3]!=1):
            x[1]=0;x[3]=1
            logs.append(edit('画面',l,'静态画面使用原始速度和起点'))
    return s,logs


def decide(config,plan,previous=None,*,opener=None):
    if config.get('edition') in (35,36,37,38,39,40,41,42,43,44,45,46,47):
        from .narrative_selection import decide as screen
        return screen(config,plan,previous,_local,opener)
    if config.get('edition')==34:
        from .aesthetic_review import decide as guarded
        return guarded(config,plan,previous,_local)
    if config.get('edition')==33:
        from .continuity import decide as across
        return across(config,plan,previous,_local)
    if config.get('edition')==32:
        from .story_review import decide as whole
        return whole(config,plan,previous,_local)
    return _local(config,plan,previous)


def _local(config,plan,previous=None):
    """Return a new plan and an auditable decision report. Never synthesise evidence."""
    rr.need(rr.finite(config['fps']) and 0<config['fps']<=240,'帧率无效')
    rr.need(0<config.get('min_frames',1) and 0<config.get('max_shots',6)<=6,'时长或镜头预算无效')
    data=deepcopy(plan)
    rr.need(len(config['units'])==len(data['segments']) and (previous is None or
        len(previous['segments'])==len(data['segments'])),'段落数不一致')
    decisions=[]
    for idx,(u,segment) in enumerate(zip(config['units'],data['segments'])):
        if u.get('locked'):
            fixed=segment;row=_row(config,u,fixed)
            decisions.append((_record(row,u),[],0,True))
            continue
        s,logs=_normalize(config,u,segment)
        initial=_row(config,u,s)
        sub=_sub(config,u)
        revised,audit=rr.evaluate(sub,dict(segments=[s]),correct=True)
        fixed=revised['segments'][0]
        logs.extend(edit('基础校正',0,m) for m in audit['sections'][0]['changes'])
        if len(fixed.get('labels',[]))>3:
            fixed['labels']=fixed['labels'][:3]
            logs.append(edit('图注',0,'按本段预算保留前三个有效图注'))
        fixed,row,changes,trials=_search(config,u,fixed)
        logs.extend(changes)
        if previous is not None:
            prior=previous['segments'][idx]
            if (prior['id']==u['id'] and len(prior['shots'])<=config.get('max_shots',6) and
                    len(prior.get('labels',[]))<=3 and all(x[0] not in u.get('forbid',[]) and
                    x[2]>=config.get('min_frames',1) and .6<=x[3]<=2.5 for x in prior['shots'])):
                prev=_row(config,u,prior)
                if (_rank(prior,prev,u,config)<_rank(fixed,row,u,config) and
                    _confirmed(row,u).issubset(_confirmed(prev,u))):
                    fixed=deepcopy(prior);row=prev
                    logs=[edit('回退',0,'复审核对结果退步，保留同一位剪辑者的初稿段落')]
        fixed,audio=decision_sound.apply(u,fixed,config['fps'],row['events'],limit=3)
        logs.extend(audio)
        rr.need(len(fixed.get('fx',[]))<=3,'音效数量超出预算')
        data['segments'][idx]=fixed
        decisions.append((_record(initial,u),logs,trials,False))
    _,report=rr.evaluate(config,data)
    report.update(source=rr.digest(plan),previous=rr.digest(previous) if previous is not None else None,
                  engine='0.31',scope='核对原片动作、视觉候选和句内时机，再检查声音。候选只来自提供的记录。缺少素材的项目仍须复核。')
    for row,u,(before,logs,count,locked) in zip(report['sections'],config['units'],decisions):
        after=_record(row,u)
        remaining=[i['text'] for i in row['issues']]
        remaining.extend(n['text'] for track in row['craft'].values() for n in track['notes'] if n['level']=='review')
        if locked:remaining.insert(0,'已锁定，保持原方案')
        row['automation']=dict(status='review' if remaining else 'repaired' if logs else 'kept',
            before=before,after=after,edits=logs,remaining=remaining,candidates=count)
        row['changes']=[e['text'] for e in logs]
        row['decision']='锁定' if locked else '自动修订' if logs else '保留'
    report['summary']['changes']=sum(len(row['changes']) for row in report['sections'])
    return data,report
