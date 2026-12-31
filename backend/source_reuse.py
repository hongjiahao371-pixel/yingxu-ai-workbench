"""Reuse of original footage across the complete programme, including retimed clips.

Timeline [start,end) frames map to half-open source seconds. A source_id and
source_offset let two trims refer to the same master. Counting uses the union of
previous spans, never the number of pairs in which a sample appears.
"""
from copy import deepcopy
from collections import defaultdict
from . import auto_director as ad, story_review as story, revision_review as rr


def _source(cfg,x):
    a=cfg['assets'][x[0]]
    lo=a.get('source_offset',0)+x[1]
    return (a.get('source_id',x[0]), lo,lo+x[2]*x[3]/cfg['fps'],a.get('still',False))


def _overlap(cfg,x,seen):
    key,a,b,still=_source(cfg,x)
    pieces=[];owners=[]
    for l,r,j,h in seen.get(key,()):
        if still or min(b,r)-max(a,l)>1e-7:
            pieces.append((max(l,a),min(b,r)))
            owners.append([j,h])
    if not pieces:return 0,[]
    if still:return x[2],owners
    total=0;end=a
    for l,r in sorted(pieces):
        total+=max(0,r-max(l,end));end=max(end,r)
    return min(x[2],round(total*cfg['fps']/x[3])),owners


def measure(cfg,segments):
    seen=defaultdict(list);result=[]
    for j,(u,s) in enumerate(zip(cfg['units'],segments,strict=True)):
        items=[];flags=[];count=0;intent=0
        for h,(a,b,x) in enumerate(ad.spans(s['shots'])):
            k,l,r,_=_source(cfg,x)
            n,owners=_overlap(cfg,x,seen)
            allowed=x[0] in u.get('reuse_ok',()) or cfg['assets'][x[0]].get('repeatable')
            if n:
                if allowed:intent+=n
                else:count+=n
                items.append(dict(frame=a,asset=x[0],frames=n,earlier=owners,allowed=bool(allowed)))
                if not allowed and n>=max(2,round(cfg['fps']*.15)):
                    p,q=owners[0]
                    flags.append(dict(frame=a,detail=f'{x[0]} 有 {n} 帧取自已出现的原片区间，首次见第 {p+1} 段第 {q+1} 镜。请核对是否需要回看。'))
            seen[k].append((l,r,j,h))
        result.append(dict(overlap_frames=count,allowed_frames=intent,items=items,flags=flags,
            summary=f'重复 {count} 帧，指定回看 {intent} 帧'))
    return result


def _span(a):
    lo,hi=a.get('subject_range',(a['start'],a['end']))
    return max(lo,a['start']),min(hi,a['end'])


def _variants(cfg,u,s,h,seen):
    l,r,x=list(ad.spans(s['shots']))[h]
    key,t,n,v,mv,tr=x
    lib=cfg['assets'];a=lib[key];fps=cfg['fps']
    if a.get('locked') or a.get('reading') or a.get('screen') or a.get('repeatable') or key in u.get('reuse_ok',()):return
    if any(e[0]==key and l<=e[2]<r for e in u.get('events',[])):return
    roles=set(a.get('roles',()))
    keys=[key]
    if u.get('recall') and roles:
        for q in u.get('alternates',()):
            if q==key or q not in lib or q in u.get('forbid',[]):continue
            alt=lib[q]
            if alt.get('locked') or alt.get('screen') or alt.get('reading') or alt.get('still')!=a.get('still'):continue
            if alt.get('preview_ok',True)!=a.get('preview_ok',True):continue
            if not roles.intersection(alt.get('roles',[])):continue
            # Preserve each relevant sentence and any case-specific evidence.
            if any(key in goal['assets'] and q not in goal['assets'] and
                   story._hits(l,r,*goal['range']) for goal in u.get('beats',[])+u.get('needs',[])):continue
            if q in [z[0] for z in s['shots']]:continue
            keys.append(q)
    for k in keys[:24]:
        item=lib[k]
        if item.get('still'):
            if k!=key:yield [k,0,n,1,mv,tr]
            continue
        left,right=_span(item)
        sid=item.get('source_id',k);off=item.get('source_offset',0)
        for g in u.get('beats',[]):
            if k in g.get('source_by_asset',{}) and story._hits(l,r,*g['range']):
                p,q=g['source_by_asset'][k];left=max(p,left);right=min(q,right)
        for rate in dict.fromkeys((v,*([.85,.75] if v>=.9 and item.get('retime_ok') else []))):
            span=n*rate/fps
            if right-left+1e-6<span:continue
            starts=[t,left,right-span]
            for lo,hi,_,_ in seen.get(sid,()):
                starts.extend((hi-off,lo-off-span))
            starts.extend(w['start'] for w in item.get('windows',[])[:5])
            starts.extend(z[0]for z in item.get('moments',[])[:4])
            for pos in dict.fromkeys(round(p,6)for p in starts if left-1e-6<=p<=right-span+1e-6):
                shot=[k,pos,n,rate,mv,tr]
                if shot!=x:yield shot


def _quality(cfg,u,s):
    row=ad._row(cfg,u,s)
    cost,flags,hits=story._facts(cfg,u,s)
    return row,cost,[i['covered'] for i in hits],[i['longest'] for i in row['craft']['timing']['matches']]


def _priority(cfg,u,x,l,r):
    exclusive=sum(1/len(g['assets']) for g in u.get('beats',[])+u.get('needs',[])
        if x[0] in g['assets'] and story._hits(l,r,*g['range']))
    return (exclusive, r-l)


def refine(cfg,segments):
    """Reserve scarce evidence first. Reject any loss of evidence or narrative coverage."""
    before=measure(cfg,segments);out=deepcopy(segments)
    tasks=[]
    for j,(u,s) in enumerate(zip(cfg['units'],out)):
        for h,(l,r,x) in enumerate(ad.spans(s['shots'])):
            if not u.get('locked') and not s.get('locked') and not u.get('events') and not u.get('preserve_shots'):
                tasks.append((_priority(cfg,u,x,l,r),j,h))
    attempts=[0]*len(out);logs=[[] for _ in out]
    totals=lambda rows:sum(i['overlap_frames']for i in rows)
    current=totals(before)
    # Reconsider earlier, less constrained shots as well as later repeats.
    for _,j,h in sorted(tasks):
        if current==0:break
        u=cfg['units'][j];s=out[j];x=s['shots'][h];seen=defaultdict(list)
        l=0
        for i,other in enumerate(out):
            for ix,y in enumerate(other['shots']):
                if (i,ix)==(j,h):continue
                if i==j and ix<h:l+=y[2]
                k,a,b,_=_source(cfg,y);seen[k].append((a,b,i,ix))
        overlaps=_overlap(cfg,x,seen)[0]
        if overlaps<max(2,round(.15*cfg['fps'])):continue
        base,loss,hits,beats=_quality(cfg,u,s);passed=ad._confirmed(base,u)
        old=cfg['assets'][x[0]]
        ranked=[]
        for alt in _variants(cfg,u,s,h,seen):
            remain=_overlap(cfg,alt,seen)[0]
            if remain>=overlaps:continue
            asset=cfg['assets'][alt[0]]
            change=alt[0]!=x[0]
            penalty=(.25 if change else 0)*x[2]+abs(x[3]-alt[3])*x[2]*.3
            # A different take of the same subject is preferable to a role change.
            if change:
                src=set(old.get('roles',[]));dst=set(asset.get('roles',[]))
                penalty+=.22*x[2]*(1-len(src&dst)/len(src|dst))
            penalty+=min(.07*x[2],abs(alt[1]-x[1])*.35)
            ranked.append((remain+penalty,penalty,alt))
        best=None
        for _,penalty,alt in sorted(ranked)[:30]:
            attempts[j]+=1
            trial=deepcopy(s);trial['shots'][h]=alt
            row,cost,coverage,cont=_quality(cfg,u,trial)
            if not passed.issubset(ad._confirmed(row,u)) or tuple(row['after'])>tuple(base['after']):continue
            if any(a<b for a,b in zip(coverage,hits)) or any(a<b for a,b in zip(cont,beats)):continue
            if cost>loss+.01:continue
            proposed=out.copy();proposed[j]=trial
            updated=totals(measure(cfg,proposed))
            net=current-updated-penalty
            if net>=1 and (best is None or net>best[0]):
                best=net,updated,trial
        if best:
            _,new_total,out[j]=best
            y=out[j]['shots'][h]
            logs[j].append(ad.edit('素材复用',l,f'{x[0]} {x[1]:.2f} 秒调整为 {y[0]} {y[1]:.2f} 秒，全片少重复 {current-new_total} 帧'))
            current=new_total
    after=measure(cfg,out)
    for j,(old,new) in enumerate(zip(before,after)):
        delta=old['overlap_frames']-new['overlap_frames']
        new.update(saved_frames=delta,before_frames=old['overlap_frames'],edits=logs[j],trials=attempts[j])
        new['summary']=f"重复 {old['overlap_frames']} → {new['overlap_frames']} 帧，指定回看 {new['allowed_frames']} 帧"
    return out,after
