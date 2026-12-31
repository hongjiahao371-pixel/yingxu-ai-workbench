"""Optional tutorial callouts on retained, explicitly annotated footage."""
from copy import deepcopy
from math import ceil
import re

from .auto_director import spans
from .context_link import claim
from .edit_craft import finite, merge
from .revision_review import clean
from .semantic_recheck import conflicts


_UNSUPPORTED = re.compile(
    r'后台|实录|已校准|自动校准|校准中|校准完成|校准成功|准确率|识别成功|已识别|'
    r'已记录|已采集|已上传|已入库|训练完成|同一机位|发呆|走神|想喝|不想|故意|犹豫|好奇|无聊|口渴|开心|焦虑|[%％]')
_POSES = {'sitting': '静坐|坐着', 'looking': '张望|抬头看', 'leaving': '起身|走开|离开',
          'passing': '经过水碗|走过|路过', 'waiting': '停留', 'turn': '转头|回头'}


def _hints(u):
    """Roles are alternatives. Ignore malformed anchors rather than widening them."""
    rows = u.get('tutorial_hints')
    if not isinstance(rows, (list, tuple)):
        return []
    result = []
    for h in rows:
        if not isinstance(h, dict):
            continue
        a, b, roles, text = (h.get(k) for k in ('start', 'end', 'roles', 'text'))
        if (type(a) == type(b) == int and 0 <= a < b <= u.get('frames', 0)
                and isinstance(roles, (list, tuple)) and roles
                and all(isinstance(r, str) and r.strip() for r in roles)
                and isinstance(text, str) and clean(text)
                and h.get('position', 'TL') in ('TL', 'TR')
                and finite(h.get('priority', 1)) and h.get('priority', 1) > 0):
            result.append(h)
    return sorted(result, key=lambda h: -h.get('priority', 1))


def _safe(text):
    s = re.sub(r'\s+', '', text)
    return (text.isprintable() and 2 <= len(clean(text)) and len(text) <= 12
            and not _UNSUPPORTED.search(s)
            and ('校准' not in s or bool(re.search('示意|示例|样本|举例', s))))


def _supports(text, roles):
    target = claim(text)
    if conflicts(text, roles) or (target and not roles.intersection(target)):
        return False
    if 'drinking' in roles and roles.intersection({'contrast', 'idle', 'walking', 'leaving'}):
        return False
    if re.search('正例|正样本', text) and 'contrast' in roles:
        return False
    if re.search('机位|摄像头', text) and 'camera' not in roles:
        return False
    # An annotated negative example alone does not identify a pose.
    return all(role in roles or not re.search(pattern, text) for role, pattern in _POSES.items())


def _windows(cfg, seg, h):
    """Project source seconds to displayed frames. Never merge across a cut."""
    for left, right, shot in spans(seg.get('shots', ())):
        key, start, _, speed = shot[:4]
        src = cfg['assets'].get(key, {})
        if any(src.get(k) for k in ('reading', 'still', 'screen')) or not src.get('roles'):
            continue

        def project(sec):
            return left + ceil((sec-start)*cfg['fps']/speed - 1e-7)

        a, b = max(left, h['start']), min(right, h['end'])
        if 'start' in src:
            a = max(a, project(src['start']))
        if 'end' in src:
            b = min(b, project(src['end']))
        if src.get('subject_range'):
            x, y = map(project, src['subject_range'])
            a, b = max(a, x), min(b, y)
        if b <= a:
            continue
        ranges = {}
        for role in src['roles']:
            bound = src.get('role_bounds', {}).get(role)
            ranges[role] = tuple(map(project, bound)) if bound else (a, b)
        cuts = sorted({a, b, *(t for pair in ranges.values() for t in pair if a < t < b)})
        supported = []
        for x, y in zip(cuts, cuts[1:]):
            roles = {role for role, (p, q) in ranges.items() if p <= x and y <= q}
            if roles.intersection(h['roles']) and _supports(h['text'], roles):
                supported.append((x, y))
        yield from merge(supported)


def _minimum(fps, text):
    return ceil(fps*max(1.05, .28 + .14*len(clean(text))))


def _repeat(u, a, b, text):
    return clean(text) in ''.join(clean(t) for x, y, t in u.get('cues', ()) if x < b and a < y)


def _same(text, other):
    x, y = clean(text), clean(other)
    # “持续饮水” is a substring of “未持续饮水”, but the two are opposites.
    first, second = claim(x), claim(y)
    if first and second:
        return bool(first & second)
    return x in y or y in x or ('机位' in x and '机位' in y)


def _place(cfg, u, seg, h, budget):
    fps, text = cfg['fps'], h['text']
    gap = max(1, round(.12*fps))
    minimum = _minimum(fps, text)
    target = max(minimum, round(1.7*fps))
    choices = []
    for a, b in _windows(cfg, seg, h):
        free = [(a, b)]
        for x, y, *_ in seg.get('labels', ()):
            free = [(p, q) for i, j in free for p, q in
                    ((i, min(j, x-gap)), (max(i, y+gap), j)) if p < q]
        for x, y in free:
            length = min(y-x, target, budget)
            if length < minimum:
                continue
            left = x + min(round(.16*fps), (y-x-length)//2)
            if not _repeat(u, left, left+length, text):
                choices.append((length, left))
    if choices:
        length, start = max(choices, key=lambda row: row[0])
        return [start, start+length, h.get('position', 'TL'), 'tag', text]


def improve(cfg, plan):
    """Add only supplied hint text. Preserve every existing label and all media."""
    out = deepcopy(plan)
    notes = [[] for _ in out['segments']]
    for u, seg, log in zip(cfg['units'], out['segments'], notes):
        if (u.get('id') != seg.get('id') or plan.get('locked') or
                any(x.get('locked') or x.get('confirmed_labels') is True for x in (u, seg))):
            continue
        hints = _hints(u)
        if not hints:
            continue
        labels = seg.get('labels', [])
        budget = u['frames']*68//100 - sum(b-a for a, b, *_ in labels)
        for i, h in enumerate(hints):
            text = h['text']
            if any(clean(text) == clean(t) or
                   (a < h['end'] and h['start'] < b and _same(text, t))
                   for a, b, _, _, t in labels):
                continue
            if not _safe(text):
                reason = '需核对文案长度、实拍依据或示意范围'
            elif len(labels) >= 3 or budget < _minimum(cfg['fps'], text):
                reason = '预留画面阅读时间，未再加字'
            else:
                # Leave room for later examples within the 68% density limit.
                reserve = sum(_minimum(cfg['fps'], t['text']) for t in hints[i+1:i+3-len(labels)])
                limit = max(_minimum(cfg['fps'], text), budget-reserve)
                item = _place(cfg, u, seg, h, limit)
                if item:
                    labels.append(item)
                    labels.sort(key=lambda z: z[0])
                    seg['labels'] = labels
                    budget -= item[1]-item[0]
                    log.append(dict(kind='教程表达', frame=item[0], action='apply',
                                    text=f'在对应实拍第 {item[0]}–{item[1]-1} 帧补注「{text}」'))
                    continue
                reason = '缺少可读且不重复字幕的对应实拍区间'
            log.append(dict(kind='教程表达', frame=h['start'], action='review',
                            text=f'未添加「{text}」，{reason}'))
        log.sort(key=lambda e: e['frame'])
    return out, notes


def utility(cfg, u, seg):
    """Weighted coverage of distinct, readable tutorial hints, in [0, 10]."""
    hints = _hints(u)
    used = set()
    score = total = 0.
    for h in hints:
        if not _safe(h['text']):
            continue
        weight = h.get('priority', 1)
        total += weight
        for a, b, _, kind, text in seg.get('labels', ()):
            if (kind not in ('tag', 'note') or clean(text) in used or not _safe(text)
                    or not _same(h['text'], text) or _repeat(u, a, b, text)
                    or b-a < _minimum(cfg['fps'], text)):
                continue
            if any(x <= a and b <= y for x, y in _windows(cfg, seg, dict(h, text=text))):
                used.add(clean(text))
                score += weight
                break
    return 10.*score/total if total else 0.
