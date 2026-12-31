"""Compose only from the same editor's verified candidates."""
from copy import deepcopy
from itertools import combinations
from . import revision_review as rr, auto_director as ad, context_link, semantic_recheck


def _covers(seg,left,right):
    return [(max(a,left),min(b,right),x[0]) for a,b,x in ad.spans(seg['shots']) if left<b and right>a]


def _sound(unit,seg,row):
    fx=seg.get('fx',[])
    targets=[d for d in unit.get('sound_intent',[]) if d.get('type')=='cue' and 'range' in d]
    met=sum(any(x in d.get('sounds',[]) and d['range'][0]<=f<d['range'][1] for f,x in fx) for d in targets)
    flaws=len(row.get('joint',{}).get('flags',[]))
    events=row.get('joint',{}).get('events',[])
    late=sum(abs(e.get('offset_ms') or 0)>75 for e in events if e.get('kind') in {k for _,k in fx})
    return 1.4*met-.42*max(0,len(fx)-met)-.5*flaws-.6*late


def _verify(cfg,u,base,candidate,check):
    if not check(cfg,u,base,candidate):return False
    linked,log=context_link.apply(cfg,u,candidate,candidate)
    fixed,more=semantic_recheck.refine(cfg,u,candidate,linked)
    if fixed!=candidate or any(e['action']=='review' for e in log+more):return False
    return not ad._record(ad._row(cfg,u,candidate),u)['errors']


def _labels(cfg,u,base,other,check):
    from .tutorial_clarity import utility
    fixed=list(base.get('labels',[]))
    donor=[x for x in other.get('labels',[]) if x not in fixed and
           _covers(base,*x[:2])==_covers(other,*x[:2])]
    best=base
    top=utility(cfg,u,base)
    for n in range(1,min(3-len(fixed),len(donor))+1):
        for extra in combinations(donor,n):
            tags=sorted(fixed+list(extra))
            if sum(z[1]-z[0] for z in tags)>u['frames']*.68:continue
            if any(x[1]>y[0] for x,y in zip(tags,tags[1:])):continue
            if len({x[-1] for x in tags})<len(tags):continue
            proposal=dict(base,labels=tags)
            value=utility(cfg,u,proposal)
            if value>top+.05 and _verify(cfg,u,base,proposal,check):
                best,top=proposal,value
    return best


def assemble(cfg,u,pair,rows,screen,q,check):
    """Choose the visual track first, then useful annotations and coherent sound."""
    name=screen['candidates'][q]['name'];alt=screen['candidates'][1-q]['name']
    base,other=pair[q],pair[1-q]
    c=screen['candidates'][1-q]
    seg=deepcopy(base)
    why=[];labels=sound=name
    active=(u.get('tutorial_hints') and not c['blocked'] and not u.get('events') and
            not any(t.get(f) for t in (u,base,other) for f in ('locked','preserve_shots','preserve_labels','preserve_audio'))
            and not any(cfg['assets'][x[0]].get(f) for x in base['shots']+other['shots']
                        for f in ('locked','screen','reading')))
    if active:
        facts=c.get('content',{})
        if not any(t.get('confirmed_labels') for t in (u,base,other)) and not (facts.get('conflicts') or facts.get('missed') or facts.get('blocked')) and facts.get('label_hits')==facts.get('label_tests'):
            selected=_labels(cfg,u,seg,other,check)
            if selected!=seg:
                labels='组合' if seg.get('labels') else alt
                seg=deepcopy(selected)
                why.append('保留主画面，补入'+alt+'中同一主体、相同时段且不重叠的提示')
        pinned=any(t.get('confirmed_fx') for t in (u,base,other))
        if not pinned and _sound(u,other,rows[1-q])>_sound(u,base,rows[q])+.3:
            trial=deepcopy(seg)
            for key in ('fx','music','dips'):
                trial.pop(key,None)
                if key in other:trial[key]=deepcopy(other[key])
            if (trial!=seg and len(trial.get('fx',[]))<=3 and all(
              _covers(base,t,t+1)==_covers(other,t,t+1)
              for t,_ in trial.get('fx',[])) and _verify(cfg,u,seg,trial,check)):
                seg,sound=trial,alt
                why.append('采用'+alt+'的声轨，优先满足提示时机并减少无关音效')
    if not why:why=['没有能安全补充信息或改善声音的另一稿图层' if active else '保留本段完整声画组合']
    info=dict(picture=name,labels=labels,sound=sound,reason='。'.join(why),changed=seg!=base,
              before=rr.digest(base),after=rr.digest(seg))
    return seg,info


def annotate(row,screen,s):
    local=screen['local43']
    if not local['changed']:return
    reason=local['reason']
    event=dict(kind='局部择优',frame=0,action='apply',text=reason)
    row['automation']['edits'].append(event)
    row['automation']['status']='review' if row['automation']['remaining'] else 'repaired'
    row['changes'].append(reason)
    row['linkage'].append(event)
    row.setdefault('editorial39',dict(summary='局部择优',items=[]))['items'].append(event)
    screen['reasons'].append(reason)
    block=row['narrative']
    for x in block['choices']:x['selected']=False
    block['choices'].append(dict(name='局部择优',selected=True,sha256=rr.digest(s),plan=deepcopy(s),
                                 reason=reason,score=screen['candidates'][int(local['picture']=='复审')]['score']))
    block['summary']=reason
    row['automation']['section_plans']=len(block['choices'])
