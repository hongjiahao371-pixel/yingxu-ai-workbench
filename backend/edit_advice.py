"""Local, read-only editorial guidance. Source descriptions are leads, not object detections."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict, Counter
import json
import math
from pathlib import Path
import re
import unicodedata
from . import core, cut_review, media, picture_check, source_review, storyboard, score_plan

SCOPE = ('按定时字幕对照时间线标注、素材描述和已记录的抽帧观察。'
         '候选入点需回看，文字相似不证明主体、型号或动作正确。未更改原稿、口播或时间线。')

# A question such as 有没有喝水 is not a counterexample. Nor is the
# absence of a dispenser, a log entry or a measurement.
NO_DRINK=r'(?<!有)(?:没(?:有)?|未)在?(?:喝水|饮水(?!机|器|记录|事件|次数|量|区域)|喝(?!水))'

# Each entry separates the purpose of the line from what would actually
# support it visually. A mention of a device alone is not proof of a result.
INTENTS = [
    ('wish','设想与计划',r'想试试|有没有可能|或许|还想再|有机会的话|后面.*打算',
     '设想|规划|示意|草图|原型|口播|概念',
     '标清设想或用讲述人出镜，避免把尚未落地的功能当成已上线。','标明设想的示意图或正面口播'),
    ('pause','反差与停顿',r'发呆|只是.*看着|'+NO_DRINK,
     '发呆|静坐|望着|蹲着|停留|静止',
     '把“以为在做”和“实际没做”分开，留够看清动作的时间。','停留但未做动作的反例'),
    ('estimate','估算与限制',r'预估|粗略|只能作为参考|不能当成|不能代替|不代表|并不意味着',
     '估算|估计|预估|计算|演算|说明|口播|图解',
     '区分实测与推算，保留限定条件，避免只给一个结果数字。','有估算依据的画面或正面解释'),
    ('bill','缴费记录',r'账单|电费|缴费',
     '账单|电费|缴费|水电费|用电|电量明细',
     '给观众时间看清缴费记录，核对周期和费用口径。','缴费明细或用电记录的可读近景'),
    ('wallet','反应与代价',r'钱包|没钱|顶不住',
     '钱包|掏口袋|翻口袋|摸口袋|摊手|无奈|空口袋',
     '接掏口袋或摊手的动作，保留反应，无需再叠收费图。','掏口袋或人物反应实拍'),
    ('calibration','样本与校准',r'样本|校准|校正',
     '校准|样本|样例|对照图|标准调整|校正',
     '展示挑选的样本和调整前后的判断依据。','样本或校准过程'),
    ('error','误判与反例',r'误判|误报|误识|识别成|错把|没有识别|漏识|报错|翻车|不靠谱|当成了',
     '误报|反例|误判|误识|识别成|错判|失败|报错|错误记录|识别错误|漏识',
     '先给出导致误判的原画面，再对照错误结果。', '误判时的原画面或错误记录'),
    ('cost','成本与代价',r'账单|电费|缴费|费用|钱包|没钱|太贵|预算|花费|收费|顶不住|成本|价格',
     '账单|电费|缴费|费用|钱包|掏口袋|价格|消费记录|价目|支付|付款|水电费|报价',
     '说到数字时让账单或价格留在画面上，反应镜头接在数字后面。','费用明细、账单或掏钱包的实拍'),
    ('delivery','消息与报告',r'推送|日报|月报|周报|报告|通知|发送给|收到消息|发给我|接入飞书',
     '推送|消息|通知|日报|周报|月报|飞书|报告|邮件|收件箱|聊天记录|报告页',
     '先让观众看到收到的内容，留出读标题和关键数字的时间。','手机收到消息或报告页面的近景'),
    ('region','位置与范围',r'标出|画出|圈出|圈选|识别区域|饮水区域|检测区域|水面的位置|选定范围',
     '标注|水面|范围|区域|俯拍|圈选|选区|画框|轮廓|遮罩',
     '选边界清楚的正面或俯视镜头，标注需贴着主体移动。','边界清晰的主体特写或区域设置录屏'),
    ('care','生活与经历',r'生病|尿闭|医院|宠物医生|看病|手术|住院|治疗|不舒服|病史|受伤',
     '住院|治疗|医院|看病|手术|生病|病历|伊丽莎白圈|输液|休养|康复|陪伴',
     '用真实经历或生活细节承接这句话，留一点停顿。','对应经历的照片或生活实拍'),
    ('evidence','查看结果',r'记录列表|历史日期|点击日历|看一眼|查看|回看|面板|回放|日历|统计|测试结果|实测|跑分|对比图|准确率',
     '面板|图表|仪表盘|结果|日历|趋势|数据页|测试|实测|跑分|历史|回放|记录页|列表|折线|统计|实时监控',
     '给结果页或实测过程，关键数字出现后再切走。','能读清结果和日期的页面或实测镜头'),
    ('install','部署与操作',r'部署|安装|搭建|第一步|选择菜单|按下|输入命令|点击|扫码|打包|封装|下载|配置文件|代码仓库|github',
     '终端|代码|命令|部署|安装|容器|docker|github|仓库|录屏|设置页|配置|菜单|点击|操作|下载',
     '保留操作起点、关键一步和结果，检查录屏中的账号及地址。','完整操作过程的录屏或实拍'),
    ('spec','参数与型号',r'处理器|内存|显存|网口|接口|分辨率|刷新率|功耗|英寸|规格|频率|型号|续航|[0-9]\s*(?:gb|tb|ghz|mhz|hz|mah|瓦|帧)',
     '参数|规格|细节|特写|正面|接口|网口|铭牌|机身|盘位|产品|功耗|实测|跑分|测试|显卡|处理器|内存|配置页',
     '优先稳机位或可读参数页，给数字留出阅读时间。','对应产品的稳定特写或可读规格页'),
    ('action','行为与过程',r'喝水|饮水|进食|吃饭|走过去|靠近|拿起|放下|摆出|开箱|拆开|拿出来|插上|插入|接上|打开盒',
     '喝水|饮水|靠近|进食|吃饭|走动|放下|摆放|开箱|拆开|拿起|插入|开盖|动作|演示|操作',
     '保留动作开始与结束，切点落在动作完成处。','能看到完整动作的连续实拍'),
    ('concept','工作原理',r'原理|算法|模型|判断|检测|追踪|识别|逻辑|自动校准|校准|分析画面|分析数据',
     '检测|识别|追踪|监控|原理|示意|分析|推理|框选|标注|热力图|流程图|架构图',
     '让输入和输出的关系可见，避免用同一张产品图解释全过程。','输入画面与识别结果的对照'),
]
INTENTS=[(k,t,re.compile(exp,re.I),words.split('|'),hint,need) for k,t,exp,words,hint,need in INTENTS]
GENERIC=('context','讲述与过渡',None,[],'保持叙述连贯，可延续上个动作或切回说话人。','')
# Only surface terms actually spoken and visually supported. Exact model
# names are separate from their broader product family.
PRODUCTS=('NAS','GPU','CPU','显卡','主机','摄像头','相机','镜头模组','手机','平板','饮水机','路由器','交换机','显示器','耳机','音箱','键盘','笔记本电脑','投影仪','手表','扫地机','麦克风','净水器','吸尘器','无人机','充电器','硬盘','鼠标','洗地机')
MODELS=re.compile(r'(?<![A-Za-z0-9])(?!ti\s+\d+gb?(?![a-z0-9]))[a-z]{2,}[- ]?\d{2,}[a-z0-9-]*(?![a-z0-9])',re.I)
NEG=r'(?:没出现|未见|(?<!有)没(?:有)?在?|未在?|未显示|不含|不展示|没有拍到|不出现|不是|移除|去掉|无|并非|未拍到|不带)\s*$'


def norm(text):
    return unicodedata.normalize('NFKC',str(text or '')).casefold()


def contains(text, word):
    text,word=norm(text),norm(word)
    if not word or word not in text:return False
    pattern=(r'(?<![a-z0-9])' if word[0].isascii() and word[0].isalnum() else '')+re.escape(word)
    if word[-1].isascii() and word[-1].isalnum():pattern+=r'(?![a-z0-9])'
    return any(not re.search(NEG,text[max(0,m.start()-10):m.start()]) for m in re.finditer(pattern,text))


def _model_match(text,models):
    # Treat RTX4090, RTX-4090 and RTX 4090 alike. A different generation
    # or an explicitly absent model cannot prove a specification.
    if not models:return True
    keys={re.sub(r'[- ]','',norm(m)) for m in models}
    return any(re.sub(r'[- ]','',m) in keys and contains(text,m) for m in MODELS.findall(norm(text)))


def _support(text,kind,anchors):
    hits=[x for x in anchors if contains(text,x)]
    if kind=='pause':
        match=re.search(NO_DRINK,text)
        if match:hits.append(match.group())
    return hits


def _shared(text,words,wanted):
    # The bigram overlap must not reintroduce a negated anchor as evidence.
    return {w for w in words & wanted if contains(text,w)}


def tokens(text):
    items=set()
    for phrase in re.findall(r'[a-z][a-z0-9-]{1,}|[\u3400-\u9fff]+',norm(text)):
        if phrase[0].isascii():items.add(phrase)
        else:
            items.update(phrase[i:i+2] for i in range(len(phrase)-1))
    return items-set('就是 一个 我们 可以 这个 现在 时候 需要 自己 然后 这样 还是 有了 已经 所以 一下 看到 今天 之后 直接 什么 怎么 如果 它的 我家 这里 也是 画面 里面 上面 每天 还有 比较 因为 一直 这次 有点 那么'.split())


def purpose(text):
    if re.search(r'不(?:用|需要|必).{0,6}(?:打开|操作)|走过去一看',text):return GENERIC
    return next((r for r in INTENTS if r[2].search(text)), GENERIC)


def _specific(text,kind):
    # Same role is not necessarily the same subject, e.g. a GPU vs a router.
    if kind=='action':
        return next((terms for terms in [('开箱','拆开','开盖'),('插上','插入','接线'),
                     ('拿起','放下','摆放','放到','摆出','手拿'),('喝水','舔水','饮水动作','饮水中'),
                     ('进食','吃饭'),('靠近','走近','接近')] if any(w in text for w in terms)),())
    if kind=='spec':
        return next((group for group in [('显存',),('内存','DDR'),('处理器','CPU'),('网口','以太网'),('功耗','功率','用电'),
                     ('显卡','GPU'),('接口',),('分辨率',),('刷新率',),('续航','电池')]
                     if any(contains(text,w) for w in group)),())
    if kind=='install':
        return tuple(v for v in ('Docker','GitHub','Skill','UPK','应用商店') if contains(text,v))
    if kind=='error':
        return tuple(v for v in ('水柱','行人','人走','车牌') if contains(text,v))
    if kind=='region' and '水面' in text:return ('水面','水碗','水盆')
    if kind=='evidence' and '日历' in text:return ('日历','日期')
    return ()


def _observed(p):
    """Index only actual, current observations. Never use a requested target as evidence."""
    if not p.get('id'):return {}
    result=defaultdict(list)
    data=source_review.state(p['id'])
    for key,review in {r['packet_id']:r for r in data['reviews']}.items():
        packet=data['packets'].get(key)
        if not packet or not source_review.current(p,packet):continue
        for frame in review['items']:
            if frame['status']!='present':continue
            text=(frame['observed']+' '+frame.get('visible_text','')).strip()
            result[packet['asset_id']].append((frame['seconds'],text[:480],bool(packet.get('crop'))))
    for obs in storyboard.latest_views(storyboard.observations(p)):
        structured=obs.get('structured') or {}
        if structured.get('status')!='structured_candidate':continue
        for view in structured.get('views',[]):
            aid=obs['asset_id']
            if view['asset_id']!=aid:continue
            a=next((a for a in p['assets'] if a['id']==aid),None)
            try:
                if not a or core.fingerprint(a['path'])!=obs.get('fingerprint'):continue
            except (OSError,KeyError):continue
            parts=[view.get('composition','')]
            for obj in view.get('objects',[]):
                parts.extend([obj.get('kind',''),obj.get('appearance',''),*obj.get('visible_text',[])])
            text=' '.join(str(v) for v in parts if v)
            seconds=obs.get('seconds')
            if text and type(seconds) in (int,float):
                result[aid].append((seconds,text[:480],bool(obs.get('crop'))))
    return result


def _catalog(p):
    observations=_observed(p)
    catalog={}
    for a in p.get('assets',[]):
        if a.get('kind') not in ('video','image','graphic'):continue
        aid=a['id']
        try:
            fp=core.fingerprint(a['path']) if Path(a['path']).is_file() else None
        except (KeyError,OSError,TypeError):fp=None
        fresh=bool(fp and (not a.get('fingerprint') or a['fingerprint']==fp))
        text=' '.join(str(s) for s in [a.get('description'),*(a.get('tags') or [])] if s)[:1500] if fresh else ''
        defects=[]
        if fresh and p.get('id') and a['kind']=='video':
            file=picture_check._file(p['id'],'asset',aid)
            if file.is_file():
                try:
                    r=json.loads(file.read_text(encoding='utf8'))
                    if fp==r.get('fingerprint') and r.get('version')==picture_check.VERSION:
                        defects=[(c['start'],c['end']) for c in r['candidates'] if c['kind'] in ('soft','flash','stutter','shake')]
                except (OSError,ValueError,TypeError,KeyError):pass
        motion=a.get('motion_analysis') or {}
        ranges=motion.get('suggested_ranges',[]) if fp and motion.get('fingerprint')==fp else []
        catalog[aid]=dict(asset=a,text=text,fresh=fresh,observations=observations.get(aid,[]) if fresh else [],
                          ranges=ranges,defects=defects,words=tokens(text))
    return catalog


def _terms(cues,settings):
    rule=settings.get('term','').strip()
    if rule:
        words=list(dict.fromkeys(s.strip() for s in re.split('[,，、|]',rule) if s.strip()))
        if not words or len(words)>8 or any(len(s)>50 for s in words):raise ValueError('请填写 1 到 8 个产品名或别称')
        groups=[words]
    else:
        names=list(PRODUCTS)
        for c in cues:
            for match in MODELS.findall(c['text']):
                if match.casefold() not in {x.casefold() for x in names}:names.append(match)
        groups=[[term] for term in names[:100]]
    first=[]
    for group in groups:
        cue=next((c for c in cues if any(contains(c['text'],w) for w in group)),None)
        if not cue and not rule:continue
        time=settings.get('reveal') if rule else None
        if time is None:time=cue['start'] if cue else None
        first.append(dict(name=group[0],aliases=group,start=time,spoken=cue['start'] if cue else None,
                          cue=cue['text'] if cue else '',manual=bool(rule and settings.get('reveal') is not None)))
    return sorted(first,key=lambda r:r['start'] if r['start'] is not None else math.inf)


def _shots(p,cat):
    """Use distinct source, subtitle and timeline clocks, including retimed shots."""
    fps=p['fps'];cursor=0;shots=[];layers=defaultdict(list)
    for a,b,sid,aid,kind,text in cut_review._layers(p):
        if not kind.endswith('描述'):
            layers[sid].append((a,b,kind,text[:320]))
        elif kind=='画中画描述' and cat.get(aid,{}).get('fresh'):
            layers[sid].append((a,b,kind,text[:320]))
    for i,s in enumerate(p.get('scenes',[])):
        lo=cursor/fps
        cursor+=s['frames'];hi=cursor/fps
        aid=s.get('asset_id');asset=cat.get(aid,{})
        ev=layers[s['id']][:]
        if asset.get('text'):ev.append((lo,hi,'素材描述',asset['text']))
        entry=s.get('source_in',0);speed=float(s.get('speed',1))
        if speed>0:
            for sec,text,crop in asset.get('observations',[]):
                t=lo+(sec-entry)/speed
                if lo<=t<hi:ev.append((t,min(t+.15,hi),'局部抽帧' if crop else '抽帧记录',text))
        shots.append(dict(index=i,scene_id=s['id'],asset_id=aid,name=asset.get('asset',{}).get('name',''),
                          start=lo,end=hi,source_in=entry,speed=speed,evidence=ev,locked=bool(s.get('locked'))))
    return shots


def _early(shots,terms,allow):
    if allow:return {}
    output={}
    for shot in shots:
        conflicts=[]
        for r in terms:
            cut=r['start']
            if cut is None or shot['start']>=cut:continue
            for start,end,kind,text in shot['evidence']:
                if not any(contains(text,t) for t in r['aliases']):continue
                # Ignore short natural pre-roll and segment-level metadata
                # when the whole shot merely leads into the same phrase.
                if cut-start<(.15 if r['manual'] else .75):continue
                if kind.endswith('描述') and not r['manual']:
                    if end>cut:continue
                    # Background props are not necessarily a product reveal.
                    if any(re.search(r'(?:后方|一侧|旁边|身后|背景|后面|角落|边缘).{0,10}'+re.escape(t),text,re.I)
                           for t in r['aliases']):continue
                conflicts.append(dict(term=r['name'],expected=cut,begin=start,end=min(end,cut),
                    evidence=kind,detail=text[:170],cue=r['cue'],manual=r['manual']))
                break
        if conflicts:output[shot['scene_id']]=conflicts
    return output


def _options(info,duration,frames,fps):
    a=info['asset']
    if a['kind']=='image':return [(0,info['text'],'素材描述',None,info['words'])]
    # Do not infer arbitrary alternative crops from an undifferentiated long take.
    if media.available_video_frames(a,0,fps)<frames:return []
    last=max(0,float(a['duration'])-duration)
    opts=[]
    for sec,text,crop in info['observations']:
        t=min(last,max(0,sec-duration*.45))
        opts.append((t,text,'局部抽帧' if crop else '抽帧记录',sec,tokens(text)))
    default=min(last,max(0,a.get('motion_start') or 0))
    if not a.get('motion_start_manual'):
        for r in info['ranges']:
            if r['end']-r['start']>=duration:
                default=r['start'];break
    opts.append((default,info['text'],'素材描述',None,info['words']))
    return opts


def _rank(cat,q,duration,fps,avoid,terms,used,here):
    kind,_,_,anchors,_,_=q['intent']
    wanted=q['words'];specific=_specific(q['text'],kind)
    frames=max(1,round(duration*fps))
    found=[];skipped=Counter()
    for aid,info in cat.items():
        a=info['asset']
        if not info['fresh'] or a.get('excluded') or a['kind'] not in ('image','video') or aid in here:continue
        if not (info['words']&wanted or info['observations'] or (anchors and any(word in norm(info['text']) for word in anchors))
                or kind=='pause' and re.search(NO_DRINK,info['text'])):continue
        # Untimed metadata cannot establish a safe subrange. For sampled
        # evidence check every frame in the proposed take, including when
        # the option itself is based on a neutral description.
        if any(contains(info['text'],name) for aliases,_ in avoid for name in aliases):
            skipped['early']+=1;continue
        blocked=[(sec,until) for aliases,until in avoid for sec,detail,_ in info['observations']
                 if any(contains(detail,name) for name in aliases)]
        choices=[]
        for start,text,basis,observed,words in _options(info,duration,frames,fps):
            if not text:continue
            if any(a['kind']=='image' or start<=sec<start+min(duration,until) for sec,until in blocked):
                skipped['early']+=1;continue
            if any(lo<start+duration and hi>start for lo,hi in info['defects']):
                skipped['quality']+=1;continue
            if a['kind']=='video' and media.available_video_frames(a,start,fps)<frames:continue
            matches=_support(text,kind,anchors)
            overlap=_shared(text,words,wanted)
            direct=[t['name'] for t in terms if any(contains(text,w) and contains(q['text'],w) for w in t['aliases'])]
            if specific and not any(contains(text,w) for w in specific):continue
            if kind!='context' and not matches:continue
            if not matches and not direct and len(overlap)<2:continue
            if kind=='spec' and not _model_match(text,q['models']):continue
            hits=list(dict.fromkeys(direct+matches+sorted(overlap)))[:5]
            repeats=any(lo<start+duration and hi>start for lo,hi in used.get(aid,[]))
            score=4*len(matches)+min(10,len(overlap)*2)+5*len(direct)+(5 if observed is not None else 0)-(4 if repeats else 0)
            if a['kind']=='image' and kind=='action':continue
            cautions=[]
            if repeats:cautions.append('同一素材区间已在片中使用')
            if observed is not None:cautions.append('只核对过一个取样时刻')
            if a.get('log_profile') in ('dlog','dlog_m','dlog2') and not a.get('lut'):cautions.append('需检查 Log 还原')
            choices.append((score,dict(asset_id=aid,name=a['name'],kind=a['kind'],source_in=round(start,6),
                source_out=round(start+duration,6) if a['kind']=='video' else None,observed_at=observed,
                evidence=basis,detail=text[:180],hits=hits,cautions=cautions)))
        if choices:found.append(max(choices,key=lambda t:t[0]))
    return [r for _,r in sorted(found,key=lambda x:(-x[0],x[1]['name'],x[1]['asset_id']))[:3]],dict(skipped)


def _query(p,settings):
    if not isinstance(settings,dict) or set(settings)-{'term','reveal','allow','srt'}:
        raise ValueError('剪辑判断参数无效')
    term=settings.get('term','')
    if not isinstance(term,str) or len(term)>420 or type(settings.get('allow',False)) is not bool:
        raise ValueError('请核对产品名和预告设置')
    reveal=settings.get('reveal')
    if reveal is not None and (not term.strip() or type(reveal) not in (int,float)
                                or not math.isfinite(reveal) or not 0<=reveal<=86400):
        raise ValueError('指定出场时间时请提供产品名和有效秒数')
    text=settings.get('srt')
    if text is not None:
        if not isinstance(text,str) or not 0<len(text)<=4000000:raise ValueError('请选择有效的 SRT 字幕文件')
        try:
            cues=media.parse_srt(text.lstrip('\ufeff'))
            if not cues or any(not (0<=c['start']<c['end']<=86400) for c in cues):raise ValueError()
        except (ValueError,IndexError,TypeError,OverflowError):
            raise ValueError('无法读取字幕时间，请使用含起止时间的 UTF-8 SRT 文件') from None
        # A different cut's sidecar cannot authorize music changes or establish
        # what is visible on the current timeline. Only use it for planning.
        p=dict(p,captions=cues,timing_estimated=False,scenes=[],listening=[],production=None,voice_compilation=None)
    return p


def _evidence(shots,a,b):
    rows=[]
    for shot in shots:
        for lo,hi,kind,text in shot['evidence']:
            if hi<=a or lo>=b:continue
            rows.append(dict(kind=kind,text=text[:220],start=max(a,lo),end=min(b,hi),scene_index=shot['index']))
    return rows


def _issues(early,shots,a,b):
    return [item for shot in shots for item in early.get(shot['scene_id'],[])
            if item['begin']<b and item['end']>a and min(b,item['end'])-max(a,item['begin'])>.05]


def analyze(project,settings=None):
    settings={} if settings is None else settings
    p=_query(project,settings)
    source='srt' if 'srt' in settings else 'timeline'
    timed=not p.get('timing_estimated')
    cues=cut_review._cues(p) if timed else []
    out=dict(revision=p['revision'],mode=source,scope=SCOPE,rows=[],terms=[],counts={},
             available=bool(cues),duration=0,score=None,outside=0)
    if not cues:
        return dict(out,reason='当前字幕时间是估算值，请先校正，或临时读取准确字幕。' if not timed
                    else '先导入有时间码的字幕，或临时读取 SRT。不会按原稿字数推算产品出场时间。')
    if not 0<p.get('fps',0)<=240:raise ValueError('工程帧率异常')
    if len(cues)>20000:raise ValueError('单次判断支持最多 20000 条字幕，请按章节拆分')
    fps=p['fps']
    if p.get('scenes'):
        limit=sum(s['frames'] for s in p['scenes'])/fps
        inside=[dict(c,end=min(c['end'],limit)) for c in cues if c['start']<limit]
        out['outside']=len(cues)-len(inside)
        if not inside:
            return dict(out,available=False,duration=limit,reason='没有落在时间线内的字幕，请核对片长与字幕起点。')
        cues=inside
    cat=_catalog(p);shots=_shots(p,cat)
    finishes=[s['end'] for s in shots];begins=[s['start'] for s in shots]
    used=defaultdict(list)
    for s in shots:
        used[s['asset_id']].append((s['source_in'],s['source_in']+(s['end']-s['start'])*s['speed']))
    terms=_terms(cues,settings)
    early=_early(shots,terms,settings.get('allow',False))
    score=score_plan.plan(p)
    duration=max(c['end'] for c in cues) if not shots else finishes[-1]
    if settings.get('reveal') is not None and settings['reveal']>duration:
        raise ValueError('指定出场时间超出当前片长')
    # Keep weak metadata warnings reviewable but separate from an explicit
    # onscreen label. No inference from scene notes or the asset filename.
    sections=score['sections'];section_ends=[s['end'] for s in sections]
    for term in terms:
        if term['start'] is None:continue
        cue=next((c for c in cues if c['end']>term['start']),None)
        length=(cue['end']-term['start']) if cue and cue['start']<=term['start'] else 1.
        term['reference']=round(min(duration,term['start']+min(.9,length*.5)),6)
    previous=None
    reported=set()
    for i,c in enumerate(cues):
        a,b=c['start'],c['end']
        relevant=shots[bisect_right(finishes,a):bisect_left(begins,b)]
        ev=_evidence(relevant,a,b)
        conflicts=_issues(early,relevant,a,b)
        intent=purpose(c['text'])
        inherited=False
        if (intent==GENERIC and previous and a-previous['end']<=.6 and len(c['normalized'])<=12
                and re.search(r'^(?:再|还|以及|或者|也能|这[里个样]|然后|它|每次|大概|同时|包括)',c['text'])):
            intent=previous['intent'];inherited=True
        if not inherited:previous={'intent':intent,'end':b}
        kind,title,_,anchors,hint,need=intent
        text=c['text']
        scene_text=' '.join(e['text'] for e in ev)
        support=_support(scene_text,kind,anchors)
        shared=_shared(scene_text,tokens(scene_text),tokens(text))
        overlap=sorted(shared)[:5]
        models=MODELS.findall(norm(text))
        specific=_specific(text,kind)
        strong=bool(support or (len(shared)>=2 and kind=='context')) and (not specific or any(contains(scene_text,w) for w in specific))
        if kind=='spec' and not _model_match(scene_text,models):strong=False
        protect=any(x['start']<b and x['end']>a for x in p.get('listening',[]))
        alternatives=[];skipped={}
        # If one scene covers the sentence, prefer footage long enough to fill
        # that entire shot. Otherwise plan only the spoken interval.
        length=(relevant[0]['end']-relevant[0]['start'] if len(relevant)==1 else b-a)
        if not protect and (kind!='context' or conflicts or models):
            start=relevant[0]['start'] if len(relevant)==1 else a
            # Only allow a short natural lead into the spoken introduction
            # itself. An explicit reveal time is always a strict boundary.
            avoid=[] if settings.get('allow') else [
                (t['aliases'],t['start']-start) for t in terms
                if t['start'] is not None and t['start']>start and
                (t['manual'] or t['start']>a or t['start']-start>=.75)]
            alternatives,skipped=_rank(cat,dict(intent=intent,text=text,words=tokens(text),models=models),
                length,fps,avoid,terms,used,{s['asset_id'] for s in relevant})
        if protect:
            state='protected';hint='这一段需要保留原声试听和对应画面，先完整回听。'
        elif conflicts:
            state='early'
        elif not ev:
            state='unknown'
        elif not strong and any('口播' in e['text'] and e['kind']=='素材描述' for e in ev):
            state='context'
        elif kind!='context' and not strong:
            state='check'
        else:state='context' if not strong else 'supported'
        section=bisect_right(section_ends,(a+b)/2)
        lead=max(conflicts,key=lambda e:(e['evidence'] in ('标注','大字','标题'),e['expected']-e['begin'])) if conflicts else None
        if lead is not None:reported.add(id(lead))
        left,right=(max(a,lead['begin']),min(b,lead['end'])) if lead else (a,b)
        out['rows'].append(dict(index=i,caption_index=c['index'],start=a,end=b,text=text,role=kind,title=title,
            inherited=inherited,state=state,action=hint,section=section if section<len(sections) else None,
            expected=lead,issues=conflicts,at=round(right-min(.25,(right-left)*.25),6),
            evidence=ev[:10],support=(support+overlap)[:6],shots=[{k:v for k,v in s.items() if k!='evidence'} for s in relevant[:8]],
            alternatives=alternatives,skipped=skipped,fit_seconds=round(length,6),
            need=need if state in ('check','early','unknown') and not alternatives else ''))
    # An opening montage or an insert between lines may have no corresponding
    # cue. Keep the real subtitle indices and transcript completely untouched.
    out['extra_checks']=[]
    for shot in shots:
        for item in early.get(shot['scene_id'],[]):
            if id(item) in reported:continue
            a,b=item['begin'],item['end']
            at=(a+b)/2
            sec=bisect_right(section_ends,at)
            out['extra_checks'].append(dict(index=-1-len(out['extra_checks']),caption_index=None,
                start=a,end=b,at=at,state='early',role='insert',title='画面出场核对',
                text=f'镜头 {shot["index"]+1} · {item["term"]} 出场线索',
                section=sec if sec<len(sections) else None,expected=item,issues=[item],
                evidence=_evidence([shot],a,b)[:10],shots=[{k:v for k,v in shot.items() if k!='evidence'}],
                action='请确认是否有意预告。回看镜头开头，核对主体实际露出时间。',
                alternatives=[],skipped={},fit_seconds=b-a,need=''))
    states=Counter(row['state'] for row in out['rows'])
    out.update(terms=terms,score=score,duration=duration,counts=dict(states),shot_count=len(shots),
               described=sum(1 for a in cat.values() if a['text'] or a['observations']),
               early_shots=len(early),gaps=sum(bool(r['need']) for r in out['rows']),
               candidates=sum(bool(r['alternatives']) for r in out['rows']))
    return out


def read(pid,settings=None):
    from . import score_mix
    p=core.get_project(pid)
    result=analyze(p,settings)
    result['mix']=score_mix.describe(p,result['score'] or score_plan.plan(p)) if result['mode']=='timeline' else dict(
        available=False,reason='临时字幕只用于查看建议。要调整配乐，请使用工程时间线。')
    if not result['available']:
        result['mix'].update(available=False,reason=result['reason'])
    if core.get_project(pid)['revision']!=p['revision']:raise ValueError('工程已更新，请重新分析')
    return result


def page(pid,offset,limit,term=''):
    result=read(pid,dict(term=term))
    rows=result.pop('rows')
    checks=result.pop('extra_checks',[])
    result['extra_checks']=checks[offset:offset+limit]
    result['extra_total']=len(checks)
    result['extra_next_offset']=offset+limit if offset+limit<len(checks) else None
    stop=offset+limit
    return dict(result,items=rows[offset:stop],total=len(rows),next_offset=stop if stop<len(rows) else None)
