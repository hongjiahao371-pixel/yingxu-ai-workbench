"""Revision checks in segment frames and source seconds. No provider or file access."""
from __future__ import annotations
from copy import deepcopy
from math import isfinite
import json,hashlib,re
from collections import defaultdict
from . import edit_craft

def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False).encode()).hexdigest()

def clean(s):
    return re.sub(r'[\s，。？！,.：:、!?-]+','',s).upper()

def finite(x):
    return type(x) in (float,int) and isfinite(x)

def need(ok,text):
    if not ok: raise ValueError(text)

def summary(rows,scope,verified=False):
    return dict(scope=scope,verified=verified,sections=rows,summary=dict(
        errors=sum(i['level']=='error' for r in rows for i in r['issues']),
        warnings=sum(i['level']=='review' for r in rows for i in r['issues']),
        changes=sum(len(r['changes']) for r in rows)))

def inspect_unit(u,s,assets,fps,fix=False):
    n=u['frames']
    issues=[];changes=[];events=[];hits=[]; conflict=set()
    def issue(text,f=0,level='review',code='context'):
        issues.append(dict(level=level,text=text,frame=int(f),code=code))
    need(type(n)==int and n>0 and s['id']==u['id'],'段号、长度与锁定计划不一致')
    shots=s['shots']
    need(len(shots)>0,'没有镜头')
    spans=[];k=0
    for item in shots:
        key,t,count,rate,move,cut=item
        need(key in assets and finite(t) and type(count)==int and count>0 and finite(rate) and rate>0,'镜头字段不合法')
        a=assets[key]; lo,hi=a['start'],a['end']
        end=hi-count*rate/fps
        if fix and not a.get('still') and end<lo and (hi-lo)*fps/count>=.6:
            old=rate
            rate=item[3]=int((hi-lo)*fps/count*10000)/10000
            end=hi-count*rate/fps
            changes.append(f'{key} 速度 {old:g} 降至 {rate:g}，避免超出可用素材')
        if not a.get('still') and (t<lo or t>end+1e-5):
            if fix and end>=lo:
                item[1]=round(min(end,max(lo,t)),6)
                changes.append(f'{key} 入点限制在可用范围，调整为 {item[1]:g} 秒')
            else:issue(f'{key} 原片范围不足',k,'error','source')
        spans.append((k,k+count,item));k+=count
    need(k==n,'提交的总帧数与锁定口播长度不符')
    groups=defaultdict(list)
    for key,at,target,word in u.get('events',[]):
        need(key in assets and finite(at) and type(target)==int and 0<=target<n and clean(word),'动作标记不合法')
        groups[key].append((at,target,word))
    for key,marks in groups.items():
        slots=[z for z in spans if z[2][0]==key]
        marks.sort(key=lambda m:m[1])
        # Only move source in-points with a unique chronological shot/event mapping.
        if fix and len(slots)==len(marks) and all(a[0]<b[0] for a,b in zip(marks,marks[1:])):
            for (l,r,x),(src,target,word) in zip(slots,marks):
                _,t,_,v,*_=x
                if not l<=target<r:continue
                safe=src-(target-l)*v/fps
                if assets[key]['start']<=safe and safe+(r-l)*v/fps<=assets[key]['end'] and abs(t-safe)*fps/v>.5:
                    x[1]=round(safe,6)
                    changes.append(f'{word} 保留原剪点，源入点由 {t:g} 秒移到 {x[1]:g} 秒')
        for src,target,word in marks:
            found=[]
            for l,r,x in slots:
                point=l+(src-x[1])*fps/x[3]
                if l-.0001<=point<r-.0001:found.append((round(point),l))
            if len(found)!=1:
                issue(f'{word} 的动作出现 {len(found)} 次，需核对原片及所选区间',target,'error','missing_action')
                events.append(dict(word=word,target=target,actual=None,delta=None))
            else:
                f,l=found[0];d=f-target
                events.append(dict(word=word,target=target,actual=f,delta=d))
                if abs(d)>u.get('tolerance',3):
                    issue(f'{word} 动作在 {f} 帧，目标 {target} 帧，偏差 {d:+d} 帧',target,'error','offset')
                if f-l<u.get('lead',4):
                    issue(f'{word} 只有 {f-l} 帧引入，检查是否截掉动作起势',l,'review','lead')
    kept=[];occupied=[]
    for tag in s.get('labels',[]):
        l,r,place,kind,text=tag
        need(type(l)==type(r)==int and 0<=l<r<=n and isinstance(text,str),'图注或时间无效')
        matches=[(t,word) for marks in groups.values() for _,t,word in marks if clean(word) in clean(text)]
        if fix and len(matches)==1:
            t,word=matches[0]
            if l!=t:
                later=[q for marks in groups.values() for _,q,_ in marks if q>t]
                tag[0],tag[1]=t,min(t+r-l,n,*later)
                changes.append(f'{word} 图注移至报读帧 {t}')
                l,r=tag[:2]
        cue_text=''.join(clean(t) for a,b,t in u['cues'] if a<r and b>l)
        if fix and kind not in ('progress','number') and len(clean(text))>=2 and clean(text) in cue_text:
            changes.append(f'移除重复字幕的图注「{text}」');continue
        if len(clean(text))>=2 and clean(text) in cue_text:
            issue(f'图注「{text}」重复字幕，确认是否有补充价值',l,'review','repeat')
        for a,b,p in occupied:
            if place==p and min(b,r)>max(a,l):
                issue('同一位置同时有两条图注',max(a,l),'error','collision')
        for a,b,caption in u['cues']:
            if a>=r or l>=b:continue
            visible={clean(word) for marks in groups.values() for _,_,word in marks if clean(word) in clean(caption)}
            if visible and matches and visible.isdisjoint(clean(w) for _,w in matches):
                issue(f'图注「{text}」与字幕「{caption}」冲突',max(a,l),'error','conflict')
                conflict.update(range(max(a,l),min(b,r)))
        occupied.append((l,r,place));kept.append(tag)
    if fix:s['labels']=kept
    total=0;edge=0
    for a,b,_ in sorted(occupied):
        total+=max(0,b-max(edge,a)); edge=max(edge,b)
    if total/n>.68:issue('额外图注超过本段时长的 68%，检查画面是否还需要文字解释',0,'review','density')
    for req in u.get('needs',[]):
        a,b=req['range'];duration=0
        for l,r,x in spans:
            if x[0] not in req['assets']:continue
            start=max(a,l);end=min(b,r)
            if req.get('source'):
                src_lo,src_hi=req['source']
                start=max(start,l+(src_lo-x[1])*fps/x[3]);end=min(end,l+(src_hi-x[1])*fps/x[3])
            duration+=max(0,end-start)
        ok=duration>=req.get('min',1)
        hits.append(dict(name=req['text'],overlap=round(duration),ok=ok))
        if not ok:issue(req['text']+f'，有标记依据的画面仅覆盖 {round(duration)} 帧',a,'review','evidence')
    for i,(l,r,x) in enumerate(spans):
        if i and x[0]==spans[i-1][2][0] and x[5]!='cut':
            issue('同源连续镜头使用转场，检查是否产生跳动',l,'review','transition')
    return dict(name=u.get('name',str(s['id'])),frames=n,shots=len(shots),labels=len(kept),
        coverage=round(total/n*100,1),tag_frames=total,issues=issues,changes=changes,events=events,evidence=hits,conflict_frames=len(conflict))

def rank(row):
    # Only objective regressions trigger automatic fallback, never impose an aesthetic score.
    return (sum(i['level']=='error' for i in row['issues']),row['conflict_frames'],
            sum(abs(e['delta']) if e['delta']!=None else row['frames'] for e in row['events']))

def evaluate(schema,plan,previous=None,correct=False):
    fps=schema['fps']
    need(finite(fps) and fps>0,'帧率非法')
    units=schema['units'];a=schema['assets']
    work=deepcopy(plan);rows=[]
    need(len(units)==len(work['segments']) and (previous is None or len(units)==len(previous['segments'])),'段落数不一致')
    for j,(u,s) in enumerate(zip(units,work['segments'])):
        orig=inspect_unit(u,s,a,fps)
        choices=[(orig,deepcopy(s),'本稿')]
        if correct:choices.append((inspect_unit(u,s,a,fps,True),deepcopy(s),'确定性修正'))
        if correct and u.get('events') and rank(choices[-1][0])[0]:
            split=compare_slots({'units':[u],'min_frames':schema.get('min_frames',1)},dict(segments=[plan['segments'][j]]))['segments'][0]
            candidate=inspect_unit(u,split,a,fps,True)
            candidate['changes'].insert(0,'同源连续动作重新分配镜内时长，保留总长')
            if rank(candidate)<rank(choices[-1][0]):choices.append((candidate,split,'动作修正'))
        if previous is not None:
            old=deepcopy(previous['segments'][j])
            choices.append((inspect_unit(u,old,a,fps),deepcopy(old),'上一稿'))
            if correct:choices.append((inspect_unit(u,old,a,fps,True),old,'上一稿修正'))
        # In a tie prefer simple fixes on this take. Audit-only never mutates the candidate.
        if correct:
            row,out,decision=min(choices,key=lambda z:(rank(z[0]),z[2].startswith('上一稿'),not z[2].endswith('修正')))
            if decision.startswith('上一稿'): row['changes'].insert(0,'复审引入更多客观错误，本段回退后重查')
            work['segments'][j]=out
        else:row,decision=deepcopy(orig),'仅分析'
        row['before']=list(rank(orig)); row['after']=list(rank(row));row['decision']=decision if row['changes'] else '保留'
        if previous:
            row['prior']=list(rank(next(z[0]for z in choices if z[2]=='上一稿')))
        row["start_frame"]=sum(r["frames"] for r in rows)
        row["craft"]=edit_craft.inspect(u,work["segments"][j],a,fps)
        rows.append(row)
    report=summary(rows,'按已提供的动作时刻、字幕、可用区间和证据检查。缺少标记的镜头需要实看。')
    report.update(source=digest(plan),result=digest(work),schema=digest(schema))
    return work,report


def bind(p,report):
    p['revision_review']={'revision':p['revision'],'report':report,'hash':digest([p['scenes'],p.get('captions',[]),p['fps'],p.get('sound_design'),p.get('mix_path'),p.get('revision_inputs')])}

def read(p):
    from . import director_plan
    rec=p.get('revision_review')
    if rec and rec['revision']==p['revision'] and rec['hash']==digest([p['scenes'],p.get('captions',[]),p['fps'],p.get('sound_design'),p.get('mix_path'),p.get('revision_inputs')]):
        return rec['report']
    rows=[];fps=p['fps']
    shots=list(director_plan.clock(p))
    records=[]
    if p.get('id'):
        from . import director
        records=director._records(p,director._read(p['id']))
    for idx,section in enumerate(director_plan.windows(p)):
        a,b=director_plan.bounds(p,section)
        selected=director_plan.overlapping(p,section,shots)
        flags,_=director_plan.changes(p,section,selected,records)
        duration=max(b-a,1);n=0;covered=0
        for slot in selected:
            s=slot['scene'];items=s.get('labels',[])
            n+=len(items)
            if items:covered+=min(slot['end'],b)-max(a,slot['start'])
        rows.append(dict(name=section.get('title') or section.get('kind') or str(idx+1),frames=duration,shots=len(selected),labels=n,start_frame=a,
            craft=edit_craft.project(p,section,selected,a,b,records),
            coverage=round(covered/duration*100,1),issues=[dict(level='review',frame=0,text=x) for x in flags],changes=[]))
    return summary(rows,'原有复核记录已失效。' * bool(rec)+'按当前时间线初筛。覆盖率按带原生图注的镜头估算，不含外部透明图层。未提供的动作或声音证据需人工核对。')

def compare_slots(schema,plan):
    # Adjacent shots of the same take can be split across an event. Allocate
    # headroom by moving only internal boundaries of a fully tagged run.
    work=deepcopy(plan)
    for s,u in zip(work['segments'],schema['units']):
        shots=s['shots']
        marks=u.get('events',[])
        if not marks:continue
        for key in set(m[0] for m in marks):
            targets=sorted(m[2] for m in marks if m[0]==key)
            idx=[i for i,x in enumerate(shots) if x[0]==key]
            if not idx or len(idx)!=len(targets) or idx[-1]-idx[0]+1!=len(idx):continue
            l=sum(x[2] for x in shots[:idx[0]])
            r=l+sum(shots[i][2] for i in idx)
            if targets[0]<l or targets[-1]>=r:continue
            points=[l]+[round((a+b)/2) for a,b in zip(targets,targets[1:])]+[r]
            if any(y-x<schema.get('min_frames',1)for x,y in zip(points,points[1:])):continue
            for i,left,right in zip(idx,points,points[1:]):shots[i][2]=right-left
    return work


def parse_response(text,limit=6000):
    """Recover only unquoted enum atoms, ignoring quoted text. Never evaluate code."""
    need(len(text.encode('utf8'))<=limit,'输出超预算')
    fixes=[]
    try:data=json.loads(text)
    except json.JSONDecodeError:
        def quote(m):
            if not m[1]:return m[0]
            fixes.append('补齐枚举引号 '+m[1])
            return json.dumps(m[1])
        data=json.loads(re.sub(r'"(?:\\.|[^"\\])*"|(?<=[,\[])\s*(TL|TR|ML|MR|TC|tag|number|note|progress|still|in|out|tight|snap|fade|cut)(?=\s*[,\]])',quote,text))
    for unit in data['segments']:
        values=unit.get('focus',[])
        if len(values)>3:
            unit['focus']=values[:3];fixes.append(f'第 {unit["id"]} 段仅保留前三个强调词')
    return data,fixes
