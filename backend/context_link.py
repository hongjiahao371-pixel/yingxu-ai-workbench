"""Reconcile optional labels and sound with a recut. Intervals are half open."""
from copy import deepcopy
import re

from .auto_director import spans
from .edit_craft import merge, finite
from .revision_review import clean


_TURN = re.compile('回头|扭头|转头|回眸')
_PASS = re.compile('路过|经过水碗|走过|走开|离开水碗|转身离开')
_DRINK = r'(?:喝(?:了|上|着|过)?(?:一口|几口|两口)?水?|饮水(?!机|量|信息|报告|识别|记录|状态|数据|频次)|舔水)'
_NEG = re.compile(r'(?:并非|不是|没有|没|未|无|不|非|别)(?:在|有|算|持续|连续|真正|真的|实际|发生|正在|开始|成|再|算作|算是|算成|属于|有效)*' + _DRINK +
                  r'|(?:喝水|饮水)(?:[：:]?(?:否|未检出|未发生|未识别|失败|误判|×|✗|❌))|(?:别|不能|不要).{0,9}算成喝水')


def claim(text: str) -> set[str]:
    """Alternative supporting roles for concrete assertions."""
    s = re.sub(r'\s+', '', text)
    if _TURN.search(s) and not re.search(r'(?:没|未|不)有?(?:回头|转头|扭头)', s):
        return {'portrait'}
    if (_PASS.search(s) or _NEG.search(s) or re.search('反例|发呆|负样本|只是坐着', s)
            or re.search('没(?:有)?在喝|(?:喝水|饮水)[？?：:](?:没有|未见|不是|不算)|(?:未|没)检测到(?:喝水|饮水)', s)):
        return {'idle', 'contrast'}
    if re.search('喝水机|喝水报告|喝水记录|喝水量|喝水数据|喝水次数|喝水提醒|饮水提醒|喝水识别|喝水吗|喝没喝|是否喝|要喝水|想喝水|喝水[?？]', s):
        return set()
    if re.search(_DRINK, s) or re.search('持续低头|连续低头|正样本', s):
        return {'drinking'}
    if re.search('吃饭|吃粮|吃嘛|干饭|吃得|进食|喂食|开饭|吃东西|吃猫粮', s):
        return {'feeding'}
    if re.search('水面|水柱|水流', s):
        return {'surface'}
    if re.search('打盹|睡着|睡觉', s):
        return {'sleep'}
    if re.search(r'\d{4}', s) and (re.search(r'显卡|RTX|GTX|RX|\d+GB?|Ti|SUPER|XT', s, re.I) or s.isdigit()):
        return {'contact'}
    return set()


def _windows(assets, shots, fps, roles, text='', sound=False):
    ranges = []
    for a, b, shot in shots:
        key, start, _, rate, *_ = shot
        src = assets[key]
        if not sound and src.get('reading'):
            continue
        def project(pair):
            if src.get('still'):
                return a, b
            lo, hi = pair
            return max(a, a+round((lo-start)*fps/rate)), min(b, a+round((hi-start)*fps/rate))
        left, right = project(src['subject_range']) if roles and src.get('subject_range') else (a, b)
        available = set(src.get('roles', ()))
        for role in (available & roles if roles else {None}):
            lo, hi = left, right
            bounds = src.get('role_bounds', {}).get(role)
            if bounds:
                x, y = project(bounds)
                lo, hi = max(lo, x), min(hi, y)
            if role == 'contrast' and ('idle' in available or 'drinking' in available):
                continue
            if _TURN.search(text) or _PASS.search(text):
                pattern = _TURN if _TURN.search(text) else _PASS
                for x, y, description in src.get('moments', ()):
                    if pattern.search(description) and not re.search(r'(没有|未|没|不)(回头|路过|转头)', description):
                        p, q = project((x, y))
                        ranges.append((max(lo, p), min(hi, q)))
            else:
                ranges.append((lo, hi))
    return merge(ranges)


def _labels(assets, unit, seg, shots, fps, log, *, local=False, original=None, guarded=False):
    kept, pending = [], []
    items = seg['labels']
    if guarded:
        from .guard45 import reserved, collision
        kept,items=reserved(assets,unit,original,seg,list(spans(original['shots'])),shots,fps,log)
    for item in items:
        a, b, place, style, text = item
        defer = False
        if local:
            from .semantic_recheck import confirmed, defer_claim
            sources = (unit, original, seg) if original is not None else (unit,)
            if confirmed(item, *sources):
                kept.append(item)
                continue
            # Still enforce reading time, occupied positions and the label budget.
            defer = original is not None and defer_claim(text)
            if re.search(r'同一?机位', text):
                log('图注', a, f'「{text}」的机位一致性需核对原片，不能仅凭主体相同确认', 'review')
        marks = [e for e in unit.get('events', ()) if clean(e[3]) in clean(text)]
        mark = marks[0] if len(marks) == 1 else None
        roles = set() if defer else claim(text)
        if not defer and unit.get('object_roles'):
            from .sequence_sight import object_claim
            kind = object_claim(text)
            if kind in unit['object_roles']:
                roles = set(unit['object_roles'][kind])
        windows = _windows(assets, shots, fps, roles, '' if defer else text)
        anchored = windows
        if mark:
            key, at, target, _ = mark
            stop = min([unit['frames']] + [e[2] for e in unit['events'] if e[2] > target])
            windows = [(target, min(stop, r)) for l, r, x in shots
                       if x[0] == key and not assets[key].get('reading') and l <= target < r
                       and l <= l+(at-x[1])*fps/x[3] < r
                       and abs(round(l+(at-x[1])*fps/x[3])-target) <= unit.get('tolerance', 3)]
        elif roles and any(not assets[x[0]].get('roles') for l, r, x in shots if a < r and l < b):
            log('图注', a, f'「{text}」缺少素材标注，保留待复核', 'review')
            windows = _windows(assets, shots, fps, set())
        minimum = max(1, round(fps*max(.9, .2+.14*len(clean(text)))))
        if mark:
            minimum = max(1, round(fps*max(.8, .1+.085*len(clean(text)))))
        elif local and not defer:
            from .label_timing import align
            item = align(item, shots, assets, anchored, roles, minimum, fps, log)
            a, b = item[:2]
        if (b-a >= minimum and (not mark or a == mark[2])
                and any(l <= a and b <= r for l, r in windows)
                and not any(p == place and a < y and x < b for x, y, p, *_ in kept)):
            kept.append(item)
        else:
            pending.append((not bool(mark), a, item, windows, minimum, mark))
    for _, a, item, windows, minimum, mark in sorted(pending, key=lambda x: x[:2]):
        _, b, place, style, text = item
        choices = []
        for x, y, p, *_ in kept:
            if place == p:
                windows = [(u, v) for l, r in windows for u, v in ((l, min(r, x)), (max(l, y), r)) if u < v]
        for l, r in windows:
            duration = min(r-l, max(minimum, b-a))
            start = mark[2] if mark else min(max(a, l), r-duration)
            if duration < minimum or not l <= start <= r-duration:
                continue
            if not mark and abs(start-a) > 2*fps:
                continue
            choices.append((abs(start-a), start, start+duration))
        if choices:
            _, left, right = min(choices)
            if guarded and collision([left,right,place,style,text],kept):
                if not collision(item,kept):
                    kept.append(item)
                    log('防误改',a,f'「{text}」移动后与现有图注重叠，保留原位置待复核','review')
                else:
                    log('防误改',a,f'「{text}」与已有图注冲突，撤下可选重复项','remove')
                continue
            kept.append([left, right, place, style, text])
            log('图注', left, f'「{text}」由 {a}–{b} 帧调整至 {left}–{right} 帧', 'move')
        else:
            log('图注', a, f'撤下「{text}」，没有足够长且不遮挡正文的对应画面', 'remove')
    if guarded:
        # Binding checks may reserve an item before its neighbours. Do not
        # silently change draw order when timestamps and contents are unchanged.
        order = {id(row):i for i,row in enumerate(seg['labels'])}
        kept.sort(key=lambda x:(x[0],order.get(id(x),len(order))))
    else:
        kept.sort(key=lambda x: x[0])
    for row in kept[3:]:
        log('图注', row[0], f'图注超出预算，撤下「{row[4]}」', 'remove')
    seg['labels'] = kept[:3]


def _cut(frame, old, new, fps):
    nearby = [(abs(a-frame), i) for i, (a, _, _) in enumerate(old) if i and abs(a-frame) <= .22*fps]
    if not nearby:
        return None
    _, i = min(nearby)
    def affinity(j):
        return 2*(new[j][2][0] == old[i][2][0]) + (new[j-1][2][0] == old[i-1][2][0])
    choices = [(-affinity(j), abs(a-frame), a) for j, (a, _, _) in enumerate(new)
               if j and abs(a-frame) <= 1.5*fps and (affinity(j) or abs(a-frame) <= .22*fps)]
    return min(choices)[2] if choices else None


def _sounds(assets, unit, seg, old, new, fps, log, confirmed):
    water = _windows(assets, new, fps, {'surface', 'drinking'}, sound=True)
    messages = _windows(assets, new, fps, {'message'}, sound=True)
    intents = unit.get('sound_intent', ())
    quiet = [it['range'] for it in intents if it['type'] == 'quiet']
    recorded = []
    if unit.get('recorded_events'):
        for key, at, target, _ in unit.get('events', ()):
            for l, r, x in new:
                if key == x[0]:
                    f = l+round((at-x[1])*fps/x[3])
                    if l <= f < r and abs(f-target) <= unit.get('tolerance', 3):
                        recorded.append(f)
    pool, chosen = [], deepcopy(confirmed)
    for f, key in seg['fx']:
        if [f, key] in confirmed:
            continue
        goal = next((it for it in intents if it['type'] == 'cue' and key in it.get('sounds', ())
                     and it['range'][0] <= f < it['range'][1]), None)
        target = f
        reason = ''
        if key == 'water':
            if not any(a <= f < b for a, b in water):
                plausible = [a for a, b in water if abs(a-f) <= 1.5*fps]
                if goal:
                    plausible = [a for a in plausible if goal['range'][0] <= a < goal['range'][1]]
                if plausible:
                    target = min(plausible, key=lambda a: abs(a-f))
                    reason = '水面或饮水动作'
                elif not any(not assets[x[0]].get('roles') for a, b, x in new if a <= f < b):
                    log('声音', f, '未见水面或饮水动作，撤下 water', 'remove')
                    continue
                else:
                    log('声音', f, '缺少水面标注，保留 water 待复听', 'review')
        elif key in ('swish', 'tap', 'chime'):
            cut = _cut(f, old, new, fps)
            message = min((a for a, b in messages if a-.9*fps <= f < b+.15*fps),
                          key=lambda a: abs(a-f), default=None)
            cue = any(abs(f-a) <= .15*fps for a, _, _ in unit.get('cues', ()))
            if key in ('chime', 'tap') and message is not None and (goal or key == 'chime'):
                target, reason = message, '消息正文'
            elif cut is not None and (key == 'swish' or not cue):
                target, reason = cut, '原镜头的剪点'
            elif not goal and not cue:
                log('声音', f, f'保留 {key}，请复听是否对应口播停顿或画外提示', 'review')
        if any(a <= target < b for a, b in quiet) or any(abs(target-t) < .22*fps for t in recorded):
            log('声音', f, f'保留转折留白和现场动作声，撤下 {key}', 'remove')
            continue
        pool.append((not bool(goal), target != f, f, key, target, reason))
    for _, _, f, key, target, reason in sorted(pool):
        if len(chosen) >= 3 or any(abs(target-t) < fps*(2.5 if other == key == 'chime'
                                                      else .42 if key == other else .28)
                                   for t, other in chosen):
            log('声音', f, f'音效过密或超出预算，撤下 {key}', 'remove')
            continue
        if target != f:
            log('声音', target, f'{key} 从第 {f} 帧移至第 {target} 帧，对齐{reason}', 'move')
        chosen.append([target, key])
    seg['fx'] = sorted(chosen)


def apply(cfg, unit, submitted_seg, new_seg):
    """Use the submitted picture for bindings, leave script and shots alone."""
    if unit.get('locked') or submitted_seg.get('locked') or new_seg.get('locked'):
        return deepcopy(submitted_seg), []
    out = deepcopy(new_seg)
    fps, assets = cfg['fps'], cfg['assets']
    if not finite(fps) or fps <= 0:
        raise ValueError('帧率无效')
    old, new = (list(spans(s['shots'])) for s in (submitted_seg, out))
    if not new or new[-1][1] != unit['frames']:
        raise ValueError('镜头总帧数与锁定口播长度不符')
    changes = []
    def log(kind, frame, text, action):
        changes.append(dict(kind=kind, frame=frame, text=text, action=action))
    if 'labels' in out:
        _labels(assets, unit, out, new, fps, log, local=cfg.get('edition') in (39,40,41,42,43,44,45,46,47),
                original=submitted_seg if cfg.get('edition') in (41,42,43,44,45,46,47) else None,
                guarded=cfg.get('edition') in (45,46,47))
    approved = unit.get('confirmed_fx', submitted_seg.get('confirmed_fx', []))
    confirmed = [x for x in submitted_seg.get('fx', ()) if approved is True or
                 (isinstance(approved, list) and x in approved)]
    if 'fx' in out or confirmed:
        out.setdefault('fx', [])
        _sounds(assets, unit, out, old, new, fps, log, confirmed)
    return out, sorted(changes, key=lambda e: e['frame'])
