"""Compact, source-bound evidence for one spoken take; never an acceptance score."""
import json,math
from difflib import SequenceMatcher
from . import core,narration,narration_checks as checks,narration_verification as verify
from . import narration_source_checks as source_checks,narration_local_review as local

SCOPE='按同一选段汇集当前字幕、实际剪后识别、文稿候选与原音线索；均非听审或正确剪点结论。优先级只是核对顺序，不自动删音或通过验收。'
LIMITS=[
    '原音局部识别和剪后识别可能来自同一个识别模型，不是两次独立听审；两份转写相同也可能同时误识别。',
    '识别与文稿不同时，只能称文字差异或疑似识别错误，不能据此断言字幕正确、原音没有缺字或剪点无误；数值差异尤其需要核对。',
    '字音结束到选段结束之间没有转写，既不证明静音，也不证明字尾被剪掉。字音之间的时间空档同样只是停顿候选，实际声音需另行核对。',
]

def report(p):
    path=verify.destination(p)
    if not path.is_file():raise ValueError('先运行 narration_verify，再读取同段核对包')
    value=json.loads(path.read_text('utf8'))
    if value.get('binding')!=verify.binding(p):raise ValueError('剪后识别依据已过期，重新运行 narration_verify')
    return value

def take(p,tid):
    rows=[t for t in p['voice_compilation']['mapping'] if t['take_id']==tid]
    if len(rows)!=1:raise ValueError('需要唯一的实际编译 take_id')
    return rows[0]

def words_for(t,transcript):
    words=[]
    for ci,c in enumerate(transcript):
        if c['end']<=t['start'] or c['start']>=t['end']:continue
        if not c.get('words'):raise ValueError('此段剪后识别没有逐字时间，不能据此重建字幕时间')
        for w in c['words']:
            a,b=w['start'],w['end']
            if any(type(v) not in (int,float) or not math.isfinite(v) for v in (a,b)) or b<a:raise ValueError('剪后字音时间无效')
            if (b<=t['start'] and a<t['start']) or a>=t['end']:continue
            if a<t['start']-.002 or b>t['end']+.002:raise ValueError('剪后字音跨选段边界，需局部复查')
            if not isinstance(w.get('text'),str):raise ValueError('剪后字音文字无效')
            words.append({'index':len(words),'start':a,'end':b,'text':w['text'],'transcript_index':ci})
    if not words:raise ValueError('此段没有可用剪后字音，不能制造字幕时间')
    if any(b['start']<a['end']-.002 for a,b in zip(words,words[1:])):raise ValueError('剪后字音重叠或错序，需局部复查')
    return words

def evidence_id(p,r,t,words):
    return narration.digest({'binding':r['binding'],'take':t,'words':words})


def source_excerpts(p,t,available):
    """Show source-ASR differences in the packet, without importing padded words."""
    reports=[]
    for row in available:
        try:r=local.load(p,row['review_id'])
        except (ValueError,OSError):continue
        covers=r['start']<=t['source_start']+.002 and r['end']>=t['source_end']-.002
        reports.append((covers,r))
    reports.sort(key=lambda x:(x[0],x[1].get('created','')),reverse=True)
    result=[]
    for covers,r in reports[:3]:
        complete=[];boundary=[]
        for c in r['captions']:
            for w in c['words']:
                if w['end']<=t['source_start'] or w['start']>=t['source_end']:continue
                if w['start']<t['source_start']-.002 or w['end']>t['source_end']+.002:
                    boundary.append({**w,'crosses_selection_boundary':True})
                else:complete.append(w['text'])
        result.append({'review_id':r['id'],'start':r['start'],'end':r['end'],'covers_selection':covers,
            'complete_words_text':''.join(complete),'boundary_words':boundary,
            'note':'原音局部ASR在保留范围内的完整字音；窗口外字音未混入。跨边界字音另列，不能从识别文字判断实际切干净或完整。与显示/剪后识别不同需核对，不默认某一份正确。'})
    return result

def context(p,r,tid):
    t=take(p,tid);words=words_for(t,r['transcript'])
    return t,words,evidence_id(p,r,t,words)

def rows_for(p,r):
    from . import caption_layout
    _,_,caps=narration.source_state(p)
    mapping=p['voice_compilation']['mapping']
    missing=[]
    def source_caps(t,c):
        try:return local.for_take(p,t,c)[0]
        except (ValueError,OSError) as exc:
            missing.append({'kind':'source_review_unavailable','take_id':t['take_id'],
                'review_id':t.get('source_review_id'),'reason':str(exc),
                'source_segments':[{'take_id':t['take_id'],'start':t['source_start'],'end':t['source_end']}],
                'explanation':'此段原音复查证据不可用，不使用旧结果或偷偷回退到另一份识别；当前剪后音轨与字幕仍可读取，需恢复证据或重新复查原音。'})
            return []
    clues=source_checks.findings(mapping,caps,resolve_caps=source_caps)+missing
    result=[]
    cut_edges={c['take_id']:c.get('edge_metrics',{}) for c in p['voice_compilation'].get('cut_reviews',[])}
    for index,t in enumerate(mapping):
        displays=[(i,c) for i,c in enumerate(p['captions']) if c['start']<t['end']-.0001 and c['end']>t['start']+.0001]
        recognized=[c for c in r['transcript'] if c['start']<t['end']-.0001 and c['end']>t['start']+.0001]
        text=''.join(c['text'] for _,c in displays);actual=''.join(c['text'] for c in recognized)
        selected=[x for x in clues if x.get('take_id')==t['take_id'] or x.get('first_take_id')==t['take_id']]
        differences=[i for i,x in enumerate(r['issues']) if any(s['take_id']==t['take_id'] for s in x.get('source_segments',[]))]
        flags=[]
        # Whole-take ASR can collapse several attempts into one apparently
        # correct word. Surface its actual clock even if captions match exactly.
        timing=[]
        for candidate in local.timing_candidates(recognized,t['start'],t['end']):
            lo=max(t['start'],candidate['start']);hi=min(t['end'],candidate['end'])
            if hi<lo:continue
            scale=t.get('speed',1)
            sa=t['source_start']+(lo-t['start'])*scale
            sb=t['source_start']+(hi-t['start'])*scale
            timing.append({**candidate,'kind':'compiled_'+candidate['kind'],
                'source_segments':[{'take_id':t['take_id'],'start':sa,'end':sb}],
                'explanation':'实际剪后识别的单字异常拉长或多个字音挤在同一时刻，可能掩盖重录。仅为复查线索；请用更短、互不重叠的原音窗口核对，不自动删音，也不能以转写只出现一遍排除重复。'})
        edge_flags=[{'kind':'voiced_cut_edge_candidate','edge':edge,'rms_dbfs':value['rms_dbfs'],
                     'source_time':t['source_start' if edge=='head' else 'source_end'],
                     'explanation':'实际解码的剪点10毫秒窗口仍有明显声音；ASR文字完整也可能截断字尾。读取局部原音和signal低电平区间后核对，不自动移动剪点或判定错误。'}
                    for edge,value in cut_edges.get(t['take_id'],{}).items()
                    if edge in ('head','tail') and value.get('quiet') is False and value.get('rms_dbfs',-120)>-40]
        for i,c in displays:
            duration=c['end']-c['start'];length=len(checks.normalize(c['text']))
            if length>=6 and (duration<.6 or length/max(duration,.001)>12):flags.append({'kind':'caption_timing_candidate','caption_index':i,'start':c['start'],'end':c['end'],'text':c['text']})
            flags.extend(dict(x,caption_index=i) for x in caption_layout.readability([c]))
        score=SequenceMatcher(None,checks.normalize(text),checks.normalize(actual),autojunk=False).ratio()
        repeat=any('repeat' in x['kind'] or 'restart' in x['kind'] for x in selected)
        repeat=repeat or any(r['issues'][i]['kind']=='asr_repeat_candidate' for i in differences)
        # Heuristics order the queue, never suppress evidence or decide edits.
        source_unavailable=any(x['kind']=='source_review_unavailable' for x in selected)
        priority=3 if repeat or flags or timing or edge_flags or source_unavailable or (text and not actual) else 2 if score<.8 or selected else 1 if differences else 0
        result.append({'index':index,'take_id':t['take_id'],'start':t['start'],'end':t['end'],
            'source_start':t['source_start'],'source_end':t['source_end'],'display_text':text,'recognized_text':actual,
            'caption_indices':[i for i,_ in displays],'difference_indices':differences,'text_similarity':round(score,3),
            'source_candidate_count':len(selected),'source_evidence_available':not source_unavailable,
            'timing_candidates':flags,'compiled_timing_candidates':timing,'cut_edge_candidates':edge_flags,'priority':priority})
    return result,clues

def read(p,r,args):
    from . import agent_project_read,content_audit,narration_focus
    rows,clues=rows_for(p,r);tid=args.get('take_id')
    if not tid:
        ordered=sorted(rows,key=lambda x:(-x['priority'],x['index']))
        return agent_project_read.bounded_page(p,args,ordered)|{'available':True,'current':True,'scope':SCOPE,
            'ordering':'优先重复线索、剪后异常字音时长、有声剪点、疑似显示过快/堆叠长句/缺识别，再看差异；index是实际选段顺序，不是排序后的offset。',
            'next':'narration_read(section=verification_takes,take_id=...)取单段字音与原音复查范围；一次完成一处再继续。'}
    row=next((x for x in rows if x['take_id']==tid),None)
    if row is None:raise ValueError('选段不存在')
    t=take(p,tid);reason=None;words=[];eid=None
    try:_,words,eid=context(p,r,tid)
    except ValueError as e:reason=str(e)
    selected=[x for x in clues if x.get('take_id')==tid or x.get('first_take_id')==tid]
    windows=[];cursor=max(0,t['source_start']-.25);end=min(p['source_transcript']['duration'],t['source_end']+.25)
    while cursor<end-.001:
        stop=min(cursor+30,end);windows.append({'start':round(cursor,6),'seconds':round(stop-cursor,6)})
        cursor=stop
    display_match=next((x for x in content_audit.analyze(p)['alignment'] if x['take_id']==tid),None)
    # Script retrieval is independent per row. Do not realign the entire film
    # every time the agent opens one take; retain the full script for ambiguity.
    spoken_matches=content_audit.align(checks.selected_rows([t],r['transcript']),content_audit.script_lines(p.get('script','')))
    spoken_match=next((x for x in spoken_matches if x['take_id']==tid),None)
    spoken=bool(spoken_match and spoken_match['status']=='matched')
    alignment=spoken_match if spoken else display_match
    available=[x for x in narration_focus.review_index(p) if x['start']<end and x['end']>t['source_start']]
    return {'project_id':p['id'],'revision':p['revision'],'available':True,'current':True,**row,
        'evidence_id':eid,'word_timing_unavailable':reason,'words':words,
        'captions':[{'index':i,**{k:p['captions'][i][k] for k in ('start','end','text')}} for i in row['caption_indices']],
        'script_candidate':alignment,'script_match_basis':'compiled_asr' if spoken else 'display_captions',
        'display_script_candidate':display_match,'source_candidates':selected,'available_source_reviews':available,
        'source_review_excerpts':source_excerpts(p,t,available),
        'source_review_windows':windows,'scope':SCOPE,'interpretation_limits':LIMITS,
        'signal_query':{'section':'verification_signal','take_id':tid,'start':t['start']}|({'seconds':min(30,t['end']-t['start'])} if t['end']-t['start']>=.2 else {}),
        'next':'疑似原音问题先narration_source_verify取证。仅字幕错字用captions_refine；仅字幕时间错位可captions_rebuild_take，显式提交覆盖全部words的半开索引分组及文字。不能以字幕重建代替剪掉原音重录。'}
