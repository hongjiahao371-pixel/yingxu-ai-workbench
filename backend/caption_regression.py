"""Conservative protection against rewriting locally ASR-supported speech.

ASR is not hearing evidence. This guard catches a narrow, reproducible regression:
an exact, anchored spoken token is replaced by a different non-homophone or number.
It does not force captions to match a script or certify unflagged edits.
"""
import json,re
from difflib import SequenceMatcher
from . import narration_verification as verify


def normalized(text):return ''.join(c.casefold() for c in text if c.isalnum())


def same_sound(a,b):
    if not (1<=len(a)==len(b)<=6 and re.fullmatch(r'[\u3400-\u9fff]+',a+b)):return False
    from pypinyin import pinyin,Style
    aa=pinyin(a,style=Style.NORMAL,heteronym=True);bb=pinyin(b,style=Style.NORMAL,heteronym=True)
    return all(set(x)&set(y) for x,y in zip(aa,bb))


def words(p):
    if not p.get('voice_compilation'):return [],'没有实际剪后字音，未检查口语替换'
    try:
        report=json.loads(verify.destination(p).read_text('utf8'));current=verify.binding(p)
        # Display/script edits can reuse the same audio's recognized words. A
        # recompile, changed file, mapping, model or engine cannot reuse them.
        keys=('version','model','compiled_id','audio_fingerprint','mapping_signature')
        if any(report.get('binding',{}).get(k)!=current[k] for k in keys):
            return [],'实际音轨或字音来源已变化，未使用旧识别'
        rows=[w for c in report['transcript'] for w in c.get('words',[])]
        return rows,'当前音轨的剪后ASR字音；不是听审'
    except (ValueError,OSError,KeyError,TypeError):return [],'没有可用剪后识别，未检查口语替换'


def check(before,after,source_words):
    old=normalized(before['text']);new=normalized(after)
    if old==new:return []
    selected=[w for w in source_words if before['start'] <= (w['start']+w['end'])/2 < before['end']]
    source=''.join(normalized(w['text']) for w in selected)
    alignment=SequenceMatcher(None,old,source,autojunk=False)
    blocks=alignment.get_matching_blocks();issues=[]
    for tag,a,b,c,d in SequenceMatcher(None,old,new,autojunk=False).get_opcodes():
        if tag!='replace':continue
        original,replacement=old[a:b],new[c:d]
        if not original or not replacement or same_sound(original,replacement):continue
        # Limited to Han or numeric replacements; model spelling, Latin ASR,
        # punctuation, insertions and deletions need separate editorial review.
        if not (re.fullmatch(r'[\u3400-\u9fff]+',original+replacement) or (original.isdigit() and replacement.isdigit())):continue
        block=next((x for x in blocks if x.a<=a and x.a+x.size>=b),None)
        if not block:continue
        left=a-block.a;right=block.a+block.size-b
        anchored=(a==0 and right>=3) or (b==len(old) and left>=3) or (left>=2 and right>=2) or (block.a==0 and block.size==len(old) and left+right>=4)
        if not anchored:continue
        issues.append({'code':'caption_spoken_token_conflict','start':before['start'],'end':before['end'],
            'before':original,'after':replacement,'recognized_context':source[:200],
            'explanation':'当前字幕与该时段实际ASR的局部字词一致，拟改文字并非同音修正。保留原字幕，核对对应字音或重新局部识别；不能仅为贴合文稿改写实际口语。ASR仍可能出错，此项不是听审定论。'})
    return issues


def project_conflicts(p,q):
    if p.get('captions')==q.get('captions') or p.get('voice_compilation')!=q.get('voice_compilation'):return []
    evidence,_=words(p)
    if not evidence:return []
    result=[]
    for t in (p.get('voice_compilation') or {}).get('mapping',[]):
        joined=lambda captions:''.join(c['text'] for c in captions if c['start']<t['end'] and c['end']>t['start'])
        before={'start':t['start'],'end':t['end'],'text':joined(p['captions'])}
        result.extend(check(before,joined(q['captions']),evidence))
    return result
