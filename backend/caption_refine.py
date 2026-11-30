"""Repair display captions without recompiling audio or rebuilding the timeline.

All automatic split clocks come from actual ASR word ends, never character-rate
interpolation. Approximate transcript matches may locate exact local boundaries;
unmatched boundaries stay unresolved rather than inventing a clock.
"""
from __future__ import annotations
import copy,math
from difflib import SequenceMatcher
from . import core,narration,narration_local_review,production as pr
from . import caption_layout

def indexed(text):
    chars=[];positions=[]
    for i,c in enumerate(text):
        if c.isalnum():chars.append(c.lower());positions.append(i)
    return ''.join(chars),positions

def split_caption(c,words,max_chars=28):
    target,positions=indexed(c['text'])
    if len(target)<=max_chars:return [copy.deepcopy(c)],None
    if any(not isinstance(w.get('text'),str) or any(type(w.get(k)) not in (int,float) or not math.isfinite(w[k]) for k in ('start','end')) or w['end']<w['start'] for w in words):
        return [copy.deepcopy(c)],'已有字音时间无效，未据此分段'
    words=[w for w in words if w['start']>=c['start']-.002 and w['end']<=c['end']+.002]
    if any(b['start']<a['end']-.002 for a,b in zip(words,words[1:])):
        return [copy.deepcopy(c)],'已有字音重叠或错序，需局部复核'
    source='';ends=[]
    for w in words:
        token=indexed(w['text'])[0]
        source+=token
        if token:ends.append((len(source),float(w['end'])))
    matcher=SequenceMatcher(None,source,target,autojunk=False)
    if not source or matcher.ratio()<.8:return [copy.deepcopy(c)],'字音与修订文字不能可靠对应，需局部复核'
    equal={}
    for a,b,n in matcher.get_matching_blocks():
        for j in range(n):equal[a+j]=b+j
    candidates=[]
    for k,t in ends:
        # Three exact characters on both sides bind a word boundary. Nothing
        # derives time from the number of displayed characters.
        if not 3<=k<=len(source)-3:continue
        indices=[equal.get(j) for j in range(k-3,k+3)]
        if any(x is None for x in indices):continue
        if indices!=list(range(indices[0],indices[0]+6)):continue
        cut=equal[k]
        if not 0<cut<len(target):continue
        # Do not break an English product name or a decimal number internally.
        left,right=target[cut-1],target[cut]
        if left.isascii() and right.isascii() and left.isalnum() and right.isalnum():continue
        display=positions[cut]
        if c['start']+.08<t<c['end']-.08:candidates.append((cut,display,t))
    chosen=[];cursor=0;clock=c['start']
    while len(target)-cursor>max_chars:
        options=[x for x in candidates if cursor+max(4,max_chars//3)<=x[0]<=cursor+max_chars and x[2]>clock+.12]
        if not options:return [copy.deepcopy(c)],'没有安全的字音分行点，未按字数估算时间'
        punct=[x for x in options if c['text'][max(0,x[1]-1):x[1]] in ' ，。；！？、,;!?']
        item=(punct or options)[-1];chosen.append(item);cursor,_,clock=item
    output=[];offset=0;clock=c['start']
    for _,pos,t in chosen:
        text=c['text'][offset:pos].strip()
        output.append({'start':clock,'end':t,'text':text})
        offset=pos;clock=t
    output.append({'start':clock,'end':c['end'],'text':c['text'][offset:].strip()})
    assert indexed(''.join(x['text'] for x in output))[0]==target
    return output,None

def word_clock(p,caption,default,cache):
    if caption.get('words'):return caption['words']
    mapping=(p.get('voice_compilation') or {}).get('mapping',[])
    take=next((t for t in mapping if t['start']<=caption['start']+.002 and t['end']>=caption['end']-.002),None)
    if not take:return []
    rid=take.get('source_review_id')
    if rid:
        if rid not in cache:cache[rid]=narration_local_review.for_take(p,take,default)[0]
        caps=cache[rid]
    else:caps=default
    delta=take['start']-take['source_start'];result=[]
    for cap in caps:
        for w in cap.get('words',[]):
            if w['start']>=take['source_start']-.002 and w['end']<=take['source_end']+.002:
                result.append(dict(text=w['text'],start=w['start']+delta,end=w['end']+delta))
    return result

def build(p,args):
    q=copy.deepcopy(p);caps=q['captions'];seen=set();corrections=[]
    from . import caption_regression
    evidence,evidence_scope=caption_regression.words(p) if args.get('replacements') else ([], '没有文字替换')
    conflicts=[]
    for item in args.get('replacements',[]):
        i=item['index']
        if i in seen or i>=len(caps):raise ValueError('字幕编号重复或不存在')
        seen.add(i)
        if caps[i]['text']!=item['expected_text']:raise ValueError('字幕内容已变化，请重新读取后修改')
        text=item['text'].strip()
        if not text or len(text)>200:raise ValueError('修订字幕需要1至200个字符')
        conflicts.extend(dict(x,index=i) for x in caption_regression.check(p['captions'][i],text,evidence))
        caps[i]['text']=text;caps[i].pop('words',None);corrections.append(i)
    if conflicts:
        return copy.deepcopy(p),{'revision':p['revision'],'can_apply':False,'issues':conflicts,'speech_check':evidence_scope,
            'scope':'未保存任何字幕修改；同批修改整体保留原状，原音未改。'}
    result=[];splits=[];unresolved=[];cache={}
    if args.get('reflow',True) and p.get('voice_compilation'):
        errors=narration.compilation_issues(p)
        if errors:raise ValueError('原始口播或编译记录已变化，不能使用过期字音')
        _,_,default=narration.source_state(p)
    else:default=[]
    for i,c in enumerate(caps):
        rows=[c];problem=None
        if args.get('reflow',True):rows,problem=split_caption(c,word_clock(p,c,default,cache))
        if len(rows)>1:splits.append({'index':i,'parts':len(rows)})
        if problem:unresolved.append({'index':i,'start':c['start'],'end':c['end'],'text':c['text'],'reason':problem})
        result.extend(rows)
    apply_captions(p,q,result)
    overflow=caption_layout.issues(result,(q.get('production') or {}).get('plan',{}).get('caption_size',48))
    report={'revision':p['revision'],'before':len(caps),'after':len(result),'corrected_indices':corrections,
            'split_count':len(splits),'splits':splits,'unresolved':unresolved,'issues':overflow,
            'readability_candidates':caption_layout.readability(result),
            'can_apply':True,'renderable':not overflow,'speech_check':evidence_scope,
            'scope':'只修显示字幕；自动分段仅用已有ASR字音。没有听审或改动音频。'}
    return q,report

def apply_captions(p,q,result):
    """Bind display-only changes while retaining the actual prepared sound."""
    q['captions']=result
    # Display-only edits do not alter any cue time or audible track. Rebind an
    # already current design; never resurrect a design stale for another reason.
    from . import sound_design
    if p.get('sound_design') and sound_design.current_design(p):
        q['sound_design']['timeline_signature']=sound_design.timeline_signature(q)
    # These are display-only edits. Keep the immutable audio selection, raw
    # transcript, scenes, sound design, listening windows and mixed audio intact.
    if q.get('production'):
        if q['production'].get('origin')!='workbench':raise ValueError('旧导入制作计划请先复制为可编辑原生工程')
        m=q['production']['plan'];m['captions']=copy.deepcopy(result)
        pr.validate(m,q)
        q['production']['plan_digest']=pr.digest(m);q['production']['project_basis']=pr.basis(q)
        from .production_build import mix_basis
        q['production']['mix_basis']=mix_basis(q)

def refine(args):
    with core.TASK_LOCK,core.LOCK:
        core.ensure_idle(args['project_id']);p=core.get_project(args['project_id'])
        if p['revision']!=args['expected_revision']:raise ValueError('工程版本冲突，请重新读取')
        if p.get('production'):
            state=pr.status(p,True)
            if not state.get('ready'):raise ValueError('制作计划已过期，请先修复来源：'+'；'.join(state.get('issues',[])))
        q,report=build(p,args)
        if args.get('dry_run',True):return dict(report,dry_run=True)
        if not report['can_apply']:raise ValueError(core.dump(report))
        if q['captions']==p['captions']:return dict(report,changed=False)
        core.commit_change(p,q,'按字音修订显示字幕，不改口播和镜头')
        return dict(report,changed=True,revision=q['revision'])
