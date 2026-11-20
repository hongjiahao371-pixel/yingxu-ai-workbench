"""Read-only retake clues from retained original ASR, never caption overrides.

Candidates are evidence for review, not automatic deletions or hearing claims.
"""
from __future__ import annotations
import re
from difflib import SequenceMatcher
from .narration_checks import normalize

SCOPE='按保留剪点检查原始识别字音；字幕覆盖不参与。候选可能是识别错误或有意表达，须核对原音，不自动删改。'


def retained(mapping,caps,resolve_caps=None):
    rows=[]
    for take in mapping:
        a,b=take['source_start'],take['source_end'];tokens=[]
        for cap in (resolve_caps(take,caps) if resolve_caps else caps):
            if cap['end']<=a or cap['start']>=b:continue
            if cap.get('words'):
                tokens.extend(dict(w,precision='word') for w in cap['words']
                    if w['start']>=a-.002 and w['end']<=b+.002 and normalize(w.get('text','')))
            elif cap['start']>=a-.002 and cap['end']<=b+.002:
                tokens.append({k:cap[k] for k in ('start','end','text')}|{'precision':'cue'})
        tokens.sort(key=lambda w:(w['start'],w['end']))
        value=[];spans=[]
        for token in tokens:
            text=normalize(token['text']);value.append(text);spans.extend([token]*len(text))
        rows.append({'take':take,'text':''.join(value),'raw_text':''.join(t['text'] for t in tokens),
                     'tokens':tokens,'spans':spans})
    return rows


def span(row,a,b):
    tokens=row['spans'][a:b]
    return {'take_id':row['take']['take_id'],'start':min(t['start'] for t in tokens),
            'end':max(t['end'] for t in tokens),
            'precision':'word' if all(t['precision']=='word' for t in tokens) else 'cue'}


def findings(mapping,caps,resolve_caps=None):
    rows=retained(mapping,caps,resolve_caps);result=[]
    def add(kind,row,**extra):
        result.append({'kind':kind,'take_id':row['take']['take_id'],'raw_text':row['raw_text'],
                       'intentional':row['take'].get('intentional_repeat') is True,
                       'explanation':SCOPE,**extra})
    for i,row in enumerate(rows):
        from .narration_local_review import timing_candidates
        for anomaly in timing_candidates([{'words':row['tokens']}]):
            if anomaly['kind']=='collapsed_word_timing_candidate':
                add('source_collapsed_word_timing_candidate',row,word=anomaly['text'],seconds=anomaly['duration'],source_segments=[{'take_id':row['take']['take_id'],'start':anomaly['start'],'end':anomaly['end']}])
        # Adjacent repeated fragments can be hidden inside a single selected take.
        for match in re.finditer(r'(.{2,40}?)\1',row['text']):
            phrase=match.group(1)
            if not re.search(r'[\u4e00-\u9fff]',phrase) and len(phrase)<4:continue
            mid=match.start()+len(phrase)
            add('source_repeat_candidate',row,phrase=phrase,
                source_segments=[span(row,match.start(),mid),span(row,mid,match.end())])
        tokens=row['tokens']
        for before,after in zip(tokens,tokens[1:]):
            gap=after['start']-before['end']
            if gap>=1:
                add('source_pause_candidate',row,seconds=round(gap,3),
                    source_segments=[{'take_id':row['take']['take_id'],'start':before['end'],'end':after['start']}],
                    preceding_text=before['text'],following_text=after['text'])
        for token in tokens:
            duration=token['end']-token['start'];length=len(normalize(token['text']))
            if token['precision']=='word' and duration>max(1.2,length*.6):
                add('source_word_timing_candidate',row,word=token['text'],seconds=round(duration,3),
                    source_segments=[{'take_id':row['take']['take_id'],'start':token['start'],'end':token['end']}])
        for earlier in rows[max(0,i-2):i]:
            a,b=earlier['text'],row['text']
            if not a or not b:continue
            # Distant chapter summaries can legitimately repeat earlier wording.
            if row['take']['start']-earlier['take']['end']>15:continue
            match=SequenceMatcher(None,a,b,autojunk=False).find_longest_match()
            phrase=a[match.a:match.a+match.size]
            han=len(re.findall(r'[\u4e00-\u9fff]',phrase))
            if match.size<8 or match.size/min(len(a),len(b))<.55:continue
            # Common Latin product names alone are not a restarted sentence.
            if han<6 and match.size<16:continue
            add('source_restart_candidate',row,first_take_id=earlier['take']['take_id'],phrase=phrase,
                first_raw_text=earlier['raw_text'],
                source_segments=[span(earlier,match.a,match.a+match.size),span(row,match.b,match.b+match.size)])
    return result
