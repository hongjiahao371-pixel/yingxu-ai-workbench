"""Whole-section coverage, adjacent-shot continuity and sound placement.
Timeline coordinates are local frames [a,b), source times are seconds. No filenames,
fixed sequence IDs, provider preferences or model calls are used by this module.
"""
from copy import deepcopy
from math import floor
from . import auto_director as ad, revision_review as rr, edit_craft


def _hits(a,b,l,r):
    return max(0,min(b,r)-max(a,l))


def _roles(asset):
    return set(asset.get('roles',()))


def _range(asset):
    # Optional human-confirmed interval or an explicitly approved visual anchor.
    x=asset.get('subject_range')
    if not x or asset.get('still'):return
    a,b=x
    rr.need(asset['start']<=a<b<=asset['end'],'主体区间越界')
    return a,b


def _inside(asset,span,fps):
    a,b,x=span
    window=_range(asset)
    if not window:return a,b
    left,right=window
    return max(a,a+round((left-x[1])*fps/x[3])),min(b,a+round((right-x[1])*fps/x[3]))


def _facts(config,u,s):
    lib=config['assets'];fps=config['fps'];spans=list(ad.spans(s['shots']))
    flags=[];loss=0.
    def cost(frame,kind,msg,points):
        nonlocal loss
        loss+=points
        flags.append(dict(frame=int(frame),kind=kind,detail=msg,weight=round(points,2)))
    hits=[];prior=None
    for a,b,x in spans:
        k,t,n,v,move,tr=x;asset=lib[k]
        left,right=_inside(asset,(a,b,x),fps)
        if _range(asset) and right-left<min(.48*n,.7*fps):
            cost(a,'主体缺席',f'{k} 这次只看到 {max(0,right-left)} 帧主体，复核空景或准备动作',17)
        if prior and prior[0]==k and not u.get('events'):
            jump=t-prior[1]-prior[2]*prior[3]/fps
            if asset.get('still') or abs(jump)>.275 or (tr!='cut' and abs(jump)<.1):
                cost(a,'同机位跳切',f'{k} 前后重复或跳过一段动作',5.5)
        if asset.get('reading') and (move!='still' or tr!='cut'):
            cost(a,'小屏可读性','阅读画面有缩放或转场，请检查文字边缘',7)
        if v>1.65 and (u.get('events') or _range(asset)):
            cost(a,'动作过快',f'{k} 的动作以 {v:g} 倍速呈现',3.5)
        if a==0 and tr=='fade' and u.get('story'):
            cost(0,'开头淡入','检查第一句的主体是否及时出现',1.5)
        if any(asset.get('visual',{}).get(k2) for k2 in ('edge','soft')) and not asset.get('screen'):
            risk=0
            for lo,hi in asset['visual'].get('edge',[])+asset['visual'].get('soft',[]):
                risk+=_hits(t,t+n*v/fps,lo,hi)*fps/v
            if risk>.43*n and not u.get('events'):
                cost(a,'运动边缘',f'{k} 大幅运动贴边或细节下降，请结合动作回看',3)
        prior=x
    cues=u.get('cues',[])
    for marker in u.get('story',[]):
        j=marker['cue']
        rr.need(type(j)==int and 0<=j<len(cues),'叙事检查引用了未知口播')
        a,b,caption=cues[j];wanted=set(marker['roles']);weight=float(marker.get('weight',1))
        rr.need(0<=a<b<=u['frames'] and wanted and 0<weight<=4,'叙事检查范围无效')
        parts=[]
        for l,r,x in spans:
            asset=lib[x[0]]
            if not _roles(asset)&wanted:continue
            ia,ib=_inside(asset,(l,r,x),fps)
            if _hits(a,b,ia,ib):parts.append((max(a,ia),min(b,ib)))
        covered=sum(r-l for l,r in edit_craft.merge(parts))
        delay=parts[0][0]-a if parts else b-a
        hits.append(dict(cue=j,frame=a,frames=b-a,covered=covered,delay=delay))
        if covered<.82*(b-a) or delay>fps*.28:
            cost(a,'叙事脱节',f'「{caption}」对应画面 {covered}/{b-a} 帧，'+(f'晚 {delay} 帧进入' if parts else '未检出标记主体'),
                 weight*(9*(1-covered/(b-a))+4*min(1,delay/(fps*.45))))
    timing=edit_craft.timing(u,spans,fps)
    for m in timing['matches']:
        a,b=m['range'];missing=b-a-m['longest']
        if missing>max(5,(b-a)*.1):
            cost(a,'连续性',f'「{m["name"]}」最长连续 {m["longest"]}/{b-a} 帧',6*missing/(b-a))
    # Each sound should have a visible event, word, or specific editorial intent.
    thresholds={f for f,_,_ in cues}|{a for a,b,x in spans}|{a for a,b,*_ in s.get('labels',[])}
    points=sorted(s.get('fx',[]));last={}
    for t,key in points:
        if u.get('recorded_events') and any(abs(t-e[2])<fps*.22 for e in u.get('events',[])):
            cost(t,'重复动作声','拟音叠在实拍动作上',8)
        if any(it.get('type')=='quiet' and it['range'][0]<=t<it['range'][1] for it in u.get('sound_intent',[])):
            cost(t,'打破留白','转折内有额外提示',7)
        if key in last and t-last[key]<fps*(2.5 if key=='chime' else .42):
            cost(t,'重复提示',f'{key} 与前次相隔 {t-last[key]} 帧',6)
        last[key]=t
        if key in ('chime','tap','swish') and thresholds and min(abs(t-p)for p in thresholds)>.32*fps:
            cost(t,'声音落点',f'{key} 附近没有标记动作、剪点或口播起点',3)
    for a,b,*_ in s.get('labels',[]):
        if any(lib[x[0]].get('reading') and _hits(a,b,l,r) for l,r,x in spans):
            cost(a,'阅读遮挡','额外图注与正文同时出现',5)
    for intent in u.get('sound_intent',[]):
        a,b=intent['range']
        if intent.get('type')=='quiet' and s.get('music',[0])[0] and not any(_hits(a,b,l,r) for l,r,g in s.get('dips',[])):
            cost(a,'情绪转折','配乐没有为转折留白',4)
        if intent.get('type')=='cue' and not any(a<=f<b and k in intent.get('sounds',[]) for f,k in points):
            cost(a,'漏提示','未覆盖已标记的声音意图',3)
    return round(loss,3),flags,hits


def _sound(config,u,seg):
    """Preserve approved ambience and recorded actions. Reconcile repeated cues."""
    s=deepcopy(seg);fps=config['fps'];lib=config['assets'];spans=list(ad.spans(s['shots']))
    reading=[(l,r) for l,r,x in spans if lib[x[0]].get('reading')]
    # Keep the first chime of a single reading, align to actual reveal.
    pts=sorted(s.get('fx',[]));new=[]
    anchors={l for l,r,x in spans}|{a for a,b,_ in u.get('cues',[])}|{e[2] for e in u.get('events',[])}
    anchors.update(z[0] for z in s.get('labels',[]))
    for t,k in pts:
        if k=='chime' and reading:
            a,b=min(reading,key=lambda z:abs(z[0]-t))
            if a-round(fps*.5)<=t<b+fps*.35:t=a
        if any(a<=t<b and k=='swish' for a,b in reading):continue
        if k in ('tap','swish','chime') and anchors:
            close=min(anchors,key=lambda v:(abs(t-v),v))
            if abs(close-t)<=fps*.22:t=close
            elif abs(close-t)>fps*.32:continue
        if any(abs(t-f)<fps*(2.5 if k==other=='chime' else .42 if k==other else .28) for f,other in new):continue
        new.append([t,k])
    s['fx']=sorted(new)
    return s


def _repair(config,u,seg):
    s=deepcopy(seg);lib=config['assets'];fps=config['fps']
    for a,b,x in ad.spans(s['shots']):
        asset=lib[x[0]];bounds=_range(asset)
        if asset.get('reading'):
            x[4]='still';x[5]='cut'
            s['labels']=[y for y in s.get('labels',[]) if not _hits(a,b,y[0],y[1])]
        if a==0 and u.get('story') and x[5]=='fade':x[5]='cut'
        if bounds:
            lo,hi=_inside(asset,(a,b,x),fps)
            if hi-lo<.75*x[2]:
                fit=ad._fit(x[0],x[2],config,bounds,x)
                if fit:x[1],x[3]=fit[1],fit[3]
    return _sound(config,u,s)


def _options(config,u,base,mode):
    """Beam search across the section, including unchanged and alternate cue spans."""
    fps=config['fps'];lib=config['assets'];m=config.get('min_frames',1);n=u['frames']
    spans=list(ad.spans(base['shots']))
    used=list(dict.fromkeys(x[0] for _,_,x in spans))
    if u.get('events'):
        # Anchor timing is retained, but fast approaches may be retimed.
        alt=deepcopy(base)
        for l,r,shot in ad.spans(alt['shots']):
            marks=[e for e in u['events'] if e[0]==shot[0] and l<=e[2]<r]
            if len(marks)!=1:continue
            k,src,at,_=marks[0];rate=1. if mode==0 else 1.15
            t=src-(at-l)*rate/fps
            if t<lib[k]['start'] or t+shot[2]*rate/fps>lib[k]['end']:continue
            shot[1]=round(t,6);shot[3]=rate;shot[5]='cut'
        yield alt
        return
    if not u.get('story'):return
    allowed=set(used)
    if u.get('recall'):
        for g in u.get('beats',[])+u.get('needs',[]):
            allowed.update(g['assets'])
        allowed.update(u.get('alternates',[]))
    keys=[k for k in dict.fromkeys([*used,*sorted(allowed)]) if k in lib and k not in u.get('forbid',[])]
    goals={g['cue']:g for g in u['story']}
    cues=u['cues']
    if not cues or cues[0][0]!=0 or cues[-1][1]!=n or any(x[1]!=y[0]for x,y in zip(cues,cues[1:])):return
    edges=sorted(set([0,n]+[a for a,b,_ in (spans if mode==0 else cues)]))
    beam=[(0,[])]
    for a,b in zip(edges,edges[1:]):
        count=b-a
        if count<m:return
        next_=[]
        scores=[]
        for key in keys:
            role=_roles(lib[key]);cost=0
            for j,(l,r,_) in enumerate(cues):
                marker=goals.get(j)
                if marker and not role.intersection(marker['roles']):
                    cost+=marker.get('weight',1)*_hits(a,b,l,r)/fps*9
            for g in u.get('beats',[]):
                if key not in g['assets']:cost+=_hits(a,b,*g['range'])/fps*7
            overlap=sum(_hits(a,b,l,r) for l,r,x in spans if key==x[0])
            cost+=(count-overlap)/fps*(4 if not mode else 2)
            if key not in used:cost+=1
            scores.append((cost,key))
        for cost,key in sorted(scores)[:10]:
            asset=lib[key]
            like=max(((l,r,x) for l,r,x in spans if key==x[0]),key=lambda t:_hits(a,b,*t[:2]),default=None)
            for old,shots in beam:
                repeat=bool(shots and shots[-1][0]==key)
                frames=count+(shots[-1][2] if repeat else 0)
                t0=b-frames
                ref=deepcopy(like[2]) if like else None
                if ref and not asset.get('still'):ref[1]+=max(0,t0-like[0])*ref[3]/fps
                bounds=_range(asset)
                for goal in u.get('beats',[]):
                    if _hits(t0,b,*goal['range']) and key in goal.get('source_by_asset',{}):
                        lo,hi=goal['source_by_asset'][key]
                        bounds=(max(lo,bounds[0]),min(hi,bounds[1]))if bounds else (lo,hi)
                shot=ad._fit(key,frames,config,bounds,ref)
                if not shot:continue
                if ref and t0==like[0]:shot[5]=ref[5]
                if not ref and not bounds and asset.get('moments') and not asset.get('still'):
                    lo,hi,_=asset['moments'][0]
                    if hi-lo>=frames*shot[3]/fps and asset['start']<=lo and hi<=asset['end']:shot[1]=lo
                seq=shots[:-1]+[shot] if repeat else shots+[shot]
                if len(seq)>config.get('max_shots',6):continue
                change=0 if repeat else .4
                if not repeat and any(z[0]==key for z in shots):change+=3
                if repeat and frames>fps*3.8 and not asset.get('reading'):change+=1.5
                next_.append((old+cost+change,seq))
        beam=sorted(next_,key=lambda pair:pair[0])[:12]
    for _,shots in beam[:6]:yield dict(base,shots=shots)


def _select(config,u,src,baseline,previous):
    fps=config['fps'];ledger={};ranked=[]
    base=ad._row(config,u,baseline);passed=ad._confirmed(base,u)
    def add(name,seq):
        if not seq or seq.get('id')!=u['id']:return
        if name!='基础纠错' and any(y[0] not in set(item[0] for item in src['shots'])for y in seq['shots']) and not u.get('recall'):return
        shots=seq['shots']
        if not shots or len(shots)>config.get('max_shots',6) or sum(x[2]for x in shots)!=u['frames']:return
        if any(x[0] not in config['assets'] or x[0] in u.get('forbid',[]) or x[2]<config.get('min_frames',1)
               or not .6<=x[3]<=2.5 for x in shots):return
        if any(len(seq.get(field,[]))>3 for field in ('fx','labels','focus')):return
        h=rr.digest(seq)
        if h in ledger:return
        row=ad._row(config,u,seq)
        metrics=ad._record(row,u)
        # Existing technical wins are hard gates, not points traded for aesthetics.
        if (metrics['errors']>ad._record(base,u)['errors'] or not passed.issubset(ad._confirmed(row,u)) or
                tuple(row['after'])>tuple(base['after']) or ad._headroom(seq,u,config)>ad._headroom(baseline,u,config)):return
        loss,flags,hits=_facts(config,u,seq)
        delta=ad._distance(baseline['shots'],shots)[1]
        loss+=min(6,delta/u['frames']*8)
        score=round(max(0.,100.-loss),2)
        reason='、'.join(dict.fromkeys(x['kind'] for x in flags[:3])) or '主体与时机检查通过'
        if delta:reason+=f'，变更 {delta} 帧用料'
        choice=dict(name=name,score=score,reason=reason,selected=False,plan=seq,sha256=h)
        ledger[h]=choice
        ranked.append((loss,len(ranked),choice,flags,hits))
    add('基础纠错',baseline)
    if not u.get('locked'):
        if src.get('labels',[])==baseline.get('labels',[]) and src.get('fx',[])==baseline.get('fx',[]):
            add('提交原案',src)
        add('只调声音',_sound(config,u,baseline))
        add('保留剪点',_repair(config,u,baseline))
        for mode,label in enumerate(['保留节奏','按句重排']):
            for j,proposal in enumerate(_options(config,u,baseline,mode)):
                add(label+str(j+1),_repair(config,u,proposal))
        if previous is not None:add('本人初剪',previous)
    rr.need(bool(ranked),'没有通过时长与素材检查的可用方案')
    ranked.sort(key=lambda z:z[:2])
    _,_,best,flags,hits=ranked[0];best['selected']=True
    kept=hits and sum(item['covered']for item in hits) or 0
    total=sum(item['frames'] for item in hits)
    info=f'逐句匹配 {kept}/{total} 帧' if total else '按预标动作与镜内节奏检查'
    review=dict(summary=f'比较 {len(ledger)} 案 · 采用{best["name"]} · {info}',
                flags=flags,cues=hits,choices=list(ledger.values()))
    return deepcopy(best['plan']),review


def decide(config,plan,previous,legacy):
    normalized,audit=legacy(config,plan,previous)
    result=deepcopy(normalized);choices=[]
    for j,(u,base) in enumerate(zip(config['units'],normalized['segments'])):
        prior=previous['segments'][j] if previous else None
        src=plan['segments'][j]
        picked,detail=_select(config,u,src,base,prior)
        result['segments'][j]=picked;choices.append(detail)
    _,report=rr.evaluate(config,result)
    report.update(engine='0.32',source=rr.digest(plan),previous=rr.digest(previous)if previous else None,
        scope='按整段口播和已标记的主体区间比较候选，规则分用于同段排序。声音落点还需核对导出。')
    for j,(row,initial,review,u)in enumerate(zip(report['sections'],audit['sections'],choices,config['units'])):
        a=deepcopy(initial['automation']);edits=a['edits']
        winner=next(x for x in review['choices'] if x['selected'])
        if result['segments'][j]!=normalized['segments'][j]:
            if winner['name'] in ('提交原案','本人初剪'):edits.clear()
            edits.append(ad.edit('整段择优',0,'采用'+winner['name']+'，'+winner['reason']))
        a['remaining']=[x['text']for x in row['issues']]+[x['detail']for x in review['flags']]
        a['remaining']+=[n['text'] for track in row['craft'].values() for n in track['notes'] if n['level']=='review']
        a['status']='review' if a['remaining'] else 'repaired' if edits else 'kept'
        a['after']=ad._record(row,u)
        a['section_plans']=len(review['choices'])
        row.update(narrative=review,automation=a,changes=[z['text'] for z in edits],
                   decision='锁定' if u.get('locked') else '自动修订' if edits else '保留')
    report['summary']['changes']=sum(len(row['changes'])for row in report['sections'])
    return result,report


def attach(report,proof):
    rr.need(len(report['sections'])==len(proof['sections']),'成片声画复核段数不一致')
    rr.need(report.get('verified') and proof.get('sha256')==report.get('video'),'请使用同一份成片的声画复核')
    for section,item in zip(report['sections'],proof['sections']):
        section['joint']=item
    report['joint']={k:v for k,v in proof.items() if k!='sections'}
    return report
