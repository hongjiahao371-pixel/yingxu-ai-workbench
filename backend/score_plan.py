"""Offline cue sheet suggestions. No audio decoding, mixing or project writes."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
import math
import re

# A change of musical arrangement need not be a change of track. The numbers
# describe activity in the backing arrangement, never playback gain or BPM.
_IDEAS = {
    'intro': ('开场引入', 54, '先留第一句话，句尾再轻轻带入节拍。'),
    'problem': ('提出问题', 32, '收掉鼓点，保留稀疏低音，让问题说完整。'),
    'aside': ('反差与停顿', 22, '在包袱落下前抽掉节拍，等说完再接回。'),
    'idea': ('转入方案', 60, '接回短促节拍，换一层音色提示思路变化。'),
    'spec': ('参数说明', 34, '减少旋律起伏，型号和数字之间不加重拍。'),
    'explain': ('原理拆解', 38, '用均匀的轻节拍托住讲解，术语处让出人声。'),
    'build': ('操作演示', 63, '让第一个操作带入律动，后续步骤沿用同一速度。'),
    'problem_run': ('遇到阻碍', 27, '在转折句前收掉低频，先听清问题再恢复节奏。'),
    'proof': ('展示结果', 71, '结果出现时铺开和声，关键数据说完再加鼓点。'),
    'caution': ('限制与提醒', 12, '淡出主旋律，关键提醒处可只留口播。'),
    'next': ('后续计划', 48, '回到开场的音色，让接下来的想法自然接上。'),
    'outro': ('结尾收束', 30, '逐步撤掉鼓点，在最后一句落完后淡出。'),
    'body': ('继续讲述', 42, '延续上一段的音色，等口播转折再换编排。'),
    'break': ('画面留白', 28, '先核对现场声和画面，保留需要听清的动作声。'),
    'listen': ('原声试听', 0, '将背景音乐让开，完整保留试听原声。'),
}
_RULES = [(key, re.compile(pattern, re.I)) for key, pattern in [
    ('outro', r'下期.{0,6}见|本期.{0,8}(?:全部内容|到这里)|感谢(?:大家)?(?:收看|观看)|今天就(?:先)?到这里|再见[！!。~～]*$'),
    ('caution', r'注意(?:事项|安全|的是)|务必|切勿|安全提醒|免责声明|遗憾的是|需要提醒|仅供参考|只能作为参考|不能(?:代替|替代|当成)|请勿|有风险'),
    ('next', r'以后.{0,5}还想|后面.{0,5}想试|接下来.{0,8}(?:计划|还想)|下一期|另外.{0,5}还想|还想再'),
    ('problem_run', r'现实.{0,4}(?:残酷|骨感)|试了.{0,12}(?:贵|不行|失败|问题)|结果.{0,10}(?:又|发现|翻看|失败|不对|却)|出错|翻车|误[判识报]|顶不住|超预算|不靠谱|太[贵慢难]了|没想到'),
    ('aside', r'搞笑的是|有趣的是|万万没想到|好家伙|猜怎么着|反转来了|开个玩笑'),
    ('problem', r'经历了|担心|(?:有|出|新|个|遇到|的)问题|问题.{0,5}(?:来|是)|最头疼|困扰|怎么办|为什么|怎么回事'),
    ('idea', r'琢磨|灵机一动|换.{0,5}(?:思路|方案|方法)|改变.{0,5}(?:策略|方案)|于是.{0,8}(?:调整|决定|想到)|(?:有|想到).{0,2}办法|想到一个|解决方案|不就是|最后改成'),
    ('proof', r'实测|测试结果|实际效果|来看.{0,4}(?:效果|结果|表现)|对比.{0,3}(?:一下|结果)|跑分|稳定下来|终于|就能看到|一起来看|成功了'),
    ('build', r'接下来.{0,8}(?:怎么|实操|动手|演示)|开始动手|第一步|首先.{0,6}(?:打开|点击|进入|连接)|搭建|打包|部署|封装|具体操作|操作流程|启动[!！]'),
    ('explain', r'原理|理解成|简单来说|所谓|也就是说|它负责|工作方式|用到的|具体来说|简单理解|简单解释|为了提高|标准是'),
    ('spec', r'配置方面|规格|参数|搭载|处理器|显存|内存|核心数|型号|分辨率|[0-9]\s*(?:gb|tb|ghz|mhz|hz|mah|kw|g\b|瓦|毫安|帧)|(?:[a-z]{2,}\s*\d{3,})'),
]]
_UNITS = re.compile(r'[a-zA-Z]+|[0-9]+(?:\.[0-9]+)?|[^\W_a-zA-Z0-9]')


def _number(value):
    return type(value) in (int,float) and math.isfinite(value) and 0 <= value < 1e9


def _timed(rows, words):
    result, seen = [], set()
    for r in rows or ():
        if not isinstance(r,dict):
            continue
        a,b = r.get('start'),r.get('end')
        if not (_number(a) and _number(b) and a<b):
            continue
        text = r.get('text') if words else ''
        if words and (not isinstance(text,str) or not _UNITS.search(text)):
            continue
        key = (a,b,text)
        if key not in seen:
            seen.add(key)
            result.append(key)
    return sorted(result,key=lambda c:c[0])


def _coverage(project, has_timeline):
    if project.get('audio_mode')=='mixed':
        return 'embedded_mix_unverified','混合音轨，无法单独核对配乐',None
    if not has_timeline:
        return 'no_timeline','尚无可核对的剪辑时间线',None
    from . import sound_coverage
    try:
        info = sound_coverage.report(project)
    except (KeyError,TypeError,ValueError,AttributeError,OSError,OverflowError):
        return 'unknown','现有配乐编排信息不完整',None
    state = info['state']
    label = {'planned':'已编排配乐','not_selected':'尚未选配乐','intentionally_none':'已指定不配乐',
             'stale':'已有声音方案待更新','suspended':'声音方案已暂存',
             'missing_source':'配乐文件不可用'}.get(state,'配乐状态待核对')
    known=state in ('planned','not_selected') and info['coverage_ratio'] is not None
    return state,label,info['covered_windows'] if known else None


def _role(text):
    for k,pat in _RULES:
        match=pat.search(text)
        if match:
            return k,match[0]
    return None,''


def _intervals(cues,start,end):
    """Group neighboring cues into phrases. Never cut inside overlapping text."""
    if not cues:
        yield start,end,'break',[]
        return
    pos=start
    kind='intro' if start==0 else 'body'
    group=[]
    edge=start
    for a,b,text,weight in cues:
        role,_=_role(text)
        gap=a-edge
        age=a-pos
        if gap>=4:
            if group:
                yield pos,edge,kind,group
            yield edge,a,'break',[]
            pos,kind,group=a,'body',[]
        elif group and gap>=0:
            # Sparse pauses give us a place to thin the arrangement even in
            # an unstructured monologue. Don't switch on every "but" or "and".
            salient = role and role!=kind and (age>=6 or role in ('caution','outro') and age>=3)
            if kind=='caution' and role not in ('outro','next','build'):
                salient=False
            pause = gap>=1.1 and age>=10
            long_run = age>=29 and end-a>=6 and (gap>=.25 or age>=37)
            if salient or pause or long_run:
                yield pos,a,kind,group
                pos,kind,group=a,'body',[]
        if not group and role:
            kind=role
        group.append((a,b,text,weight))
        edge=max(edge,b)
    if end-edge>=4:
        yield pos,edge,kind,group
        yield edge,end,'break',[]
    else:
        yield pos,end,kind,group


def _blocks(cues, listening, duration):
    """Override any subtitle role where the user reserved original sound."""
    pos=0.
    cursor=0
    for lo,hi in [*listening,(duration,duration)]:
        if lo>pos:
            subset=[]
            while cursor<len(cues) and cues[cursor][1]<=pos:
                cursor+=1
            j=cursor
            while j<len(cues) and cues[j][0]<lo:
                a,b,text=cues[j]
                if b>pos:
                    first,last=max(a,pos),min(b,lo)
                    subset.append((first,last,text,(last-first)/(b-a)))
                j+=1
            yield from _intervals(subset,pos,lo)
        if hi>lo:
            yield lo,hi,'listen',[]
        pos=hi


def plan(project):
    """Suggest arrangement changes using caption timing and timeline shots."""
    cues = _timed(project.get('captions'),True)
    windows = _timed(project.get('listening'),False)
    fps=project.get('fps')
    scenes=project.get('scenes') or []
    boundaries=[]
    if _number(fps) and 1<=fps<=1000 and all(isinstance(s,dict) and type(s.get('frames')) is int
                                      and s['frames']>0 for s in scenes):
        frames=0
        for scene in scenes:
            frames+=scene['frames']
            boundaries.append(frames/fps)
    duration = boundaries[-1] if boundaries else max([0.,*(b for _,b,_ in cues+windows)])
    listening=[]
    for a,b,_ in windows:
        if a>=duration:
            continue
        if listening and a<=listening[-1][1]:
            listening[-1]=(listening[-1][0],min(duration,max(b,listening[-1][1])))
        else:
            listening.append((a,min(b,duration)))
    state,label,coverage=_coverage(project,bool(boundaries))
    scope=('依据字幕措辞、字幕间隔和镜头时长建议编曲强弱。强度 0–100 表示相对建议。'
           '字速为每秒字幕字数，英文词和连续数字各按一字估算。未测量实际响度。'
           '配乐覆盖仅指工程编排。')
    if not boundaries:
        scope+='未读取到完整镜头时间线，段落时长按现有时间标记估算。'
    if not any(a<duration for a,_,_ in cues):
        scope+='没有有效的定时字幕，无法判断口播内容，请先导入字幕。'
        cues=[]
    sections=[]
    out=dict(sections=sections,duration=duration,coverage_state=state,coverage_label=label,scope=scope)
    if not duration or not (cues or listening):
        return out
    wi=0
    for a,b,kind,group in _blocks(cues,listening,duration):
        span=b-a
        cuts=bisect_left(boundaries,b)-bisect_right(boundaries,a)+1 if boundaries else 0
        density=round(sum(len(_UNITS.findall(c[2]))*c[3] for c in group)/max(.001,span),1)
        title,energy,action=_IDEAS[kind]
        parts=[]
        if kind=='listen':
            parts.append('工程已标注试听区间')
        elif not group:
            parts.append('此处没有定时字幕，需回听原声')
        else:
            _,keyword=_role(group[0][2])
            if keyword:
                parts.append(f'字幕出现“{keyword}”')
            parts.append(f'字幕约 {density:g} 字/秒')
            if density>=5.5:
                energy-=9
                parts.append('信息较密，减少伴奏层次')
            elif density<3:
                energy+=4
            if cuts:
                parts.append(f'{cuts} 个镜头')
                if (cuts-1)/span>=.7:
                    parts.append('切换频繁，避免逐镜加重拍')
                    energy-=8
                elif (cuts-1)/span>=.38:
                    energy+=4
            if kind=='body':
                if b-a>=20:
                    action='保留稳定节奏，长段讲述中用音色变化分层。'
                elif a>0:
                    action='从这句话轻轻接回铺底，先听清句首。'
        pct=None
        if coverage is not None:
            while wi<len(coverage) and coverage[wi]['end']<=a:
                wi+=1
            j=wi
            amount=0.
            while j<len(coverage) and coverage[j]['start']<b:
                r=coverage[j]
                amount+=min(b,r['end'])-max(a,r['start'])
                j+=1
            pct=min(100,round(amount/span*100))
        if state=='intentionally_none' and kind!='listen':
            action='按已选方案保留原声，不加背景音乐。'
            energy=0
        sections.append(dict(start=a,end=b,kind=kind,title=title,energy=max(0,min(100,energy)),
                             action=action,reason='，'.join(parts)+'。',cue=group[0][2] if group else '',
                             anchor=group[0][0] if group else None,density=density,cuts=cuts,music_pct=pct))
    return out
