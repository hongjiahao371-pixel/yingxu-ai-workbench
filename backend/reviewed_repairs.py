"""Build native repair operations from evidence on a verified cut of the same source."""
from collections import defaultdict

from . import narration

_INSERT = ('asset_id', 'source_in', 'duration', 'product', 'group', 'gain_db')


def speech_operations(project, reviewed, findings):
    """Use only scoped keep ranges. Refuse reorder, new content and missing evidence."""
    old, new = project['narration_draft'], reviewed['narration_draft']
    if not old.get('source_fingerprint') or old['source_fingerprint'] != new.get('source_fingerprint'):
        raise ValueError('原音不同，不能复用剪点')
    left, right = old['takes'], new['takes']
    known = {t['take_id'] for t in left}
    if [t['take_id'] for t in right if t['take_id'] in known] != [t['take_id'] for t in left]:
        raise ValueError('选段增删或改序，无法按原音范围复用')
    requested = {r['take_id'] for r in findings if r['kind'] == 'possible_restart'}
    groups, ops = [], []
    pieces = defaultdict(list)
    owner = None
    for t in right:
        if t['take_id'] in known:
            owner = t['take_id']
        if owner is None:
            raise ValueError('参考选段无法对应原音')
        pieces[owner].append(t)
    for t in left:
        tid = t['take_id']
        group = pieces[tid]
        if tid not in requested or group == [t]:
            continue
        if any(not n.get('source_review_id') or not n.get('reason') or
               n['source_end'] <= n['source_start'] or n.get('speed', 1) != 1 or
               n['source_start'] < t['source_start'] - .2 or n['source_end'] > t['source_end'] + .2
               for n in group) or any(a['source_end'] > b['source_start'] for a,b in zip(group,group[1:])):
            raise ValueError('参考选段缺少原音复核或超出同一句的可复用范围')
        if sum(n['source_end'] - n['source_start'] for n in group) >= t['source_end'] - t['source_start']:
            continue
        groups.append({'old_take_id':tid, 'new_take_ids':[n['take_id'] for n in group]})
        for i, n in enumerate(group):
            op = {'op':'upsert_take', 'take':dict(n)}
            if i:
                op['after_take_id'] = group[i-1]['take_id']
            ops.append(op)
        if len(group) > 1:
            inserts = [{k:v for k,v in item.items() if k in _INSERT}
                       for item in old.get('inserts', []) if item['after_take_id'] == tid]
            if inserts:
                ops.extend([{'op':'set_inserts','after_take_id':tid,'items':[]},
                            {'op':'set_inserts','after_take_id':group[-1]['take_id'],'items':inserts}])
    return groups, ops


def captions_for(take, captions):
    eps = 1 / narration.SR
    result = [c for c in captions if c['end'] > take['start']+eps and c['start'] < take['end']-eps]
    if any(c['start'] < take['start']-eps or c['end'] > take['end']+eps for c in result):
        raise ValueError('字幕跨越选段，需另行核对')
    return result


def reviewed_captions(project, reviewed, take_ids):
    """Transfer display decisions only at the same original spoken samples."""
    import copy
    if project['voice_compilation']['source_fingerprint'] != reviewed['voice_compilation']['source_fingerprint']:
        raise ValueError('原音指纹不一致')
    known = {t['take_id']:t for t in reviewed['voice_compilation']['mapping']}
    selected = set(take_ids)
    removed, cues, handled = set(), [], set()
    for t in project['voice_compilation']['mapping']:
        tid = t['take_id']
        if tid not in selected:
            continue
        src = known.get(tid)
        if not src or any(abs(src[k]-t[k]) > .5/narration.SR for k in ('source_start','source_end')) or src.get('speed',1)!=t.get('speed',1):
            raise ValueError('字幕对应的原音范围已变：'+tid)
        previous = captions_for(t, project['captions'])
        replacement = captions_for(src, reviewed['captions'])
        if not replacement:
            raise ValueError('参照选段缺少字幕：'+tid)
        removed.update(id(c) for c in previous)
        for c in copy.deepcopy(replacement):
            for row in [c, *c.get('words',[])]:
                row['start'] += t['start']-src['start']
                row['end'] += t['start']-src['start']
            cues.append(c)
        handled.add(tid)
    if selected != handled:
        raise ValueError('字幕选段不存在')
    result = sorted([c for c in project['captions'] if id(c) not in removed] + cues,key=lambda c:c['start'])
    if any(a['end'] > b['start'] + 1/narration.SR for a,b in zip(result, result[1:])):
        raise ValueError('修复将造成字幕重叠')
    return result
