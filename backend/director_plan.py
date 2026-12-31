"""Plan reviewable narrative units. Source observations are scoped to exact intervals.

No agreement with filenames, spoken text or graphic titles counts as visual evidence.
Only explicit, time-limited observations can be offered for picture replacement.
"""
import hashlib
import re

from . import media

_ACTION = r'摆|放|落桌|上桌|插|拔|装|拆|接入|取|换|拿|举|推|拉|按|点|切换|关|开|展示|启动'
_ORDER = rf'(?:依次|逐一|轮流|挨个|按顺序|一个接一个).{{0,6}}(?:{_ACTION})|先(?:把|将)?.{{0,6}}(?:{_ACTION}).{{0,16}}再.{{0,5}}(?:{_ACTION})'
_ACTION_TAG = r'落桌|上桌|接触|摆放|摆上|摆到|放下|放上|放入|放到|插入|拔出|安装|拆下|接入|取出|取下|换上|拿起|拿出|举起|推入|拉出|按下|点击|点开|切换|关闭|打开|开机|启动'
_EXCEPTION = r'反例|(?<!正)负样本|误判|误识别|误报|误触|误计|不算(?:作|是|一次)|不应(?:该)?计入|不计入|只(?:是)?(?:路过|经过)|(?:路过|经过)而已'
_CALIBRATION = r'校准|校正|标定|调(?:整|节).{0,4}阈值'
_NOTICE = r'推送|(?:收到|发来|发送).{0,6}(?:报告|消息|通知)|(?:通知|消息)(?:里|上|中|显示|内容|读数)|接入了飞书|日报|周报|月报'
_READING = r'读数|数值|数字|统计|总计|次数|时长|日期|多少|[零〇一二两三四五六七八九十百千万\d]+\s*(?:次|条|秒|分|时|点|天|日|月|毫升|克|度|%|％|ml|kg)'
_FUTURE = r'希望|最好还能|要是能|要是再|设想|以后(?:要|想|可以|就能)|如果能|或许|能不能|想试试|计划(?:让|做|加入)|将来|打算|还没(?:有)?实现'

RULES = [
    # spoken trigger, category, direction, visible action (a search hint only)
    (_FUTURE,'方案设想',
     '区分设想和已上线结果。检查设备和结论有没有早于原稿揭示。',r'设想|示意|环境|摄像头|饮水机'),
    (_ORDER,'动作顺序',
     '按字幕区间逐项核对主体、动作和完成状态。一个字幕含多个动作时需回放逐个定位，另行听审接触声。',_ACTION_TAG),
    (r'连续.{0,8}(画面|帧|判断|追踪)|一段时间内|持续追踪|逐帧判断', '连续判断',
     '先建立位置，再连续呈现动作、状态变化及反例。静物不能独自解释时间条件。', r'连续|持续|低头|靠近.{0,6}喝水|连续帧'),
    (r'积[攒累].{0,4}样本|训练样本|样本对比|正负样本', '样本对比',
     '让观众看到至少两种状态，区分实测样本和解释性示意。',r'样本|路过|低头|正在喝水|发呆|经过|饮水动作'),
    (_CALIBRATION,'校准过程','对照输入样本、校准过程或结果，辨别实拍与示意。',_CALIBRATION),
    (r'安装|部署|打包成|封装成|镜像|docker compose|workbuddy|安装\s*skill','部署演示',
     '从真实入口到操作或结果。缺录屏则明确标为示意，避开密钥、地址和账户。',r'点击.{0,10}(部署|安装|docker)|启动命令|安装步骤|部署成功|仓库说明'),
    (r'反例|负样本|误判|误报|误识别|识别成|错认|识别错','误判复盘','保留触发误判的具体对象，先指到目标，再让观众看到误判原因。',r'误判|水柱|经过|路过|误识别|反例|负样本'),
    (_NOTICE,'通知结果',
     '保留真实消息、日期和关键数字。避免泄漏联系人、地址等无关信息。',r'通知|推送|消息|报告|日报|周报|月报'),
    (r'点击|点开|打开.{0,8}(网页|面板|软件)|回看|选中|跳转|拖动|日历|ONVIF|添加设备','操作演示',
     '核对操作前的入口、点击动作和操作后状态。放大关键控件，避免字幕遮挡。',r'点开|点击|选择|按钮|回放|回看|界面|菜单|操作|协议|表单'),
    (r'启动[！! ]*$|开箱|开机！|上手！|出发！','动作回应',
     '检查手势或操作、口播重音和动效落点，听审时单独核对声音。',r'手势|抬手|挥手|启动|打开'),
    (r'估算|预估|仅供参考|只能作为参考|不能当成|不代表','估计与边界',
     '展示输入、计算过程和不确定性，不能把估计包装成测量。',r'计算|估计|估算|公式|示意'),
    (r'内存|处理器|DDR[345]|万兆|规格|核心数|功耗','参数展示',
     '产品主体保持稳定。确认型号、数字和单位易读，参数不遮挡产品关键部位。',r'产品|机身|正面|硬盘|接口|设备|参数'),
    (r'对比|区别|相比|反而|前后变化|差异','差异对照','在可比条件下展示双方，保留得出结论的依据。',r'对比|前后|两种|并排'),
    (r'原理|检测模型|识别模型|模型叫|算法|运行逻辑','原理解释','指出对象和动作的关系，必要时用明确标注的原理示意。',r'目标|检测框|动作|定位|识别'),
    (r'再见|关注我|最后总结|下期|到这里','结尾','检查结论、告别和声音收尾是否自然完整。',r'告别|挥手|收尾'),
]
INTRO = ('开场','优先让观众看到主体的自然动作和故事缘由。检查横屏主体大小、逆光及照片停留比例。', r'走向|跑动|追逐|看向|走近|靠近|玩耍|转头|走过')
GENERAL = ('叙事','结合前后两句确认主体、语气、画面关系和节奏，不强求每句都有演示。','')
RULE_INDEX = {x[0]:x for x in [INTRO, GENERAL, *(row[1:] for row in RULES)]}

# A cue is a search interval, never a measured action time or visual observation.
_CHECKS = {
    '动作顺序': ('核对本项主体、动作及结束状态，逐项回放确认顺序', _ACTION_TAG),
    '反例': ('核对排除对象或误触发过程，别用正常结果替代', _EXCEPTION + r'|路过|经过|排除|未触发|未计入|未计数'),
    '校准': ('核对校准步骤或调整前后状态，区分实测与示意', _CALIBRATION),
    '通知结果': ('核对可见消息内容及来源，注意隐私遮挡', r'通知|推送|消息|报告|日报|周报|月报'),
    '通知读数': ('放大核对消息中的日期、数值及单位，读不清则留待确认',
              r'[零〇一二两三四五六七八九十百千万\d]+\s*(?:次|条|秒|分|时|点|天|日|月|毫升|克|度|%|％|ml|kg)|'
              r'\d{1,4}[-/:]\d{1,2}|(?:读数|数字|日期|数值).{0,5}(?:\d|可见|可读|清晰)'),
}


def review_checks(p,section):
    """One prompt per relevant timed cue, even when a brief crosses several shots."""
    first=section.get('first',0)
    cues=p.get('captions',[])[first-1:section['last']] if first else [section]
    for number,cue in enumerate(cues,first):
        lo=max(cue['start'],section['start']); hi=min(cue['end'],section['end'])
        if hi<=lo:continue
        text=cue.get('text','')
        if section['kind']=='方案设想' or re.search(_FUTURE,text):continue
        kinds=[]
        if section['kind']=='动作顺序' or re.search(_ORDER,text):
            kinds.append('动作顺序')
        if re.search(_EXCEPTION,text):kinds.append('反例')
        if re.search(_CALIBRATION,text):kinds.append('校准')
        notice=re.search(_NOTICE,text)
        if notice:kinds.append('通知结果')
        if (notice or section['kind']=='通知结果') and re.search(_READING,text,re.I):
            kinds.append('通知读数')
        for kind in kinds:
            yield dict(kind=kind,caption_number=number or None,start=lo,end=hi,text=text[:120],prompt=_CHECKS[kind][0])


def digest(obj):
    import json
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def classify(text):
    return next((entry[1:] for entry in RULES if re.search(entry[0],text,re.I)),GENERAL)


def clock(p):
    assets={a['id']:a for a in p['assets']}
    cursor=0
    for i,s in enumerate(p['scenes']):
        end=cursor+s['frames']
        if s['asset_id'] not in assets: raise ValueError('镜头引用的素材已不存在，请先链接媒体')
        yield dict(index=i+1,start=cursor,end=end,scene=s,asset=assets[s['asset_id']])
        cursor=end


def groups(p):
    """Subtitle ids are one-based in briefs. Do not split on arbitrary cuts."""
    cues=p.get('captions',[])
    if not cues:
        for shot in clock(p):
            s=shot['scene']; text=s.get('note') or s.get('subtitle') or s.get('title') or ''
            yield shot['start']/p['fps'],shot['end']/p['fps'],text, classify(text),0,0,''
        return
    briefs=p.get('director_briefs',[])
    manual={item['first']:item for item in briefs if 1<=item['first']<=item['last']<=len(cues)}
    i=0
    while i<len(cues):
        head=cues[i]; first=i+1; end=i+1
        brief=manual.get(first)
        if brief:
            end=brief['last']
        else:
            rule=classify(head['text'])
            target=9.5 if i else 12.5
            while end<len(cues) and end+1 not in manual:
                nxt=cues[end]
                if nxt['end']-head['start']>target or nxt['start']-cues[end-1]['end']>.85:break
                nr=classify(nxt['text'])
                if nr!=GENERAL and nr!=rule:
                    if rule!=GENERAL or cues[end-1]['end']-head['start']>=3:break
                    rule=nr
                end+=1
        text=' '.join(x['text'].strip() for x in cues[i:end]).strip()
        rule=classify(text)
        if i==0 and (rule==GENERAL or '我家' in text[:10]):rule=INTRO
        if brief: rule=RULE_INDEX.get(brief.get('kind'),rule)
        yield head['start'],cues[end-1]['end'],text,rule,first,end,(brief or {}).get('title','')
        i=end


def windows(p):
    for start,end,text,rule,first,last,title in groups(p):
        if end<=start:continue
        # Limit requests to at most 14 seconds, even when one caption is unusually long.
        part=0
        while start<end-1e-6:
            stop=min(start+14,end);part+=1
            sid=f'{first}-{last}-{part}' if first else f'f{round(start*p["fps"])}'
            section=dict(id=sid,start=round(start,5),end=round(stop,5),first=first,last=last,
                         title=title or (text[:20] or f'镜头 {sid}'),text=text,kind=rule[0],intent=rule[1])
            section['review_checks']=checks=list(review_checks(p,section))
            if checks:
                # director_inspect forwards intent to the reviewer, including vision models.
                hints='、'.join(f"{c['start']:.2f}–{c['end']:.2f}秒 {c['kind']}" for c in checks[:12])
                section['intent']+=' '+hints+'。仅作定位提示，未取到对应帧时请回放确认。'
            yield section
            start=stop


def bounds(p,section):
    return round(section['start']*p['fps']),round(section['end']*p['fps'])


def overlapping(p,section,shots):
    a,b=bounds(p,section)
    return [x for x in shots if min(b,x['end'])-max(a,x['start'])>0]


def protected(p,s):
    if p.get('production') or p.get('listening') or p.get('suspended_sound_design'):return True
    if any(s.get(k) for k in ('locked','audio_enabled','mosaic','redactions','hero_titles','tracking','labels',
                              'motion','lighting','title','transition_in','transition_out','color_grade','finishing_grade')):return True
    if s['id'] in p.get('visual_protection',{}):return True
    # Only time-aligned, explicitly designated, silent text layers can follow a replacement.
    ids=set(p.get('director_text_layers',[]))
    return any(ov.get('asset_id') not in ids or ov.get('audio_enabled') for ov in s.get('overlays',[]))


def _visible_records(p,x,records):
    s=x['scene'];lo=s.get('source_in',0)
    hi=lo+s['frames']/p['fps']*s.get('speed',1)
    return [r for r in records if r['asset']==s['asset_id'] and r['start']<=lo+.02 and r['end']>=hi-.02]


def visible(p,x,records):
    return [r['observation'] for r in _visible_records(p,x,records)]


def _has_tag(observation,pattern):
    # An annotation that says the action was NOT seen is not a positive tag.
    return any(re.search(pattern,clause,re.I) and not re.search(
        r'未见|未显示|没有|看不清|看不到|不清晰|不确定|无法|模糊|遮挡|缺少|缺失|未拍到|未看到|未出现',clause)
        for clause in re.split(r'[。，；,;\n]',observation))


def _timed_findings(p,section,shots,records):
    """A broad source note cannot locate an action in a particular sub-interval."""
    fps=p['fps']
    checks=section.get('review_checks')
    if checks is None: checks=review_checks(p,section)
    for check in checks:
        kind=check['kind']; pattern=_CHECKS[kind][1]
        indices=[]; match=False; broad=False
        for x in shots:
            lo=max(check['start'],x['start']/fps)
            hi=min(check['end'],x['end']/fps)
            if hi<=lo+1e-5:continue
            indices.append(str(x['index']))
            s=x['scene']
            if kind=='动作顺序' and (x['asset']['kind']=='image' or s.get('director_still')):continue
            speed=s.get('speed',1); entry=s.get('source_in',0)
            a=entry+(lo-x['start']/fps)*speed
            b=entry+(hi-x['start']/fps)*speed
            for r in records:
                if r['asset']!=s['asset_id'] or min(b,r['end'])<=max(a,r['start'])+1e-6:continue
                if not _has_tag(r['observation'],pattern):continue
                if r['start']<a-1e-5 or r['end']>b+1e-5:
                    broad=True
                else:
                    match=True
                    break
            if match:break
        if match:continue
        span=f"{check['start']:.2f}–{check['end']:.2f} 秒"
        location='第 '+'、'.join(indices)+' 镜' if indices else '未覆盖镜头'
        reason='标注跨出该区间，无法单独定位' if broad else '缺少对应分时标注'
        yield f"{span} · {location} · {kind}{reason}。{check['prompt']}。"


def changes(p,section,shots,records):
    """Local flags are review leads. Match visible intervals, not the caption itself."""
    kind=section['kind']; words=RULE_INDEX[kind][2]
    a,b=bounds(p,section)
    findings=[];missing=[]
    if not shots:return ['当前区间没有时间线画面。'],[]
    # Missing evidence prompts another look. It must not trigger automatic recuts.
    findings.extend(_timed_findings(p,section,shots,records))
    if kind==INTRO[0]:
        still=[x for x in shots if x['asset']['kind']=='image' or x['scene'].get('director_still')]
        span=sum(min(b,x['end'])-max(a,x['start']) for x in still)
        if span>.5*(b-a) and b-a>=p['fps']*3:
            findings.append(f'开场照片占时约 {span/max(1,b-a):.0%}，请比较有动作的开场。')
            missing=still[:1]
    elif kind in ('连续判断','样本对比','部署演示','操作演示','通知结果','误判复盘','动作回应','原理解释','差异对照'):
        texts=[' '.join(visible(p,x,records)) for x in shots]
        hits=[_has_tag(t,words) for t in texts]
        if kind in ('连续判断','样本对比','部署演示'):
            caps=p.get('captions',[])[section['first']-1:section['last']] if section['first'] else []
            lead_missing=[]
            for x,t,hit in zip(shots,texts,hits):
                relevant=any(classify(c['text'])[0]==kind and min(x['end'],round(c['end']*p['fps']))-
                             max(x['start'],round(c['start']*p['fps']))>=max(1,p['fps']*.4) for c in caps)
                if kind=='连续判断' and any(re.search('靠近|接近|走向',c['text']) and
                     min(x['end'],round(c['end']*p['fps']))-max(x['start'],round(c['start']*p['fps']))>=p['fps']*.4 for c in caps):
                    relevant=True
                    if t and not re.search('靠近|接近|探头|凑近|走向',t):lead_missing.append(x)
                    continue
                if (relevant or not caps) and t and not hit:missing.append(x)
            # Choose the action first so a second pass can join its lead-in exactly.
            missing.extend(lead_missing)
        if missing:
            findings.append('现有画面标注未体现'+kind+'。核对镜头 '+ '、'.join(str(x['index']) for x in missing)+'，检查是否缺少过程或对照。')
        elif not any(hits):
            findings.append('没有可靠的分时画面标注可以确认'+kind+'，请看片核实。')
        elif kind in ('样本对比','差异对照'):
            states={r['state'].strip() for x in shots for r in _visible_records(p,x,records)
                    if r.get('state','').strip() and _has_tag(r['observation'],words)}
            if len(states)<2:findings.append('未找到两种明确区分的状态标注，请检查对照画面。')
    for x,y in zip(shots,shots[1:]):
        s=x['scene']; t=y['scene']
        if x['asset']['kind']!='image' and s['asset_id']==t['asset_id'] and s.get('source_in',0)+s['frames']/p['fps']*s.get('speed',1)>t.get('source_in',0)+.12:
            findings.append('同一素材存在回跳，核对重复动作。');break
    return findings,missing


def usable(p,x,section):
    a,b=bounds(p,section)
    # Cues often start inside the first scene. Never expand beyond the reviewed span
    # except for a lead-in of at most four frames preceding the very first word.
    return (not protected(p,x['scene']) and x['start']>=a-(4 if x['start']==0 else 0)
            and x['end']<=b+1 and x['scene']['frames']>=6)


def options(p,section,shots,records,missing,request_revision=False):
    if section['round']>=2:return []
    word=RULE_INDEX[section['kind']][2]
    if not word:return []
    focus=[x for x in missing if usable(p,x,section)]
    if not focus and request_revision:
        focus=[x for x in shots if usable(p,x,section)]
    if not focus:return []
    target=focus[0];s=target['scene'];n=s['frames'];fps=p['fps']
    assets={a['id']:a for a in p['assets']}
    blocked={x['asset']['id'] for x in shots}
    private={t['asset_id'] for t in p['scenes'] if t.get('mosaic') or t.get('redactions') or t['id'] in p.get('visual_protection',{})}
    # When the next shot already depicts the action, a verified lead-in
    # ending at its exact source frame is preferable to another camera.
    next_shot=next((x['scene'] for x in shots if x['start']==target['end']),None)
    lead=section['kind']=='连续判断' and any(re.search('靠近|接近|走向',c['text']) and
         min(target['end'],round(c['end']*fps))-max(target['start'],round(c['start']*fps))>=fps*.4
         for c in p.get('captions',[]))
    if lead:word=r'靠近|接近|探头|凑近|走向'
    eligible=[]
    for r in records:
        a=assets.get(r['asset'])
        if not a or a['kind']!='video' or a.get('excluded') or a['id'] in private:continue
        if not r.get('reusable') or not _has_tag(r['observation'],word):continue
        if a.get('log_profile') not in (None,'','none','standard','rec709','unknown') and not a.get('lut'):continue
        if r['end']<=r['start']:continue
        if a['id'] in blocked:
            if not (lead and next_shot and a['id']==next_shot['asset_id'] and a['id']!=s['asset_id']
                    and next_shot.get('speed',1)==1 and not protected(p,next_shot)):continue
            end=next_shot.get('source_in',0)
            if r['start']>end-n/fps+1e-6 or r['end']<end-1e-6:continue
            r=dict(r,start=end-n/fps,end=end,joins_next=True)
        eligible.append(r)
    eligible.sort(key=lambda r:not r.get('joins_next'))
    # Find a continuous free range inside the observed interval. A later
    # explanation may use the same take, but should not replay the exact action.
    occupied={}
    for shot in p['scenes']:
        at=shot.get('source_in',0.)
        occupied.setdefault(shot['asset_id'],[]).append((at,at+shot['frames']*shot.get('speed',1)/fps))
    def portion(r,length):
        lo=r['start'];span=length/fps
        for start,end in sorted(occupied.get(r['asset'],[])):
            if start>=lo+span-1e-6:break
            lo=max(lo,end)
        if lo+span>r['end']+1e-5 or media.available_video_frames(assets[r['asset']],lo,fps)<length:
            if r.get('joins_next'):return None
            # Explicitly reusable timeline annotations may have no unused frames.
            if r['end']-r['start']<span-1e-5 or media.available_video_frames(assets[r['asset']],r['start'],fps)<length:return None
            return dict(r,repeat=True)
        return dict(r,start=lo)
    variants=[];pairs=section['kind'] in ('样本对比','差异对照')
    for r in eligible:
        if pairs:
            left=n//2
            if left<round(.65*fps) or p.get('auto_sfx') and p.get('audio_mode')!='mixed':continue
            first=portion(r,left)
            if not first:continue
            for other in eligible:
                if r['asset']==other['asset']:continue
                second=portion(other,n-left)
                if not second:continue
                if not r.get('state') or not other.get('state') or r['state']==other['state']:continue
                if other['state']<r['state']:continue
                variants.append([(first,left),(second,n-left)])
                if len(variants)>=3:break
        elif part:=portion(r,n):variants.append([(part,n)])
        if len(variants)>=3:break
    result=[]
    variants.sort(key=lambda v:sum(int(r.get('repeat',False)) for r,_ in v))
    for variant in variants[:3]:
        warning=' 候选含已用画面，请比较重复动作。' if any(r.get('repeat') for r,_ in variant) else ''
        parts=[dict(asset=x['asset'],source_in=x['start'],frames=length,observation=x['observation']) for x,length in variant]
        spec=dict(scene_id=s['id'],parts=parts)
        result.append(dict(id=digest(spec)[:16],title=' → '.join(x['observation'][:22] for x,_ in variant),
                           reason=f'替换第 {target["index"]} 镜，共 {n} 帧。保留原声、字幕和时长。'+warning,**spec))
    return result
