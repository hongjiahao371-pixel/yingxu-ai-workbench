"""Bind optional annotations to the chosen picture, using half-open frame ranges.

For another subject supply label_bindings at config or unit level.  Exact text
keys map to roles (all visible), any (alternatives), opposes (contradictions),
range (segment frames) and tracked (a tutorial_region role). No text is written.
"""
from copy import deepcopy
from math import ceil, isfinite
import re

from . import tutorial_region
from .auto_director import spans
from .guard45 import subjects
from .semantic_recheck import confirmed
from .revision_review import clean


def _rule(cfg, unit, text):
    for scope in (unit, cfg):
        custom = scope.get('label_bindings', {})
        if text in custom:
            rule = custom[text]
            if not isinstance(rule, dict):
                raise ValueError('图注绑定需填写规则对象')
            for key in ('roles', 'any', 'opposes'):
                values = rule.get(key, ())
                if not isinstance(values, (list,tuple)) or not all(
                        isinstance(x,str) and x.strip() for x in values):
                    raise ValueError('图注绑定的角色应为字符串列表')
            if not (rule.get('roles') or rule.get('any') or rule.get('tracked')):
                raise ValueError('图注绑定缺少要核对的主体')
            if 'tracked' in rule and not isinstance(rule['tracked'], str):
                raise ValueError('图注绑定缺少轨迹角色')
            return rule
    together = subjects(unit, text)
    if together is not None:
        return dict(roles=sorted(together), joint=True) if together else None
    s = re.sub(r'[\s·:：]', '', text)
    if re.fullmatch(r'(?:调整)?(?:观察角度|拍摄角度|拍摄机位|摄像头角度|机位角度|摄像头机位)(?:示意)?',s):
        return dict(roles=['camera'], opposes=['drinking','contrast','sample'])
    if re.fullmatch(r'(?:正反(?:例|样本)|正负样本)(?:对照|示意|示例)?', s):
        return dict(pair=True, opposes=['camera','equipment','installation'])
    if re.fullmatch(r'(?:标出|圈出|标记)?水面(?:范围|区域)(?:标注|示意|示例)?', s):
        return dict(roles=['surface'],tracked='surface')
    if re.fullmatch(r'(?:对照|反例)?(?:未|非|没在|未持续|没有)(?:饮水|喝水)(?:示例|样本|示意)?|(?:对照|反例|负)样本(?:示意|示例)?',s):
        return dict(roles=['contrast'],opposes=['drinking','installation'])
    if re.fullmatch(r'(?:正例)?(?:持续低头|连续低头|(?:持续)?(?:饮水|喝水))(?:样本)?(?:示意|示例)?|正样本',s):
        return dict(roles=['drinking'],opposes=['contrast','idle','walking','installation'])
    if re.fullmatch(r'(?:起身离开|转身离开|离开水碗|走开)(?:示例|样本)?',s):
        return dict(roles=['leaving'],opposes=['drinking','idle','sitting'],moving=True)
    if re.fullmatch(r'(?:路过|走过|经过水碗)(?:示例|样本|示意)?',s):
        return dict(any=['passing','walking'],opposes=['drinking','idle','sitting'],moving=True)
    # An author's explicit hint has a window and a set of permissible roles.
    hints=[h for h in unit.get('tutorial_hints',()) if h['text']==text and h.get('roles')]
    if len(hints)==1:
        h=hints[0]
        return dict(any=h['roles'],range=[h['start'],h['end']])


def _project(cfg, take, role, moving=False):
    left,right,shot=take
    key,t,_,speed,motion,transition=shot
    src=cfg['assets'][key]
    if role not in src.get('roles',()) or src.get('excluded') or src.get('reading'):
        return
    bounds=src.get('role_bounds',{}).get(role)
    if moving and (src.get('still') or not bounds):
        return
    if src.get('still'):
        return (left,right) if not bounds else None
    if transition!='cut':
        left+=6
    for pair in ((src.get('start',0),src.get('end')),src.get('subject_range'),bounds):
        if not pair:
            continue
        a,b=pair
        def frame(value):
            return take[0]+ceil((value-t)*cfg['fps']/speed-1e-7)
        if a is not None and isfinite(a):
            left=max(left,frame(a))
        if b is not None and isfinite(b):
            right=min(right,frame(b))
    return (left,right) if left<right else None


def _tracks(cfg,u,seg,src,role,a,b):
    """Use the renderer's projection, including clipping, cuts and track gaps."""
    track=src.get('tracked_region')
    if not track or track.get('role')!=role:
        return
    start=None
    for f in range(a,b):
        ok=tutorial_region.cue(cfg,u,seg,f)
        if start is None and ok:
            start=f
        if start is not None and not ok:
            yield start,f
            start=None
    if start is not None:
        yield start,b


def _windows(cfg,u,seg,takes,rule):
    """Yield (left,right,split). Only an explicit pair can bridge a cut."""
    if rule.get('pair'):
        for p,q in zip(takes,takes[1:]):
            for a,b in [('contrast','drinking'),('drinking','contrast')]:
                first,second=_project(cfg,p,a),_project(cfg,q,b)
                if first and second and first[1]==second[0]:
                    yield first[0],second[1],first[1]
        return
    for take in takes:
        src=cfg['assets'][take[2][0]]
        if rule.get('joint') and tuple(take[2][4:])!=('still','cut'):
            continue
        lo,hi=rule.get('range',take[:2])
        required=set(rule.get('roles',()))
        if rule.get('tracked'):
            required.add(rule['tracked'])
        for alt in rule.get('any') or [None]:
            roles=required|({alt} if alt else set())
            bounds=[_project(cfg,take,r,rule.get('moving')) for r in roles]
            if not all(bounds):
                continue
            a=max(lo,max(w[0] for w in bounds))
            b=min(hi,min(w[1] for w in bounds))
            if b<=a:
                continue
            if rule.get('tracked'):
                for x,y in _tracks(cfg,u,seg,src,rule['tracked'],a,b):
                    yield x,y,None
            else:
                yield a,b,None


def _check(cfg,u,seg,takes,rule,item):
    a,b,*_=item
    floor=max(1,round(cfg['fps']*max(.9,.2+.14*len(clean(item[4])))))
    half=max(1,round(.35*cfg['fps']))
    windows=sorted(set(_windows(cfg,u,seg,takes,rule)))
    if any(l<=a and b<=r and (split is None or a+half<=split<=b-half)
           for l,r,split in windows):
        if b-a<floor:
            return 'unknown','可读时长不足',[]
        return 'supported','两类样本均可见' if rule.get('pair') else (
            '对应范围可投影，导出后仍需核对轮廓' if rule.get('tracked') else '同镜时段支持图注'),[]
    cause=None
    wanted=set(rule.get('roles',()))|set(rule.get('any',()))
    if rule.get('tracked'):
        cause='所指范围在本时段没有连续可绘的轨迹'
    if 'range' in rule and (a<rule['range'][0] or b>rule['range'][1]):
        cause='超出作者指定时段'
    for take in takes:
        l,r,shot=take
        if l>=b or r<=a:
            continue
        src=cfg['assets'][shot[0]]
        roles=set(src.get('roles', ()))
        if src.get('reading') or src.get('excluded'):
            continue
        for role in rule.get('opposes',()):
            interval=_project(cfg,take,role)
            if interval and max(a,interval[0])<min(b,interval[1]):
                cause='主体或动作与图注相反'
        if rule.get('joint') and roles & wanted and roles-wanted and not wanted.issubset(roles):
            if windows:
                cause='仅部分主体有标注，另有完整同框时段'
        if rule.get('pair') and roles & {'drinking','contrast'} and windows:
            cause='当前时段未同时交代正反两类样本'
        # A declared time bound can disprove an early/late assertion. Merely
        # lacking an action tag cannot, even when another shot supports it.
        if (not rule.get('any') or len(wanted & roles)==1) and not src.get('still'):
            for role in wanted & roles & set(src.get('role_bounds',{})):
                active=_project(cfg,take,role)
                if not active or active[0]>max(a,l) or active[1]<min(b,r):
                    cause='图注超出已标注的主体或动作时间'
    if not cause:
        return 'unknown','素材标注不足或画面未能完整验证',[]
    # Preserve the original duration if possible. A paired explanation needs
    # legible time on *both* sides of the cut.
    choices=[]
    for x,y,split in windows:
        length=min(b-a,y-x)
        if length<floor:
            continue
        if split is not None:
            if min(split-x,y-split)<half or length<2*half:
                continue
            start=min(max(x,split-length//2),y-length)
        else:
            start=min(max(x,a),y-length)
        choices.append([start,start+length,*item[2:]])
    return 'conflict',cause,choices


def _run(cfg,u,seg,fix):
    out=deepcopy(seg)
    logs=[]
    if not seg.get('labels'):
        return out,logs
    takes=list(spans(seg['shots']))
    fixed=any(s.get('locked') or s.get('preserve_labels') for s in (cfg,u,seg))
    pending=[]
    for i,item in enumerate(seg['labels']):
        a,b,place,style,text=item
        if style not in ('note','tag'):
            continue
        rule=_rule(cfg,u,text)
        if not rule:
            continue
        state,detail,options=_check(cfg,u,seg,takes,rule,item)
        rec=dict(frame=a,text=f'「{text}」{detail}',kind='语义绑定',label=text,
                 action='keep' if state=='supported' else 'review',state=state)
        logs.append(rec)
        if state!='conflict' or not fix:
            continue
        if (fixed or confirmed(item,cfg,u,seg) or
            any(clean(e[3]) in clean(text) for e in u.get('events',())) or
            any(cfg['assets'][x[0]].get('locked') for l,r,x in takes if l<b and a<r)):
            rec['text']+='，受保护，保留复核'
            continue
        pending.append((i,rec,options))
        out['labels'][i]=None
    # Free all proven mismatches together before testing destinations. This
    # permits swapping interchanged roles without treating them as occupied.
    for i,rec,options in pending:
        choices=[]
        for item in options:
            a,b=item[:2]
            if any(x is not None and x[0]<b and a<x[1] for x in out['labels']):
                continue
            if any(cfg['assets'][x[0]].get('locked') for l,r,x in takes if l<b and a<r):
                continue
            if item not in choices:
                choices.append(item)
        if len(choices)==1:
            item=choices[0]
            # A single pointer cannot designate subjects on opposite sides of a cut.
            # Keep the caption, use a non-pointing tag for a moved comparison.
            if (item[3]=='note' and _rule(cfg,u,item[4]).get('pair') and
                    any(item[0]<l<item[1] for l,r,x in takes)):
                item=[*item[:3],'tag',item[4]]
                rec['text']+='，跨镜对照改用无指向角标'
            out['labels'][i]=item
            rec.update(action='move',frame=item[0],state='supported',previous='conflict',
                       text=rec['text']+f'，由第 {seg["labels"][i][0]} 帧移至第 {item[0]}–{item[1]-1} 帧')
        else:
            rec.update(action='remove',text=rec['text']+'，无唯一且足够长的空位，撤下可选图注')
    if pending:
        out['labels']=sorted((x for x in out['labels'] if x is not None),key=lambda x:x[0])
    return out,logs


def inspect(cfg,u,seg):
    """Check final binding without altering any labels."""
    return _run(cfg,u,seg,False)[1]


def apply(cfg,u,seg):
    """Modify only unprotected, provably incorrect optional annotations."""
    return _run(cfg,u,seg,True)


def prefer_tracked(cfg,u,seg,others):
    """Try a verified, unused take before dropping a missing outline claim."""
    from . import narrative_selection as ns, source_schedule as sc, source_reuse, supply45
    out,logs=deepcopy(seg),[]
    if supply45.blocked(cfg,u,seg) or u.get('preserve_labels') or not u.get('alternates'):
        return out,logs
    used=[source_reuse._source(cfg,x) for other in others for x in other['shots']]
    for item in out.get('labels',()):
        rule=_rule(cfg,u,item[4])
        if not rule or not rule.get('tracked') or item[3] not in ('note','tag'):
            continue
        takes=list(spans(out['shots']))
        if _check(cfg,u,out,takes,rule,item)[0]!='conflict':
            continue
        for index,(l,r,old) in enumerate(takes):
            if not l<=item[0]<item[1]<=r or old[5]!='cut':
                continue
            if not sc._movable(cfg,u,out,old[0]) or supply45.blocked(cfg['assets'][old[0]]):
                continue
            if any(x is not item and x[0]<r and l<x[1] for x in out['labels']):
                continue
            occupied=used+[source_reuse._source(cfg,x) for j,x in enumerate(out['shots']) if j!=index]
            goals=[g for k in ('needs','beats') for g in u.get(k,()) if
                   old[0] in g['assets'] and g['range'][0]<r and g['range'][1]>l]
            sounds=[u.get('sound_roles',{}).get(fx,()) for f,fx in out.get('fx',()) if l<=f<r]
            options=[]
            for key in u['alternates']:
                src=cfg['assets'][key]
                if (not sc._movable(cfg,u,out,key) or supply45.blocked(src) or src.get('still')
                    or src.get('reading') or src.get('excluded') or
                    (src.get('tracked_region') or {}).get('role')!=rule['tracked']
                    or any(key not in g['assets'] for g in goals)
                    or any(not set(group).intersection(src.get('roles',())) for group in sounds)):
                    continue
                low,high=sc._bounds(src,goals,key,[rule['tracked']])
                duration=(r-l)/cfg['fps']
                for w in src.get('windows',()):
                    start=max(low,w['start'])
                    end=start+duration
                    if end>min(high,w['end'])+1e-7 or w.get('quality',0)<70:
                        continue
                    if any(a<end and start<b for flag in ('soft','unsafe','dark','overexposed','clipped','underexposed')
                           for a,b in src.get('visual',{}).get(flag,())):
                        continue
                    shot=[key,start,r-l,1,'still','cut']
                    if any(supply45.collision(source_reuse._source(cfg,shot),other) for other in occupied):
                        continue
                    options.append((-w['quality'],shot))
            for _,shot in sorted(options)[:12]:
                trial=deepcopy(out)
                trial['shots'][index]=shot
                if _check(cfg,u,trial,list(spans(trial['shots'])),rule,item)[0]!='supported':
                    continue
                if not ns.acceptable(cfg,u,out,trial):
                    continue
                if any(before['direct']>after['direct'] for before,after in zip(
                        ns.relevance(cfg,u,out)['cues'],ns.relevance(cfg,u,trial)['cues'])):
                    continue
                if any(x['state']=='supported' and y['state']!='supported' for x,y in zip(
                        inspect(cfg,u,out),inspect(cfg,u,trial),strict=True)):
                    continue
                out['shots'][index]=shot
                logs.append(dict(frame=l,kind='语义绑定',label=item[4],action='move',state='supported',
                                 previous='conflict',text=f'「{item[4]}」从 {old[0]} 换用 {shot[0]} 第 {shot[1]:.2f} 秒起的连续轨迹，保留剪点与声音'))
                break
    return out,logs
