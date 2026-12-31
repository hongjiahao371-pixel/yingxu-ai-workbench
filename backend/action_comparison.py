"""Compare only action intervals actually examined in the candidate renders."""
from .revision_review import need

STATUS = {'ok': '已确认', 'review': '待核对', 'short': '证据不足'}


def windows(unit, content):
    """Missing recognition is unknown. Bounds distinguish cues with the same name."""
    goals = [g for g in unit.get('sight', []) if g.get('sequence')]
    keys = [dict(text=g['text'], start=g['range'][0], end=g['range'][1]) for g in goals]
    rows = content.get('action_windows')
    if rows is None and not content.get('samples'):
        return [dict(key, state='review') for key in keys]
    if rows is None and not keys:
        return []
    need(isinstance(rows, list) and len(rows) == len(keys), '连续动作复核条数不符')
    for key, row in zip(keys, rows):
        need(isinstance(row, dict) and all(row.get(k) == v for k, v in key.items())
             and row.get('state') in STATUS
             and 0 <= key['start'] < key['end'] <= unit['frames'], '动作区间与复核记录不符')
    return rows


def safe_upgrade(better, other):
    a, b = better['content'], other['content']
    return (not better['blocked'] and a.get('samples', 0) > 0 and b.get('samples', 0) > 0
            and not a.get('blocked') and not a.get('conflicts')
            and set(a['missed']) <= set(b['missed'])
            and set(a['cue_hits']) >= set(b['cue_hits'])
            and better['penalty'] <= other['penalty'])


def compare(unit, candidates, allowed):
    """Protect a strict gain only among safe near-ties."""
    left, right = (windows(unit, c['content']) for c in candidates)
    result = dict(items=[], preferred='', applied=False, summary='')
    if not left:
        return allowed, result
    confirmed = [set(), set()]
    bad = [set(), set()]
    for j, (a, b) in enumerate(zip(left, right, strict=True)):
        result['items'].append(dict(text=a['text'], start=a['start'], end=a['end'],
            draft=STATUS[a['state']], revision=STATUS[b['state']], final=''))
        for k, win in enumerate((a, b)):
            if win['state'] == 'ok':
                confirmed[k].add(j)
            if win['state'] == 'short':
                bad[k].add(j)
    for k in (0, 1):
        alt = 1-k
        if confirmed[k] > confirmed[alt] and bad[k] <= bad[alt]:
            preferred = candidates[k]['name']
            result['preferred'] = preferred
            subjects = '、'.join(left[j]['text'] for j in sorted(confirmed[k]-confirmed[alt]))
            if k not in allowed or not safe_upgrade(candidates[k], candidates[alt]):
                result['summary'] = f'{preferred}能确认「{subjects}」，还需核对保护条件、口播覆盖或成片质量'
                return allowed, result
            if len(allowed) == 1:
                result['summary'] = f'「{subjects}」由{preferred}确认，沿用已有筛选结果'
                return allowed, result
            result.update(applied=True, summary=f'{preferred}能确认「{subjects}」，近分时优先保留连续动作，再考虑素材重复')
            return [k], result
    if confirmed[0] != confirmed[1]:
        result['summary'] = '两稿各有动作取舍，请核对缺少的过程'
    elif len(confirmed[0]) != len(left):
        result['summary'] = '两稿均有动作尚未确认，建议回看'
    else:
        result['summary'] = '两稿均已确认所需动作'
    return allowed, result


def finish(unit, winner, content, review, section):
    """Verify the picked action survived composition. Keep failed attempts retryable."""
    before, after = windows(unit, winner['content']), windows(unit, content)
    data = dict(review or {})
    rows = data.get('items', [])
    need(len(rows) == len(before), '缺少动作择优记录')
    final = []
    for a, b, row in zip(before, after, rows, strict=True):
        need(all(row.get(field)==a[field] for field in ('start','end','text')), '动作择优区间变化')
        need(a['state'] != 'ok' or b['state'] == 'ok',
             f"第 {section} 段合成后无法确认入选动作「{a['text']}」，请复看")
        final.append(dict(row, final=STATUS[b['state']]))
    data['items'] = final
    return data
