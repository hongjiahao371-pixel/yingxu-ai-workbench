"""Find script-supported breaks among actual speech boundaries, without rewriting words."""
from bisect import bisect_left
import re
from difflib import SequenceMatcher
from functools import lru_cache

from . import caption_refine as refine

PAUSE = re.compile(r'[，。！？；：,!?;:\n\r]')
HAN_SPACE = re.compile(r'[\u3400-\u9fff][ \t]+[\u3400-\u9fff]')


@lru_cache(48)
def semantic_offsets(display, script):
    normalized, positions = refine.indexed(script)
    marked = {bisect_left(positions,m.end()) for m in PAUSE.finditer(script)}
    marked.update(bisect_left(positions,m.end()-1) for m in HAN_SPACE.finditer(script))
    text, offsets = refine.indexed(display)
    found = {}
    for i in range(1,len(text)):
        if PAUSE.search(display[offsets[i-1]+1:offsets[i]]):
            found[offsets[i]] = '显示字幕标点'
            continue
        if i<3 or i+3>len(text):
            continue
        for nleft,nright in ((3,3),(6,2),(2,6)):
            if i<nleft or i+nright>len(text):
                continue
            token = text[i-nleft:i+nright]
            k = normalized.find(token)
            if k >= 0 and normalized.find(token,k+1)==-1 and k+nleft in marked:
                found[offsets[i]] = '文稿唯一匹配的分句'
                break
    # Line starts that survived a spoken paraphrase still provide editorial
    # evidence. Require a unique five-character side and a nearby matching
    # opposite side. This changes candidate *text* positions only.
    for j in marked:
        for i in range(3,max(3,len(text)-2)):
            pos=offsets[i]
            if pos in found:
                continue
            left=text[max(0,i-8):i]
            right=text[i:i+8]
            a=normalized[max(0,j-8):j]
            b=normalized[j:j+8]
            exact_right=len(right)>=5 and right[:5]==b[:5] and normalized.count(right[:5])==1
            exact_left=len(left)>=5 and left[-5:]==a[-5:] and normalized.count(left[-5:])==1
            if ((exact_right and SequenceMatcher(None,left,a,autojunk=False).ratio()>=.64)
                    or (exact_left and SequenceMatcher(None,right,b,autojunk=False).ratio()>=.64)):
                found[pos]='文稿分句附近的唯一原文匹配'
    for m in re.finditer(r'然后|而且|不过|此外|因此|与此同时|毕竟',display):
        if m.start()>0:
            found.setdefault(m.start(),'口播承接词')
    return found


@lru_cache(4096)
def phonetic(char):
    if not ('\u3400' <= char <= '\u9fff'):
        return char
    from pypinyin import lazy_pinyin
    return lazy_pinyin(char)[0]


def stable_alignment(source,target):
    # For every text boundary enumerate audio positions on ALL minimum-cost
    # edit paths. Ties are deliberately left undecided. No ratio-derived times.
    import numpy as np
    if not source or not target or len(source)*len(target)>250000:
        return {}
    def distances(x,y):
        rows=[list(range(len(y)+1))]
        for i,a in enumerate(x,1):
            prev=rows[-1]
            row=[i]
            for j,b in enumerate(y,1):
                row.append(min(row[-1]+1,prev[j]+1,prev[j-1]+int(a!=b)))
            rows.append(row)
        return np.asarray(rows,dtype='int32')
    left=distances(target,source)
    right=distances(target[::-1],source[::-1])[::-1,::-1]
    total=int(left[-1,-1])
    if total>max(len(target),len(source))*.26:
        return {}
    positions={}
    for i,row in enumerate(left+right==total):
        choices=row.nonzero()[0]
        if len(choices)==1:
            positions[i]=(int(choices[0]),int(choices[0]))
        elif len(choices)==2 and choices[1]==choices[0]+1:
            positions[i]=(int(choices[0]),int(choices[1]))
    return positions


def spoken_edges(display, words, script, preserved):
    """Allow homophones at a uniquely anchored script break, never infer its time."""
    from . import caption_segments as segments, production
    points = semantic_offsets(display,script)
    target, offsets = refine.indexed(display)
    to_sound = lambda text: tuple(phonetic(c) for c in text)
    target = to_sound(target)
    source = []
    edges = {}
    for index,word in enumerate(words):
        token,_ = refine.indexed(word['text'])
        source.extend(to_sound(token))
        if token and index+1 < len(words):
            edges[len(source)] = index
    aligned=stable_alignment(source,target)
    spans=segments.spans_between(display,preserved)
    result=[]
    for pos,basis in points.items():
        if any(a<pos<b for a,b in spans) or any(e['offset']==pos for e in preserved):
            continue
        i=bisect_left(offsets,pos)
        if i<3 or len(target)-i<3:
            continue
        hits=set()
        for nleft,nright in ((3,3),(6,2),(2,6)):
            if i<nleft or i+nright>len(target):
                continue
            left,right=target[i-nleft:i],target[i:i+nright]
            needle=left+right
            if sum(target[j:j+len(needle)]==needle for j in range(len(target)-len(needle)+1))!=1:
                continue
            for k,li in edges.items():
                if tuple(source[max(0,k-nleft):k])!=left:
                    continue
                for gap in (0,1):
                    ri=edges.get(k+gap)
                    if ri is None or tuple(source[k+gap:k+gap+nright])!=right:
                        continue
                    if gap and words[li+1]['text'].strip() not in ('那','啊','嗯','呃','呢'):
                        continue
                    hits.add((li,ri+1))
        pair=aligned.get(i)
        if not hits and pair and pair[0] in edges and pair[1] in edges:
            a,b=pair
            if not (0<a<=b<len(source)):
                continue
            if a!=b and words[edges[a]+1]['text'].strip() not in ('那','啊','嗯','呃','呢','的'):
                continue
            width=7
            l=SequenceMatcher(None,target[max(0,i-width):i],source[max(0,a-width):a],autojunk=False).ratio()
            r=SequenceMatcher(None,target[i:i+width],source[b:b+width],autojunk=False).ratio()
            same_left=target[i-1]==source[a-1]
            same_right=target[i]==source[b]
            if ((same_left or same_right) and min(l,r)>=.57 and max(l,r)>=.85
                    or same_left and same_right and min(l,r)>=.4 and max(l,r)>=.7
                    or (same_left or same_right) and min(l,r)>=.25 and max(l,r)==1):
                hits.add((edges[a],edges[b]+1))
        if len(hits)!=1:
            continue
        li,ri=next(iter(hits));end,start=words[li]['end'],words[ri]['start']
        if not 0 <= start-end <= 1.2:
            continue
        result.append({'id':production.digest(['script_speech',pos,end,start])[:12],
                       'offset':pos,'left_end':end,'right_start':start,'pause':round(start-end,3),
                       'left_context':display[max(0,pos-12):pos],'right_context':display[pos:pos+12],
                       'semantic_basis':basis+'与唯一对应的剪后字音边界'})
    return result


def anchors(packet, script):
    points=semantic_offsets(packet['text'],script)
    from . import caption_segments as segments
    text=packet['text']
    endings={b for a,b in segments.protected(text) if b-a>=2}
    result=[]
    for c in packet['boundaries']:
        k=c['offset']
        dangling=text[:k].rstrip()[-1:] in ('的','把','被','让','将','与','和') and k not in endings
        if c.get('fixed') or (k in points and not dangling):
            result.append(dict(c,semantic_basis=points.get(k,'原字幕固定边界')))
    return result


def proposal(packet, script):
    from . import caption_segments as segments
    reliable = anchors(packet,script)
    if not reliable:
        return {'available':False,'reason':'缺少文稿或显示标点支持的可靠字音边界'}
    # Do not bridge an available sentence ending to optimize line length.
    choices=[]
    for c in reliable:
        sentence_end=re.search(r'[。！？!?]\s*$',c['left_context'])
        new_clause=re.match(r'毕竟|不过|因此|此外|同时',c['right_context'])
        choices.append(dict(c,fixed=True) if sentence_end or new_clause else c)
    result = segments.suggestion(dict(packet,boundaries=choices))
    if not result.get('available') or not result.get('cut_ids'):
        return {'available':False,'reason':'有依据的语义边界不足以覆盖全部字幕'}
    chosen = set(result['cut_ids'])
    result['evidence'] = [{'id':c['id'],'basis':c.get('semantic_basis',c.get('basis','原字幕固定边界'))}
                          for c in reliable if c['id'] in chosen]
    result['note'] = '新增切点结合剪后字音与文稿分句、显示标点或口播承接词。保留原显示文字。'
    return result
