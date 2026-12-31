"""Recheck optional shot captions after picture selection, in segment frames."""
from copy import deepcopy
from math import ceil
import re

from .auto_director import spans
from .edit_craft import merge
from .revision_review import clean


# Only literal shot descriptions. A comparison or a question can legitimately
# name an action absent from the current shot.
_OVERVIEW = re.compile(
    r'[?？]|是否|还是|究竟|到底|怎么|为何|如何|吗|哪种|能否|有没有|是不是|'
    r'判断|识别|检测|标准|校准|对照|对比|区别|区分|比较|教程|步骤|全程|连续观察|'
    r'统计|报告|记录|提醒|次数|时长|数据|误判|误算|当成|算作|之前|之后|可能|准备|'
    r'想要|将要|如果|假如|别把|勿将|或|以及|先.+再|喝没喝|喝不喝|'
    r'概述|概览|演示流程|同一?机位|误把|需要|要不要|想喝|该喝|有无|[→↔/、]')
_NEGATION = re.compile('不|没|未|非|无|别|勿')
_KIND = '图注语义复核'
_ACTIONS = {
    'sitting': r'静坐|静静地?坐|安静地?坐|只是坐着|仅坐着',
    'waiting': r'发呆|只停留|仅停留|停留样本',
    'looking': r'张望|抬头看|碗边抬头',
    'passing': r'路过|走过|经过水碗|徘徊',
    'leaving': r'起身(?:离开|走开)|转身离开|离开水碗|走开',
    'drinking': r'(?:喝水|饮水)(?!机|量|器|信息|状态|习惯|问题|情况|频率|频次|安全|需求)|舔水|喝了?一口水',
    'feeding': r'进食|吃饭|吃粮|吃猫粮|干饭|吃东西',
    'sleep': r'打盹|睡着|睡觉|熟睡',
    'hardware': r'显卡|(?:RTX|GTX|RX)\d{3,4}',
}
# A non-drinking example can be walking or looking up. Never promote a
# superclass (contrast, idle, portrait, pet) to a particular pose.
_OPPOSITE = {
    'sitting': {'drinking', 'walking', 'feeding', 'leaving'},
    'waiting': {'drinking', 'walking', 'feeding'},
    'looking': {'drinking', 'sleep'},
    'passing': {'drinking', 'sleep', 'sitting'},
    'leaving': {'drinking', 'sleep', 'idle', 'sitting'},
    'drinking': {'contrast', 'idle', 'walking', 'sitting', 'feeding', 'sleep'},
    'feeding': {'drinking', 'sleep'},
    'sleep': {'drinking', 'feeding', 'walking'},
    'hardware': {'pet'},
}


def _parse(text):
    """Return an affirmative assertion and whether to bypass broad role matching."""
    s = re.sub(r'\s+', '', text).replace('坐着不动', '静坐')
    if _OVERVIEW.search(s):
        return None, True
    hits = [key for key, pattern in _ACTIONS.items() if re.search(pattern, s, re.I)]
    if len(hits) > 1 or (hits and re.search(r'与|和', s)):
        return None, True
    if _NEGATION.search(s):
        # Explicit non-drinking assertions already have a dedicated rule in claim().
        return None, not re.search(r'喝|饮水(?!机)|舔水', s)
    action = hits[0] if hits else None
    return action, action in {'sitting', 'waiting', 'looking', 'passing', 'leaving'}


def defer_claim(text):
    """A question makes no claim. A precise pose needs stronger evidence than 'idle'."""
    return _parse(text)[1]


def confirmed(item, *sources):
    for src in sources:
        approved = src.get('confirmed_labels')
        if approved is True or isinstance(approved, (list, tuple)) and item in approved:
            return True
    return False


def _opposed(action, roles):
    if action in roles or ('drinking' in roles and _OPPOSITE['drinking'] & roles):
        return False
    return bool(_OPPOSITE[action] & roles)


def conflicts(text, roles):
    """A certain, visible, single assertion needs affirmative opposing evidence."""
    action, _ = _parse(text)
    return bool(action and _opposed(action, set(roles or ())))


def _evidence(cfg, shots, action):
    """Split each shot by active source bounds, never joining across cuts."""
    for left, right, shot in shots:
        key, start, _, speed = shot[:4]
        src = cfg['assets'].get(key, {})
        if src.get('reading'):
            continue

        def window(bounds):
            if src.get('still') or not bounds:
                return left, right
            first, stop = (left + ceil((t-start)*cfg['fps']/speed - 1e-7) for t in bounds)
            return max(left, first), min(right, stop)

        lo, hi = window(src.get('subject_range'))
        if hi <= lo:
            continue
        bounds = src.get('role_bounds', {})
        roles = set(src.get('roles', ()))
        # "contrast" often tags the whole file, while only part is idle.
        if roles & {'idle', 'drinking'} and 'contrast' not in bounds and (
                'drinking' not in roles or 'drinking' in bounds):
            roles.discard('contrast')
        ranges = [(*window(bounds.get(role)), role) for role in roles]
        for x, y, desc in src.get('moments', ()):
            # A compound description does not locate the separate actions.
            if _parse(desc)[0] != action or re.search(r'随后|然后|接着|转而|再|[，,。；;]', desc):
                continue
            a, b = window((x, y))
            limit_l, limit_r = window(bounds.get(action))
            if action in {'sitting', 'waiting'} and 'idle' in bounds:
                p, q = window(bounds['idle'])
                limit_l, limit_r = max(limit_l, p), min(limit_r, q)
            ranges.append((max(a, limit_l), min(b, limit_r), action))
        cuts = sorted({lo, hi, *(t for a, b, _ in ranges for t in (a, b) if lo < t < hi)})
        yes, no = [], []
        for a, b in zip(cuts, cuts[1:]):
            active = {role for l, r, role in ranges if l <= a and b <= r}
            if action in active and not (_OPPOSITE[action] & active):
                yes.append((a, b))
            elif _opposed(action, active):
                no.append((a, b))
        yield key, merge(yes), merge(no)


def _replacement(item, windows, labels, fps):
    a, b, _, _, text = item
    minimum = max(1, round(fps * max(.9, .2 + .14*len(clean(text)))))
    choices = []
    for left, right in windows:
        # Prefer shortening in place. Only shift to a unique nearby interval.
        length = min(right-left, b-a)
        if length < minimum:
            continue
        x, y = max(left, a), min(right, b)
        if y-x < minimum:
            x = min(max(left, a), right-length)
            y = x+length
        if abs(x-a) > 2*fps:
            continue
        if any(other is not item and other[0] < max(y, b) and min(x, a) < other[1]
               for other in labels):
            continue
        choices.append([x, y, *item[2:]])
    return choices[0] if len(choices) == 1 else None


def refine(cfg, u, original, seg):
    """Only relocate or withdraw optional labels with a proven mismatch."""
    out, log = deepcopy(seg), []
    if not out.get('labels') or any(x.get('locked') for x in (u, original, seg)):
        return out, log
    shots = list(spans(out['shots']))
    previous = list(spans(original.get('shots', ())))
    kept = []
    for item in out['labels']:
        a, b, _, style, text = item
        action, _ = _parse(text)
        if (not action or style not in ('tag', 'note') or
                confirmed(item, u, original, seg)
                or any(clean(e[3]) in clean(text) for e in u.get('events', ()))):
            kept.append(item)
            continue
        windows, bad = [], []
        for key, yes, no in _evidence(cfg, shots, action):
            windows.extend(yes)
            bad.extend((max(a, x), min(b, y), key) for x, y in no if x < b and a < y)
        if any(left <= a and b <= right for left, right in windows):
            kept.append(item)
            continue

        def visible(seq):
            return [(l, x[:2], x[3]) for l, r, x in seq if l < b and a < r]

        if not bad:
            kept.append(item)
            if visible(previous) != visible(shots):
                log.append(dict(frame=a, kind=_KIND, action='review',
                                text=f'换镜后「{text}」缺少完整动作区间，保留待核对'))
            continue
        left, right, key = max(bad, key=lambda z: z[1]-z[0])
        reason = f'「{text}」与 {key} 第 {left}–{right} 帧的动作标注冲突'
        sustained = right-left >= .2*cfg['fps']
        updated = _replacement(item, windows, out['labels'] + kept, cfg['fps']) if sustained else None
        if updated:
            kept.append(updated)
            result, msg = 'apply', f'已对齐到第 {updated[0]}–{updated[1]} 帧'
        elif right-left == b-a and sustained:
            result, msg = 'apply', '无唯一且可读的对应镜头，已撤下可选图注'
        else:
            kept.append(item)
            result, msg = 'review', '冲突未持续覆盖完整图注，保留待核对'
        log.append(dict(frame=left, kind=_KIND, action=result, text=reason+'，'+msg))
    out['labels'] = kept
    return out, log
