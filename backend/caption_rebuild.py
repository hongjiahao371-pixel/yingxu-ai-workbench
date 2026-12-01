"""Explicit caption groups on current compiled-ASR words; audio never changes."""
import copy,re
from . import core,narration_repair as repair,caption_refine,caption_layout,production

def check_boundaries(words,groups):
    """Reject an unambiguous Han phrase assigned to the adjacent display cue.

    This is deliberately an exact, local check, not an ASR correctness check.
    Proper-name corrections, punctuation and one-character ambiguity stay free.
    """
    def clean(text):return re.sub(r'[^\w\u3400-\u9fff]','',text).casefold()
    def joined(a,b):return clean(''.join(w['text'] for w in words[a:b]))
    def han(text):return 2<=len(text)<=8 and re.fullmatch(r'[\u3400-\u9fff]+',text)
    for left,right in zip(groups,groups[1:]):
        boundary=left['word_end'];a=left['word_start'];b=right['word_end']
        ltext=clean(left['text']);rtext=clean(right['text'])
        for index in range(max(a+1,boundary-4),boundary):
            phrase=joined(index,boundary);anchor=joined(a,index)[-4:]
            if (han(phrase) and len(anchor)>=2 and ltext.endswith(anchor)
                    and rtext.startswith(phrase) and not joined(boundary,b).startswith(phrase)):
                raise ValueError(f'字幕断句与字音错位：“{phrase}”写在后一条，却被分给前一条时间；请核对第{index}个字音，将相邻word_end/word_start从{boundary}改为{index}后重试。原音未改。')
        for index in range(boundary+1,min(b,boundary+5)):
            phrase=joined(boundary,index);anchor=joined(index,b)[:4]
            if (han(phrase) and len(anchor)>=2 and ltext.endswith(phrase)
                    and rtext.startswith(anchor) and not joined(a,boundary).endswith(phrase)):
                raise ValueError(f'字幕断句与字音错位：“{phrase}”写在前一条，却被分给后一条时间；请核对第{index}个字音，将相邻word_end/word_start从{boundary}改为{index}后重试。原音未改。')

def prepare(p,args):
    r=repair.report(p);take,words,eid=repair.context(p,r,args['take_id'])
    if args['evidence_id']!=eid:raise ValueError('核对包已过期，重新读取 verification_takes')
    if p.get('caption_suppression'):raise ValueError('有手动隐藏字幕区间，不能自动重建')
    selected=[i for i,c in enumerate(p['captions']) if c['start']<take['end'] and c['end']>take['start']]
    if any(p['captions'][i]['start']<take['start']-.002 or p['captions'][i]['end']>take['end']+.002 for i in selected):
        raise ValueError('现有字幕跨选段边界，不能局部覆盖邻段')
    if any(take['start']<t['end'] and take['end']>t['start'] for t in p.get('listening',[])):raise ValueError('选段与试听重叠，不能重建')
    cursor=0;rebuilt=[]
    for group in args['groups']:
        a,b=group['word_start'],group['word_end'];text=group['text'].strip()
        if type(a) is not int or type(b) is not int or a!=cursor or not a<b<=len(words):raise ValueError('分组须按顺序恰好覆盖全部字音，不能跳字、重叠或越界')
        if not text or len(text)>200:raise ValueError('每组显示文字需要1至200字符')
        start,end=words[a]['start'],words[b-1]['end']
        if end-start<.1:raise ValueError('字音分组过短，不能生成闪现字幕')
        rebuilt.append({'start':start,'end':end,'text':text});cursor=b
    if cursor!=len(words):raise ValueError('分组未覆盖整段剪后字音，不静默删除剩余字幕')
    check_boundaries(words,args['groups'])
    from . import caption_regression
    old={'start':take['start'],'end':take['end'],'text':''.join(p['captions'][i]['text'] for i in selected)}
    conflicts=caption_regression.check(old,''.join(c['text'] for c in rebuilt),words)
    for i in selected:
        original=p['captions'][i]
        replacement=''.join(c['text'] for c in rebuilt if c['start']<original['end'] and c['end']>original['start'])
        conflicts.extend(caption_regression.check(original,replacement,words))
    if conflicts:raise ValueError('字幕重建会改写已识别的口语：'+core.dump(conflicts))
    if args.get('preserve_text',False):
        from . import caption_segments as segments
        original=[p['captions'][i] for i in selected]
        if ''.join(c['text'] for c in rebuilt)!=old['text']:
            raise ValueError('保留原文分句必须逐字保留已有显示文字，包括标点和空格；不能把型号改回识别拼写')
        problems=segments.issues(rebuilt,(p.get('production') or {}).get('plan',{}).get('caption_size',48))
        problems.extend('分句拆开完整词语：'+','.join(f['terms']) for f in segments.flags(rebuilt) if f['kind']=='split_term')
        # Preserve original ASCII separators (e.g. Q2 | 400) and their clocks.
        offsets={};offset=0
        for left,right in zip(rebuilt,rebuilt[1:]):
            offset+=len(left['text']);offsets[offset]=(left['end'],right['start'])
        for edge in segments.preserved_edges(original):
            if offsets.get(edge['offset'])!=(edge['left_end'],edge['right_start']):
                problems.append('原字幕相邻型号/数字的边界及时间必须保留，请使用 caption_segment_apply')
        if problems:raise ValueError('保留原文分句未通过：'+'；'.join(problems))
    if any(b['start']<a['end'] for a,b in zip(rebuilt,rebuilt[1:])):raise ValueError('字幕分组时间重叠，请合并相交字音')
    q=copy.deepcopy(p);caps=[c for i,c in enumerate(q['captions']) if i not in selected]+rebuilt
    caps.sort(key=lambda c:c['start'])
    if any(b['start']<a['end']-.002 for a,b in zip(caps,caps[1:])):raise ValueError('重建会与现有字幕重叠')
    issues=caption_layout.issues(rebuilt,(q.get('production') or {}).get('plan',{}).get('caption_size',48))
    if issues:raise ValueError('重建字幕超过安全行宽，请按字音分组')
    caption_refine.apply_captions(p,q,caps)
    return q,{'take_id':take['take_id'],'evidence_id':eid,'replaced_indices':selected,'new_captions':rebuilt,
        'word_count':len(words),'audio_changed':False,'can_apply':True,'text_preserved':old['text']==''.join(c['text'] for c in rebuilt),
        'scope':'仅按实际剪后ASR字音时间重建本段显示字幕；文字由调用者明确提供，不证明ASR正确、原音完整或重录已删除。其他段字幕、声音和镜头保持原样。'}

def rebuild(args):
    with core.TASK_LOCK,core.LOCK:
        core.ensure_idle(args['project_id']);p=core.get_project(args['project_id'])
        if p['revision']!=args['expected_revision']:raise ValueError('工程版本冲突，请重新读取')
        if p.get('production') and not production.status(p,True).get('ready'):raise ValueError('制作计划已过期，先修复来源')
        q,result=prepare(p,args);dry=args.get('dry_run',True)
        if not dry:core.commit_change(p,q,'依据剪后字音重建单段字幕，声音不变')
        return result|{'dry_run':dry,'revision':p['revision'] if dry else q['revision'],
            'next':'重新narration_verify，再抽查实际字幕导出；重建不是原音修剪。'}
