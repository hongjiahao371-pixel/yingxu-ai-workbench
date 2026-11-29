"""Text evidence for narration QA. No claim of hearing or semantic equivalence."""
from __future__ import annotations
import re,unicodedata
from collections import Counter,defaultdict
from difflib import SequenceMatcher


def normalize(text):
    return ''.join(c for c in unicodedata.normalize('NFKC',str(text)).casefold() if c.isalnum())

def boundary_evidence(take,caps):
    """Keep original timed words visible even when a caption override is supplied."""
    words=sorted((dict(w) for c in caps for w in c.get('words',[]) if normalize(w.get('text',''))),key=lambda w:w['start'])
    a,b=take['source_start'],take['source_end']
    retained=[w for w in words if w['start']>=a-.002 and w['end']<=b+.002]
    if not retained:return []
    text=normalize(take.get('text',''));raw=normalize(''.join(w['text'] for w in retained))
    before=[w for w in words if w['end']<=a+.002 and a-w['end']<.15]
    after=[w for w in words if w['start']>=b-.002 and w['start']-b<.15]
    evidence={'code':'source_word_edges','take_id':take['take_id'],'first_words':retained[:6],
        'last_words':retained[-6:],'preceding_word':before[-1] if before else None,'following_word':after[0] if after else None,
        'text':'原始逐字首尾；字幕校正不会补回被排除的声音，识别时间也需回听核对。'}
    results=[evidence]
    if len(raw)>=4 and text:
        if before and text.startswith(normalize(before[-1]['text'])+raw[:4]) and not text.startswith(raw[:4]):
            results.append({'code':'possible_missing_start_word','take_id':take['take_id'],'excluded_word':before[-1],
                'text':'校正字幕以剪点前被排除的字开头，保留音频可能缺首字。核对原音，不要只改字幕。'})
        if after and text.endswith(raw[-4:]+normalize(after[0]['text'])) and not text.endswith(raw[-4:]):
            results.append({'code':'possible_missing_end_word','take_id':take['take_id'],'excluded_word':after[0],
                'text':'校正字幕以剪点后被排除的字结尾，保留音频可能缺尾字。核对原音，不要只改字幕。'})
    return results


def repeated_selections(rows):
    seen={};issues=[]
    for row in rows:
        text=normalize(row.get('text',''))
        if len(text)<8:continue
        if text in seen:
            reason=row.get('reason')
            allowed=row.get('intentional_repeat') is True and isinstance(reason,str) and bool(reason.strip())
            issues.append({'kind':'repeat','first_take_id':seen[text]['take_id'],'take_id':row['take_id'],
                'text':row['text'],'intentional':allowed,'reason':row.get('reason',''),
                'first_start':seen[text].get('start'),'start':row.get('start'),
                'status':'intentional_repeat' if allowed else 'duplicate_selected_text',
                'explanation':'两段保留字幕归一化后相同；未以耳听确认实际发音。'})
        else:seen[text]=row
    return issues


def selected_rows(mapping,captions):
    result=[]
    for item in mapping:
        text=''.join(c.get('text','') for c in captions if c['start']<item['end']-.0001 and c['end']>item['start']+.0001)
        result.append({k:item.get(k) for k in ('take_id','sentence_id','start','end','source_start','source_end','intentional_repeat','reason')}|{'text':text})
    return result


def source_segments(mapping,start,end):
    """Map an output-text span to retained source pieces, never across retakes."""
    return [{'take_id':t['take_id'],'start':round(t['source_start']+max(start,t['start'])-t['start'],6),
             'end':round(t['source_start']+min(end,t['end'])-t['start'],6)}
            for t in mapping if t['start']<end and t['end']>start]


def coverage(script,captions):
    """Exact normalized matches plus bounded local similarity candidates.

    Unmatched is NOT proof of an omitted spoken sentence: scripts and ASR differ.
    Full-text matching handles a sentence spread over several subtitle cues.
    Candidate retrieval uses a trigram index, not an all-pairs fuzzy comparison.
    """
    spans=[];parts=[];cursor=0
    for cap in captions:
        text=normalize(cap.get('text',''))
        if not text:continue
        spans.append({'lo':cursor,'hi':cursor+len(text),'start':cap['start'],'end':cap['end'],'text':cap['text']})
        parts.append(text);cursor+=len(text)
    full=''.join(parts)
    chunks=[];index=defaultdict(set)
    for i,s in enumerate(spans):
        for length in (1,2):
            selected=spans[i:i+length]
            if len(selected)!=length:continue
            value=full[selected[0]['lo']:selected[-1]['hi']]
            entry={'text':''.join(c['text'] for c in selected),'start':selected[0]['start'],'end':selected[-1]['end'],'normalized':value}
            n=len(chunks);chunks.append(entry)
            for g in {value[j:j+3] for j in range(max(0,len(value)-2))}:index[g].add(n)
    rows=[]
    for ordinal,line in enumerate(re.split(r'[\r\n。！？!?；;]+',script or '')):
        line=line.strip();needle=normalize(line)
        if not needle:continue
        found=full.find(needle);matches=[]
        while found>=0 and len(matches)<5:
            covered=[s for s in spans if s['lo']<found+len(needle) and s['hi']>found]
            matches.append({'start':covered[0]['start'],'end':covered[-1]['end']})
            found=full.find(needle,found+len(needle))
        suggestions=[]
        if not matches and len(needle)>=3:
            scores=Counter()
            for gram in {needle[j:j+3] for j in range(len(needle)-2)}:scores.update(index.get(gram,()))
            for n,_ in scores.most_common(24):
                c=chunks[n];ratio=SequenceMatcher(None,needle,c['normalized'],autojunk=False).ratio()
                fragment=None;haystack=c['normalized']
                # ASR cues often include the preceding/following sentence. Score
                # a bounded contiguous fragment, never remove internal words or
                # promote fuzzy matches to exact/verified speech.
                if len(needle)>=8 and len(haystack)>len(needle)*1.2:
                    matcher=SequenceMatcher(None,needle,haystack,autojunk=False)
                    starts={max(0,b.b-b.a+d) for b in matcher.get_matching_blocks() if b.size>=3 for d in (-1,0,1)}
                    spread=max(1,min(4,len(needle)//5))
                    for start in sorted(starts):
                        for length in range(len(needle)-spread,len(needle)+spread+1):
                            value=haystack[start:start+length]
                            if len(value)<len(needle)*.8:continue
                            local=SequenceMatcher(None,needle,value,autojunk=False).ratio()
                            if local>=.75 and local>ratio:ratio,fragment=local,value
                if ratio>=.35:suggestions.append({k:c[k] for k in ('text','start','end')}|{'text_similarity':round(ratio,3),
                    **({'matched_fragment':fragment,'timing_scope':'包含匹配文字的完整识别段；不是精确字音剪点'} if fragment else {})})
            suggestions=sorted(suggestions,key=lambda c:c['text_similarity'],reverse=True)[:3]
        rows.append({'kind':'script_line','line_number':ordinal+1,'text':line,
            'status':'exact_text_match' if matches else 'text_not_matched','matches':matches,'more_matches':found>=0,
            'candidates':suggestions,'explanation':'在保留字幕中找到归一化文字匹配；仍须核对实录。' if matches else '保留字幕未找到完整逐字匹配，可能是漏句、改写或识别差异；不能直接判定口播遗漏。'})
    return rows


def audit(p,args):
    from . import narration
    mode=None;selected=[];captions=[];reason='尚未保存有效的口播选段，无法核对保留内容'
    draft=p.get('narration_draft');compiled=p.get('voice_compilation')
    requested=args.get('basis') or ('draft' if draft and (not compiled or draft['id']!=compiled['plan_id']) else 'compiled')
    if requested=='compiled' and compiled:
        if not narration.compilation_issues(p):
            mode='compiled';selected=compiled['mapping'];captions=p['captions']
        else:reason='精剪口播或其来源已变化，请重新生成；旧结果不能当作当前依据'
    elif requested=='draft' and draft:
        try:
            _,fp,caps=narration.source_state(p)
            if fp==draft['source_fingerprint'] and narration.digest(caps)==draft['transcript_signature']:
                mode='draft';selected=draft['mapping'];captions=draft['captions']
            else:reason='口播来源或识别字幕已变化，旧选段草案不能当作当前依据'
        except (ValueError,OSError,KeyError):reason='无法核对当前口播来源，旧草案未用于覆盖检查'
    base={'project_id':p['id'],'revision':p['revision'],'basis':requested,'available':bool(mode),
        'scope':'仅对文稿、保留字幕和选段做文字与时间对照，不能替代耳听，也不会自动补句或删除重录。'}
    if not mode:return {**base,'reason':reason,'total':0,'items':[],'next_offset':None}
    from . import narration_source_checks
    repeats=repeated_selections(selected_rows(selected,captions));lines=coverage(p.get('script',''),captions)
    # Fetch source state even for compiled mode: captions can contain corrected
    # text while the retained waveform still includes a false start or retake.
    _,_,source_caps=narration.source_state(p)
    from . import narration_local_review
    source_findings=narration_source_checks.findings(selected,source_caps,
        resolve_caps=lambda take,caps:narration_local_review.for_take(p,take,caps)[0])
    rows=repeats+source_findings+lines
    by_id={t['take_id']:t for t in selected}
    for row in repeats:
        row['source_segments']=[{'take_id':tid,'start':by_id[tid]['source_start'],'end':by_id[tid]['source_end']} for tid in (row['first_take_id'],row['take_id'])]
    for row in lines:
        for item in row['matches']+row['candidates']:
            item['source_segments']=source_segments(selected,item['start'],item['end'])
    offset=args.get('offset',0);end=offset+args.get('limit',30)
    return {**base,'total':len(rows),'items':rows[offset:end],'next_offset':end if end<len(rows) else None,
        'counts':{'script_lines':len(lines),'text_matched':sum(r['status']=='exact_text_match' for r in lines),
            'text_to_check':sum(r['status']=='text_not_matched' for r in lines),'duplicate_selections':sum(not r['intentional'] for r in repeats),'intentional_repeats':sum(r['intentional'] for r in repeats),
            'source_candidates':len(source_findings)}}
