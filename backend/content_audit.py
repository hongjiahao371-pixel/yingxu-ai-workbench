"""Bounded, read-only editorial candidates from script and saved timeline text.

No model calls, inferred audio, automatic recuts or claims of visual identity.
The cache is keyed by the actual text/structure, never merely by revision.
"""
from collections import Counter,defaultdict
from copy import deepcopy
from difflib import SequenceMatcher
from functools import lru_cache
import hashlib,json,re
from .narration_checks import normalize,selected_rows

SCOPE='文稿、保留字幕与素材描述的文字对照；候选不是错误定论，不证明听过声音、看过画面或文稿全部覆盖。不自动改句序、字幕或素材。'
KINDS=('script_order_candidate','caption_term_candidate','shot_product_candidate','caption_text_candidate')

def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()[:24]

def script_lines(script):
    return [{'line_number':i+1,'text':line.strip(),'normalized':normalize(line)}
            for i,line in enumerate(re.split(r'[\r\n。！？!?；;]+',script or '')) if normalize(line)]

def grams(text):return {text[i:i+3] for i in range(max(0,len(text)-2))}

def align(rows,lines):
    """Retrieve local script windows, retaining ambiguity instead of guessing."""
    index=defaultdict(set)
    for i,line in enumerate(lines):
        for gram in grams(line['normalized']):index[gram].add(i)
    result=[]
    for row in rows:
        text=normalize(row['text']);hits=Counter()
        if len(text)>=8:
            for gram in grams(text):hits.update(index.get(gram,()))
        starts=set()
        for i,_ in hits.most_common(10):starts.update(range(max(0,i-3),i+1))
        candidates=[]
        for a in sorted(starts):
            value=''
            for b in range(a,min(len(lines),a+16)):
                value+=lines[b]['normalized']
                if len(value)>.5*len(text):
                    ratio=SequenceMatcher(None,text,value,autojunk=False).ratio()
                    if ratio>=.65:candidates.append((ratio,a,b,value))
                if len(value)>1.8*len(text):break
        candidates.sort(key=lambda x:(-x[0],x[1],x[2]))
        item={k:row.get(k) for k in ('take_id','start','end','text','source_start','source_end')}
        item['status']='unmatched'
        if candidates:
            score,a,b,value=candidates[0]
            # Neighboring windows describing the same passage aren't alternatives.
            other=next((v for v in candidates[1:] if v[2]<a or v[1]>b),None)
            margin=score-(other[0] if other else 0)
            item.update(status='matched' if score>=.72 and margin>=.07 else 'ambiguous',
                similarity=round(score,4),margin=round(margin,4),script_start=lines[a]['line_number'],
                script_end=lines[b]['line_number'],script_text=''.join(x['text'] for x in lines[a:b+1]),
                intentional_repeat=bool(row.get('intentional_repeat') and row.get('reason')))
            if other:item['alternative']={'script_start':lines[other[1]]['line_number'],'similarity':round(other[0],4)}
        result.append(item)
    return result

def order_candidates(aligned):
    rows=[r for r in aligned if r['status']=='matched' and r.get('take_id') and not r.get('intentional_repeat')]
    if len(rows)<3:return []
    # The longest nondecreasing script sequence explains the usual reading order.
    # A deliberate preview or recap can be outside it; report, never reorder.
    paths=[]
    for i,r in enumerate(rows):
        best=max((paths[j] for j in range(i) if rows[j]['script_start']<=r['script_start']),key=len,default=[])
        paths.append(best+[i])
    kept=set(max(paths,key=len));anchors=[rows[i] for i in sorted(kept)];result=[]
    for i,row in enumerate(rows):
        if i in kept:continue
        before=max((r for r in anchors if r['script_end']<row['script_start']),key=lambda x:x['script_end'],default=None)
        after=min((r for r in anchors if r['script_start']>row['script_end']),key=lambda x:x['script_start'],default=None)
        result.append({'kind':KINDS[0],**row,'suggested_after_take_id':before['take_id'] if before else '',
            'following_take_id':after['take_id'] if after else None,
            'note':'此选段偏离多数已匹配句子的文稿顺序；先确认是否有意前置/总结，再用 move_take 单独改序，不能凭编号或源录音时间排序。',
            'next_tool':'narration_read(section=take_context,take_id=...)'})
    return result

def latin_terms(text):
    # Preserve the spelling and offsets for a concrete caption repair suggestion.
    return [(m.group(),m.start(),m.end()) for m in re.finditer(r'(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9]*(?:\.\d+)*(?:[ \t-]+[A-Za-z][A-Za-z0-9]*(?:\.\d+)*)*',text)]

def caption_candidates(aligned,captions):
    result=[]
    for row in aligned:
        if row['status']!='matched':continue
        expected=[x[0] for x in latin_terms(row['script_text'])]
        for actual,_,_ in latin_terms(row['text']):
            if normalize(actual) in {normalize(x) for x in expected}:continue
            options=sorted(((SequenceMatcher(None,normalize(actual),normalize(v),autojunk=False).ratio(),v) for v in expected),reverse=True)
            if not options or options[0][0]<.5:continue
            score,canonical=options[0]
            if len(options)>1 and score-options[1][0]<.12:continue
            # Similar but distinct model numbers (MR4/MR4BT etc.) aren't typos.
            if re.findall(r'\d+',actual)!=re.findall(r'\d+',canonical):continue
            if any(normalize(actual)==normalize(x) for x in row.get('all_script_terms',[])):continue
            spans=[{'index':i,**c} for i,c in enumerate(captions) if c['start']<row['end'] and c['end']>row['start']
                   and any(normalize(term)==normalize(actual) for term,_,_ in latin_terms(c['text']))]
            location={'take_start':row['start'],'take_end':row['end'],'caption_indices':[c['index'] for c in spans],
                'caption_rows':[{k:c[k] for k in ('index','start','end','text')} for c in spans]}
            if spans:location.update(start=max(row['start'],min(c['start'] for c in spans)),end=min(row['end'],max(c['end'] for c in spans)))
            result.append({'kind':KINDS[1],**{k:row[k] for k in ('take_id','start','end','text','script_start','script_end','script_text')},**location,
                'actual_term':actual,'script_term':canonical,'similarity':round(score,3),
                'note':'已匹配文稿段内的英文型号/术语拼写不同；先核对文稿与真实原音。caption_rows 是各条当前显示字幕，text 是合并语句；captions_refine 的 expected_text 必须用对应 caption_rows.text，不能用整句。改字不能补回声音。',
                'next_tool':'narration_read(section=take_context,take_id=...)' if row.get('take_id') else 'project_read(section=captions)'})
    return result

def caption_text_candidates(aligned,captions):
    """Local Chinese substitutions in confidently aligned passages, not ASR truth.

    Keep additions/omissions and numerical claims out of spelling suggestions.
    Context and the original caption indices make each candidate reviewable;
    the caller still distinguishes a homophone from a legitimate spoken rewrite.
    """
    result=[]
    for row in aligned:
        if row['status']!='matched' or row['similarity']<.75:continue
        actual,expected=normalize(row['text']),normalize(row['script_text'])
        matcher=SequenceMatcher(None,actual,expected,autojunk=False)
        ops=matcher.get_opcodes();spans=[];offset=0;changes=[]
        for index,cap in enumerate(captions):
            if cap['start']>=row['end']-.0001 or cap['end']<=row['start']+.0001:continue
            end=offset+len(normalize(cap['text']));spans.append((offset,end,index,cap));offset=end
        if offset!=len(actual):continue
        for n,(tag,a,b,c,d) in enumerate(ops):
            if tag!='replace':continue
            left,right=actual[a:b],expected[c:d]
            if not (1<=len(left)<=8 and 1<=len(right)<=8):continue
            if not re.fullmatch(r'[\u3400-\u9fff]+',left+right):continue
            neighbors=[ops[i] for i in (n-1,n+1) if 0<=i<len(ops)]
            if not any(op[0]=='equal' and op[2]-op[1]>=3 for op in neighbors):continue
            indices=[i for lo,hi,i,_ in spans if lo<b and hi>a]
            changes.append({'actual_fragment':left,'script_fragment':right,'caption_indices':indices,
                'actual_context':actual[max(0,a-10):min(len(actual),b+10)],
                'script_context':expected[max(0,c-10):min(len(expected),d+10)]})
        if not changes:continue
        indices=sorted({i for change in changes for i in change['caption_indices']})
        result.append({'kind':KINDS[3],**{k:row[k] for k in ('take_id','text','script_start','script_end','script_text')},
            'start':min(captions[i]['start'] for i in indices),'end':max(captions[i]['end'] for i in indices),
            'caption_indices':indices,'caption_rows':[{'index':i,**{k:captions[i][k] for k in ('start','end','text')}} for i in indices],
            'differences':changes,'similarity':row['similarity'],
            'note':'已匹配段落的中文短语与文稿不同，可能是同音识别错误，也可能是合理口语改写。仅列文字证据，不声称音频读错或自动替换；核对原音，不能把字幕改对当作去重/补字完成。',
            'next_tool':'project_read(section=captions,offset=caption_indices中的索引)，结合 narration_read(section=take_context,take_id=...)'} )
    return result

def product_names(script):
    counts=Counter(x[0].strip() for x in latin_terms(script))
    names=[x for x,n in counts.items() if n>=2 and len(x)<=50 and '.' not in x and (' ' in x or re.search(r'[A-Za-z]\d',x))]
    # A shorter suffix such as Clip Q2 is an alias, not another product.
    return sorted((x for x in names if not any(normalize(y).endswith(normalize(x)) and normalize(x)!=normalize(y) for y in names)),key=lambda x:(-len(x),x))

def mentions(text,names):
    result=set();occupied=[]
    aliases=[]
    for name in names:
        aliases.append((name,name))
        suffix=name.split()[-1]
        if len(suffix)>=2 and suffix.casefold() not in ('clip','pro','max') and sum(n.split()[-1].casefold()==suffix.casefold() for n in names)==1:
            aliases.append((suffix,name))
    for term,name in sorted(aliases,key=lambda x:-len(x[0])):
        pattern=r'(?<![A-Za-z0-9])'+r'[\s-]*'.join(map(re.escape,re.split(r'[\s-]+',term)))+r'(?![A-Za-z0-9])'
        for m in re.finditer(pattern,text,re.I):
            if any(a<=m.start()<b for a,b in occupied):continue
            occupied.append((m.start(),m.end()))
            if re.search(r'(?:不是|并非|非|不含|不包含|not)\s*$',text[max(0,m.start()-8):m.start()],re.I):continue
            result.add(name)
    return result

def shot_candidates(payload,rows,names):
    if not names:return []
    assets={a['id']:a for a in payload['assets']};result=[];cursor=0;fps=payload['fps']
    for scene in payload['scenes']:
        start=cursor/fps;cursor+=scene['frames'];end=cursor/fps
        asset=assets.get(scene.get('asset_id'),{})
        description=asset.get('description','')+' '+' '.join(asset.get('tags',[]))
        shown=mentions(description,names)
        if not shown:continue
        for cap in payload['captions']:
            a,b=max(start,cap['start']),min(end,cap['end'])
            if b-a<.35:continue
            spoken=mentions(cap['text'],names)
            if not spoken or spoken & shown:continue
            takes=[r['take_id'] for r in rows if r['start']<b and r['end']>a]
            result.append({'kind':KINDS[2],'start':round(a,4),'end':round(b,4),'scene_id':scene['id'],
                'take_ids':takes,'asset_id':asset['id'],'asset_name':asset.get('name',''),
                'text':cap['text'],'caption_products':sorted(spoken),'description_products':sorted(shown),
                'description':description[:1000],'source_seconds':0 if asset.get('kind')=='image' else
                    round(scene.get('source_in',0)+((a+b)/2-start)*scene.get('speed',1),4),
                'evidence_kind':'saved_asset_description_only','media_verified':False,
                'note':'口播字幕提及的型号与素材描述提及的型号不相交。描述可能旧、错误或画面有意对比；先检查实际选段画面，不能据此自动换镜头。',
                'next_tool':'inspect_frame(project_id,asset_id,seconds=source_seconds)，再读取对应 storyboard/review_context'})
    return result

def payload_for(p,basis):
    draft=p.get('narration_draft') or {}
    caps=draft.get('captions',[]) if basis=='draft' else p.get('captions',[])
    mapping=draft.get('mapping',[]) if basis=='draft' else (p.get('voice_compilation') or {}).get('mapping',[])
    rows=selected_rows(mapping,caps) if mapping else [{'take_id':None,**c} for c in caps]
    return {'basis':basis,'script':p.get('script',''),'captions':caps,'rows':rows,'fps':p.get('fps',30),
        'scenes':[] if basis=='draft' else [dict(id=s['id'],asset_id=s['asset_id'],frames=s['frames'],
            source_in=s.get('source_in',0),speed=s.get('speed',1)) for s in p.get('scenes',[])],
        'assets':[{k:a.get(k,[] if k=='tags' else '') for k in ('id','name','kind','description','tags')} for a in p.get('assets',[])]}

@lru_cache(maxsize=8)
def _analyze(serialized):
    payload=json.loads(serialized);lines=script_lines(payload['script']);rows=payload['rows'];names=product_names(payload['script'])
    alignment=align(rows,lines);terms=[t[0] for t in latin_terms(payload['script'])]
    for row in alignment:row['all_script_terms']=terms
    issues=order_candidates(alignment)+caption_candidates(alignment,payload['captions'])+shot_candidates(payload,rows,names)+caption_text_candidates(alignment,payload['captions'])
    for row in alignment:row.pop('all_script_terms',None)
    for issue in issues:
        issue.pop('all_script_terms',None);issue['candidate_id']=digest(issue);issue['status']='needs_review'
    return {'available':bool(lines and rows),'basis':payload['basis'],'signature':digest(payload),'alignment':alignment,
        'issues':issues,'counts':dict(Counter(x['kind'] for x in issues)),
        'matched_takes':sum(x['status']=='matched' for x in alignment),'ambiguous_takes':sum(x['status']=='ambiguous' for x in alignment),
        'unmatched_takes':sum(x['status']=='unmatched' for x in alignment),'inferred_product_names':names,
        'scope':SCOPE,'script_coordinate':'script_start/end 是文稿按换行与句末标点拆分后的 1 基段号，不是 DOCX 页码或原始物理行号。',
        'media_verified':False,'audio_verified':False}

def analyze(p,basis='timeline'):
    return deepcopy(_analyze(json.dumps(payload_for(p,basis),ensure_ascii=False,sort_keys=True)))

def summary(p):
    try:result=analyze(p)
    except (ValueError,TypeError,KeyError,ZeroDivisionError) as exc:
        return {'available':False,'counts':{},'reason':'工程结构不完整，内容核对未完成：'+str(exc),'scope':SCOPE,'media_verified':False,'audio_verified':False}
    return {k:v for k,v in result.items() if k not in ('issues','alignment')}

def read(args):
    from . import core
    p=core.get_project(args['project_id']);result=analyze(p,args.get('basis','timeline'))
    section=args.get('section','issues');rows=result.pop('alignment' if section=='alignment' else 'issues')
    result.pop('alignment',None);result.pop('issues',None)
    if args.get('kind'):rows=[x for x in rows if x.get('kind')==args['kind']]
    if args.get('take_id'):rows=[x for x in rows if x.get('take_id')==args['take_id'] or args['take_id'] in x.get('take_ids',[])]
    base={'project_id':p['id'],'revision':p['revision'],**result,'total':len(rows),'items':[],'next_offset':None}
    if section=='summary':return base
    offset=args.get('offset',0);limit=args.get('limit',20)
    for row in rows[offset:offset+limit]:
        if base['items'] and len(core.dump(base|{'items':base['items']+[row]}))>14000:break
        base['items'].append(row)
    end=offset+len(base['items']);base['next_offset']=end if end<len(rows) else None
    return base
