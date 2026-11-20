"""Surface possible whole-sentence omissions, including lines with no take ID.

All three text sources stay separate. A caption cannot prove a spoken sentence,
and original ASR alone cannot justify a recut (it can hallucinate a retake).
"""
import json
from functools import lru_cache
from . import narration_checks as checks,content_audit

SCOPE='逐句对照文稿、原音识别、实际剪后识别与显示字幕。高差异仅是可能漏句，不是确认；先提取原音复查。不会自动补句、改音或宣称文稿全部覆盖。'

def score(row):
    return 1. if row['matches'] else max((c['text_similarity'] for c in row['candidates']),default=0.)

@lru_cache(maxsize=4)
def analyze(serialized):
    data=json.loads(serialized);script=data['script']
    original=checks.coverage(script,data['source']);spoken=checks.coverage(script,data['recognized']);display=checks.coverage(script,data['captions'])
    takes=checks.selected_rows(data['mapping'],data['recognized']);aligned=content_audit.align(takes,content_audit.script_lines(script));rows=[]
    for source,actual,cap in zip(original,spoken,display):
        a,b,c=score(source),score(actual),score(cap)
        if len(checks.normalize(source['text']))<8 or a<.7 or b>=.6 or a-b<.25:continue
        line=source['line_number']
        prev=max((t for t in aligned if t['status']=='matched' and t['script_end']<line),key=lambda t:t['script_end'],default=None)
        nxt=min((t for t in aligned if t['status']=='matched' and t['script_start']>line),key=lambda t:t['script_start'],default=None)
        rows.append({'kind':'script_audio_gap_candidate','line_number':line,'script_text':source['text'],
            'source_text_similarity':a,'compiled_text_similarity':b,'display_text_similarity':c,
            'source_candidates':source['matches'] or source['candidates'],
            'compiled_candidates':actual['matches'] or actual['candidates'],
            'display_candidates':cap['matches'] or cap['candidates'],
            'suggested_after_take_id':prev['take_id'] if prev else '',
            'suggested_before_take_id':nxt['take_id'] if nxt else None,
            'caption_without_matching_audio_candidate':c>=.8,
            'next':'按source_candidates原音时间运行narration_source_verify（每次最多30秒），检查完整字音和重录；文稿邻居仅是插入位置线索。'})
    return rows

def candidates(p,report):
    data={'script':p.get('script',''),'source':p.get('source_transcript',{}).get('captions',[]),
          'recognized':report['transcript'],'captions':p['captions'],'mapping':p['voice_compilation']['mapping']}
    return analyze(json.dumps(data,ensure_ascii=False,sort_keys=True))

def read(p,report,args):
    from .agent_project_read import bounded_page
    return bounded_page(p,args,candidates(p,report))|{'available':True,'current':True,'scope':SCOPE}
