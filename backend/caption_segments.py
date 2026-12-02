"""Regroup approved display text at anchored ASR boundaries, without rewriting it."""
import copy
import re
from difflib import SequenceMatcher
from . import core, caption_refine as refine, caption_layout as layout, caption_regression as regression
from . import production as pr, narration_repair as repair, narration_verification as verify

VERSION = 4
MAX_CHARS = 24
MIN_SECONDS = .65
MAX_SECONDS = 6.
SCOPE = '只重分当前显示字幕，不改一个字、声音或镜头。新增切点来自当前剪后ASR；fixed切点保留原字幕时间，防止型号与下一句数字连写。不按字数估时；分词保护不完整，建议仍须按语义核对，不证明听审。'
TERMS = ('替换 连续 心率监测 心率 监测 点测 运动手环 走跑课程 运动教练 自定义 主动降噪 通话降噪 被动降噪 '
         '骨传导 空间音效 杜比音效 低频补偿 动态推力 分离度 控制力 低音炮 输出口 输入口 丝绢膜 钛膜 '
         '长冲程 双磁路 双磁 铁氧体 聚合带宽 编解码 硬解码 软件解码 硬件解码 硬解 软解 缩略图 '
         '一对一 新手引导 知识中心 分频器 分频 声学调教 声学结构 声场 结像 中低频 高低频 '
         '入门 监听 日常 需求 选购 建议 续航 办公 佩戴 支持 提升 输出 输入 可以 需要 没有 '
         '以及 而且 但是 因为 所以 如果 虽然 不过 同时 另外 此外 确实 基本 完全 非常 明显 '
         '讨喜 拾音 耳夹 温和 液态硅胶 钛弧 回弹 氛围感 稳固 亲肤 防滑 便利性').split()


def count(text): return sum(c.isalnum() for c in text)


def protected(text):
    spans=[]
    for pattern in (r'[A-Za-z0-9]+(?:[ .+/_%\-][A-Za-z0-9]+)*',
                    r'\d+(?:\.\d+)?\s*(?:英寸|毫米|厘米|小时|分钟|秒钟|分钟|万元|元|瓦|寸|度|秒|套|种|个|路|麦|米|倍|年|天|帧|核|口|盘)'):
        spans.extend((m.start(),m.end()) for m in re.finditer(pattern,text))
    for term in TERMS:
        spans.extend((m.start(),m.end()) for m in re.finditer(re.escape(term),text))
    return sorted(set(spans))


def preserved_edges(caps):
    """Do not join Q2 | 400 into a new model/price token. Keep its old clock."""
    result=[];offset=0
    for left,right in zip(caps,caps[1:]):
        offset+=len(left['text']);a=left['text'][-1:];b=right['text'][:1]
        if a.isascii() and a.isalnum() and b.isascii() and b.isalnum():
            result.append({'offset':offset,'left_end':left['end'],'right_start':right['start'],'fixed':True,
                           'basis':'保留原字幕边界，避免相邻型号/数字连写；未重新推算其时间'})
    return result


def spans_between(text,edges):
    points=[0,*[e['offset'] for e in edges],len(text)]
    return [(a+start,b+start) for start,end in zip(points,points[1:]) for a,b in protected(text[start:end])]


def flags(caps):
    result=[];text=''.join(c['text'] for c in caps);spans=spans_between(text,preserved_edges(caps));offset=0
    for i,c in enumerate(caps):
        if count(c['text'])>MAX_CHARS:result.append({'kind':'long','index':i,'text':c['text']})
        if c['end']-c['start']>MAX_SECONDS:result.append({'kind':'long_hold','index':i,'text':c['text']})
        offset+=len(c['text'])
        broken=[text[a:b] for a,b in spans if a<offset<b]
        if i<len(caps)-1 and broken:result.append({'kind':'split_term','index':i,'terms':broken})
    return result


def audio_words(p):
    words,basis=regression.words(p)
    if not words:raise ValueError('没有当前音轨的有效逐字识别，先 narration_verify；不能用字幕制造时间')
    return words,basis


def boundaries(text,words,preserved=None):
    target,positions=refine.indexed(text);source='';edges=[]
    for i,w in enumerate(words):
        token=refine.indexed(w['text'])[0];source+=token
        if token and i+1<len(words):edges.append((len(source),i))
    matcher=SequenceMatcher(None,source,target,autojunk=False)
    if not source or matcher.ratio()<.8:return [],'当前字音和显示文字差异较大，需要先核对，未猜测分句时间'
    equal={a+j:b+j for a,b,n in matcher.get_matching_blocks() for j in range(n)}
    preserved=preserved or [];spans=spans_between(text,preserved);result=[]
    for k,i in edges:
        # Six exact normalized characters bridge both sides of an ASR word edge.
        if not 3<=k<=len(source)-3:continue
        aligned=[equal.get(j) for j in range(k-3,k+3)]
        if any(x is None for x in aligned) or aligned!=list(range(aligned[0],aligned[0]+6)):continue
        offset=positions[equal[k]]
        if any(a<offset<b for a,b in spans) or any(e['offset']==offset for e in preserved):continue
        left,right=words[i]['end'],words[i+1]['start']
        if right<left-.002:continue
        # Do not carry punctuation to the next cue by cutting before it.
        result.append({'id':pr.digest([offset,left,right])[:12],'offset':offset,'left_end':left,'right_start':max(left,right),
            'left_context':text[max(0,offset-12):offset],'right_context':text[offset:offset+12],
            'pause':round(max(0,right-left),3)})
    for edge in preserved:
        offset=edge['offset']
        result.append({**edge,'id':pr.digest(['original',edge])[:12],
            'left_context':text[max(0,offset-12):offset],'right_context':text[offset:offset+12],
            'pause':round(max(0,edge['right_start']-edge['left_end']),3)})
    result.sort(key=lambda c:c['offset'])
    return result,None


def groups(packet,cut_ids):
    known={c['id']:c for c in packet['boundaries']}
    if not isinstance(cut_ids,list) or any(not isinstance(i,str) or i not in known for i in cut_ids) or len(set(cut_ids))!=len(cut_ids):
        raise ValueError('分句点必须来自当前核对包，不能重复、编造或传入字符数')
    selected=[known[i] for i in cut_ids]
    if any(c.get('fixed') and c['id'] not in cut_ids for c in packet['boundaries']):
        raise ValueError('必须保留 fixed 原字幕边界，不能将相邻型号与数字连接成一个词')
    if selected!=sorted(selected,key=lambda c:c['offset']):raise ValueError('分句点必须按显示文字顺序排列')
    result=[];offset=0;start=packet['start']
    for cut in selected:
        result.append({'start':start,'end':cut['left_end'],'text':packet['text'][offset:cut['offset']]})
        offset=cut['offset'];start=cut['right_start']
    result.append({'start':start,'end':packet['end'],'text':packet['text'][offset:]})
    return result


def issues(rows,size):
    result=[]
    for i,c in enumerate(rows):
        duration=c['end']-c['start'];n=count(c['text'])
        if n==0 or n>MAX_CHARS:result.append(f'第{i+1}条为{n}个字母/汉字/数字字符，范围为1–{MAX_CHARS}')
        if not MIN_SECONDS<=duration<=MAX_SECONDS:result.append(f'第{i+1}条显示{duration:.2f}秒，范围为{MIN_SECONDS}–{MAX_SECONDS}秒')
        if len(layout.lines(c['text'],size))>1:result.append(f'第{i+1}条超过实际字体的一行安全宽度')
    return result


def suggestion(packet):
    """Length/pause hints only. The caller must choose semantic boundaries."""
    cuts=packet['boundaries'];nodes=[None,*cuts,None];cost={0:(0.,[])};fixed=[c['offset'] for c in cuts if c.get('fixed')]
    counts=[0]
    for char in packet['text']:counts.append(counts[-1]+int(char.isalnum()))
    for j in range(1,len(nodes)):
        last=j==len(nodes)-1;offset=len(packet['text']) if last else nodes[j]['offset']
        for i in range(j):
            if i not in cost:continue
            prev=nodes[i];begin=prev['offset'] if prev else 0;n=counts[offset]-counts[begin]
            if any(begin<edge<offset for edge in fixed):continue
            if not 1<=n<=MAX_CHARS:continue
            text=packet['text'][begin:offset]
            start=prev['right_start'] if prev else packet['start'];end=packet['end'] if last else nodes[j]['left_end']
            if not MIN_SECONDS<=end-start<=MAX_SECONDS or len(layout.lines(text,packet['caption_size']))>1:continue
            penalty=0 if last or text[-1:] in '，。；！？,;!?' else 1.5
            if not last and text[-1:] in '的把被让将能替及与和是加在为':penalty+=4
            pause=0 if last else min(nodes[j]['pause'],.5)*3
            score=cost[i][0]+1+(n-16)**2/256+penalty-pause
            if j not in cost or score<cost[j][0]:cost[j]=(score,cost[i][1]+([] if last else [nodes[j]['id']]))
    if len(nodes)-1 not in cost:return {'available':False,'reason':'当前可靠边界无法同时满足时长与行宽，需要逐段核对'}
    ids=cost[len(nodes)-1][1]
    return {'available':True,'cut_ids':ids,'captions':groups(packet,ids),'note':'仅为本地长度/标点/停顿建议，未完成语义判断，不能自动视为最佳分句。'}


def packet(p,tid,words,basis):
    take=repair.take(p,tid)
    selected=[i for i,c in enumerate(p['captions']) if c['start']<take['end'] and c['end']>take['start']]
    if not selected:raise ValueError('该选段没有已有显示字幕，不能制造新文案')
    caps=[p['captions'][i] for i in selected]
    if p.get('caption_suppression'):raise ValueError('存在手动隐藏字幕区间，不能自动重分')
    if any(c['start']<take['start']-.002 or c['end']>take['end']+.002 for c in caps):raise ValueError('字幕跨选段边界，需要另行核对')
    if any(b['start']<a['end']-.002 for a,b in zip(caps,caps[1:])):raise ValueError('原字幕重叠或错序，需要先核对')
    if any(take['start']<t['end'] and take['end']>t['start'] for t in p.get('listening',[])):raise ValueError('选段与试听重叠，不能自动重分')
    chosen=repair.words_for(take,[{'start':take['start'],'end':take['end'],'words':words}])
    chosen=[w for w in chosen if w['start']>=caps[0]['start']-.002 and w['end']<=caps[-1]['end']+.002]
    if not chosen:raise ValueError('当前显示区间没有可用字音')
    text=''.join(c['text'] for c in caps)
    if len(text)>1200:raise ValueError('该选段文字过长，需先局部核对')
    cuts,reason=boundaries(text,chosen,preserved_edges(caps))
    if reason:raise ValueError(reason)
    from . import script_segmentation
    known={c['offset'] for c in cuts}
    cuts.extend(c for c in script_segmentation.spoken_edges(text,chosen,p.get('script',''),preserved_edges(caps)) if c['offset'] not in known)
    cuts.sort(key=lambda c:c['offset'])
    result={'take_id':tid,'start':caps[0]['start'],'end':caps[-1]['end'],'text':text,'caption_indices':selected,
        'existing_captions':caps,'boundaries':cuts,'word_basis':basis,
        'caption_size':(p.get('production') or {}).get('plan',{}).get('caption_size',p.get('caption_size',48)),
        'limits':{'max_characters':MAX_CHARS,'min_seconds':MIN_SECONDS,'max_seconds':MAX_SECONDS,'max_lines':1},'scope':SCOPE}
    # Other takes may be repaired in between. Bind this take and its audio,
    # rather than making every independent packet expire on unrelated edits.
    audio=verify.binding(p)
    result['evidence_id']=pr.digest({'version':VERSION,'take':take,'caps':caps,'words':chosen,
        'audio':{k:audio[k] for k in ('version','model','compiled_id','audio_fingerprint','mapping_signature')},
        'boundaries':cuts,'size':result['caption_size']})
    from .script_segmentation import proposal
    result['script_suggested']=proposal(result,p.get('script',''))
    result['suggested']=suggestion(result)
    return result


def compact(packet):
    """Bounded, lossless boundary table for model context; no mechanical proposal."""
    if 'boundaries' not in packet:return packet
    keys=('take_id','start','end','text','evidence_id','existing_captions','limits','scope')
    result={k:packet[k] for k in keys}
    result['boundary_columns']=['id','offset','left_end','right_start','left_context','right_context','fixed']
    result['boundaries']=[[c['id'],c['offset'],c['left_end'],c['right_start'],c['left_context'],c['right_context'],bool(c.get('fixed'))] for c in packet['boundaries']]
    if packet.get('script_suggested',{}).get('available'):
        result['script_suggested']=packet['script_suggested']
    result['fixed_cut_ids']=[c['id'] for c in packet['boundaries'] if c.get('fixed')]
    return result


def read(args):
    p=core.get_project(args['project_id'])
    try:words,basis=audio_words(p)
    except ValueError as exc:words=[];basis=str(exc)
    mapping=(p.get('voice_compilation') or {}).get('mapping',[])
    if args.get('take_ids'):
        if not words:raise ValueError(basis)
        items=[]
        for tid in args['take_ids']:
            try:
                value=packet(p,tid,words,basis);items.append(compact(value) if args.get('compact') else value)
            except ValueError as exc:items.append({'take_id':tid,'available':False,'reason':str(exc)})
        return {'revision':p['revision'],'items':items,'scope':SCOPE}
    rows=[]
    for t in mapping:
        caps=[c for c in p['captions'] if c['start']<t['end'] and c['end']>t['start']]
        candidates=flags(caps)
        if candidates:rows.append({'take_id':t['take_id'],'start':t['start'],'end':t['end'],
            'text':''.join(c['text'] for c in caps),'issues':candidates})
    offset=args.get('offset',0);limit=args.get('limit',12)
    return {'revision':p['revision'],'total':len(rows),'items':rows[offset:offset+limit],
        'word_basis':basis,'scope':SCOPE,'quality_approved':False}


def apply(args):
    with core.TASK_LOCK,core.LOCK:
        core.ensure_idle(args['project_id']);p=core.get_project(args['project_id'])
        if p['revision']!=args['expected_revision']:raise ValueError('工程版本冲突，请重新读取')
        if p.get('production') and not pr.status(p,True).get('ready'):raise ValueError('制作计划已过期，请先修复来源')
        words,basis=audio_words(p);seen=set();replaced=set();new=[];report=[]
        for item in args['takes']:
            tid=item['take_id']
            if tid in seen:raise ValueError('不能重复提交同一个选段')
            seen.add(tid);pac=packet(p,tid,words,basis)
            if pac['evidence_id']!=item['evidence_id']:raise ValueError(f'{tid} 字幕或字音依据已变化，重新读取核对包')
            rows=groups(pac,item['cut_ids']);problems=issues(rows,pac['caption_size'])
            if problems:raise ValueError(f'{tid} 分句未通过：'+ '；'.join(problems))
            assert ''.join(c['text'] for c in rows)==pac['text']
            if replaced.intersection(pac['caption_indices']):raise ValueError('字幕跨选段，不允许重复覆盖')
            replaced.update(pac['caption_indices']);new.extend(rows)
            report.append({'take_id':tid,'new_captions':rows,'reason':item['reason'],'text_preserved':True})
        caps=[c for i,c in enumerate(p['captions']) if i not in replaced]+new;caps.sort(key=lambda c:c['start'])
        if any(b['start']<a['end']-.002 for a,b in zip(caps,caps[1:])):raise ValueError('新分句与其他字幕重叠')
        q=copy.deepcopy(p);refine.apply_captions(p,q,caps);dry=args.get('dry_run',True)
        changed=q['captions']!=p['captions']
        if not dry and changed:core.commit_change(p,q,'按语义选择真实字音分句点，保持字幕文字与声音')
        return {'revision':p['revision'] if dry or not changed else q['revision'],'dry_run':dry,'can_apply':True,'changed':changed,'saved':not dry and changed,
            'takes':report,'audio_changed':False,'text_preserved':True,'scope':SCOPE,
            'next':('本次仅预检查，尚未保存。已确定这些语义分句时，用同样takes和当前expected_revision、dry_run=false保存；无需重新读相同核对包。'
                    if dry and changed else '实际渲染检查字幕断句和阅读节奏；ASR时间与文本保留不等于听审或整片通过。')}
