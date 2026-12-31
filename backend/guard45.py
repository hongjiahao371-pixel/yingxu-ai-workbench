"""Conservative review of joint assertions before single-role retiming."""
from copy import deepcopy
import re

from .revision_review import clean
from .semantic_recheck import confirmed


_TOGETHER = re.compile('同框|同屏|同时入镜|同时可见|同时出现')
_DUBIOUS = re.compile('不|没有|未|别|能否|需要|是否|怎么|如果|吗|[?？]')
_NOUN = {'摄像头':'camera', '水面':'surface', '饮水机':'bowl', '手机':'phone',
         '显卡':'gpu', '主板':'motherboard', '猫咪':'pet', '水碗':'bowl'}
_KIND = '防误改'


def subjects(unit, text):
    """None for an ordinary claim; empty for an ambiguous joint claim."""
    raw = unit.get('coframe_claims', {})
    if text in raw:
        terms = raw[text]
        if (not isinstance(terms, (list, tuple))
                or not all(isinstance(x,str) and x.strip() for x in terms)
                or len(set(terms)) < 2):
            raise ValueError('同框图注至少需要两个不同的主体')
        return set(terms)
    short = re.sub(r'\s+', '', text)
    if not _TOGETHER.search(short):
        return None
    if _DUBIOUS.search(short):
        return set()
    vocab = dict(_NOUN, **unit.get('coframe_terms', {}))
    roles = set()
    for word in sorted(vocab, key=len, reverse=True):
        if word and word in short:
            roles.add(vocab[word])
            short = short.replace(word, '')
    # Do not approve an unrecognised third subject.
    residue = re.sub(r'画面中|出现在|一起|同时|可见|[和及与、，,+跟都在]', '',
                     _TOGETHER.sub('', short))
    return roles if not residue and len(roles)>=2 else set()


def evidence(assets, shots, fps, item, roles):
    """Measure the common visible interval in a single unbroken shot."""
    a, b = item[:2]
    for left, right, shot in shots:
        if not left <= a < b <= right:
            continue
        key, pos, _, speed, motion, trans = shot
        src = assets[key]
        if (not roles or not roles.issubset(src.get('roles', ())) or src.get('excluded')
                or src.get('reading') or motion != 'still' or trans != 'cut'):
            return False
        if src.get('still'):
            return not any(k in src.get('role_bounds', {}) for k in roles)
        lo = pos + (a-left)*speed/fps
        hi = pos + (b-left)*speed/fps
        def entire(pair):
            return pair[0] <= lo + 1e-7 and hi <= pair[1]+1e-7
        if not entire((src.get('start',0),src.get('end',float('inf')))):
            return False
        if src.get('subject_range') and not entire(src['subject_range']):
            return False
        return all(entire(src.get('role_bounds', {}).get(k, (lo,hi))) for k in roles)
    return False


def reserved(assets, unit, original, seg, old, shots, fps, log):
    """Keep supported bindings. A single matching noun is never a move target."""
    kept, pending = [], []
    sources = (unit,original,seg)
    pool = seg['labels']
    fixed = any(src.get('preserve_labels') for src in sources)
    for item in pool:
        a,b,place,style,text = item
        if fixed or confirmed(item,*sources):
            kept.append(item)
            continue
        roles = subjects(unit,text)
        if roles is None:
            pending.append(item)
            continue
        prev = [x for x in original.get('labels',()) if x[2:]==item[2:]]
        minimum = round(fps*max(.9, .2+.14*len(clean(text))))
        ok = evidence(assets,shots,fps,item,roles)
        if ok and b-a >= minimum:
            log(_KIND,a,f'「{text}」各主体标注在同一镜头持续重合，保留第 {a}–{b-1} 帧','keep')
        elif (len(prev)==1 and sum(x[2:]==item[2:] for x in pool)==1
              and not confirmed(prev[0],*sources) and not unit.get('events')
              and b-a == prev[0][1]-prev[0][0] >= minimum and a != prev[0][0]
              and evidence(assets,old,fps,prev[0],roles)
              and evidence(assets,shots,fps,prev[0],roles)
              and not any(x is not item and x[0]<prev[0][1] and x[1]>prev[0][0]
                          for x in pool+kept)
              and not any(prev[0][0]<=f<prev[0][1] for f,_ in seg.get('fx',()))):
            item = deepcopy(prev[0])
            log(_KIND,item[0],f'「{text}」仅原时段支持同框，已由 {a}–{b-1} 帧恢复到 {item[0]}–{item[1]-1} 帧','move')
        else:
            log(_KIND,a,f'「{text}」同框或阅读证据不足，保留时段待复核','review')
        kept.append(item)
    return kept, pending


def collision(item, others):
    """New edits must not create duplicate overlays in different slots."""
    a,b,place,_,text = item
    return any(a<y and b>x and (place==loc or clean(text)==clean(word))
               for x,y,loc,_,word in others)
