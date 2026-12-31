"""The same read-only editorial brief for the Core, Full and embedded agents."""
from __future__ import annotations

import json
from . import core, edit_advice

PAGE_CHARS = 12_000


def _size(value):
    # The CLI adds indentation, whereas MCP and the embedded history use core.dump.
    return len(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2)) + 1


def _pick(row, keys):
    return {key: row[key] for key in keys if key in row}


def _excerpt(text, size):
    return text if len(text) <= size else text[:size] + '…'


def _entry(row, references, *, tight=False):
    item = _pick(row, ('index', 'caption_index', 'start', 'end', 'text', 'at',
                       'state', 'title', 'action', 'section', 'need', 'fit_seconds'))
    if tight and len(row['text']) > 240:
        # Only used when even one row overflows. The original caption remains
        # addressable by its real index (not the sorted position in this brief).
        item.update(text=_excerpt(row['text'], 240), text_truncated=True,
                    text_chars=len(row['text']), full_text='captions(offset=caption_index, limit=1)')
    item['shots'] = [_pick(s, ('scene_id', 'asset_id', 'locked')) for s in row['shots']]
    lead = row['expected']
    item['expected'] = None
    if lead:
        hit = _pick(lead, ('term', 'begin', 'end', 'expected', 'evidence'))
        hit.update(detail=_excerpt(lead['detail'], 70), reference=references.get(lead['term']))
        item['expected'] = hit
    # Preserve descriptions as well as onscreen text; the first label alone
    # may identify only one panel in a split screen.
    ev = row['evidence']
    if len(ev) > 2:
        primary = next((e for e in ev if lead and e['kind'] == lead['evidence']
                        and e['text'].startswith(lead['detail'])), ev[0])
        secondary = next((e for e in ev if e['kind'] != primary['kind']), ev[1] if primary is ev[0] else ev[0])
        ev = [primary, secondary]
    item['evidence'] = [dict(scene_index=e['scene_index'], kind=e['kind'],
                             text=_excerpt(e['text'], 24 if tight else 100)) for e in ev]
    item['alternatives'] = []
    for clip in row['alternatives']:
        alt = _pick(clip, ('asset_id', 'kind', 'source_in', 'source_out', 'evidence', 'cautions'))
        alt['detail'] = _excerpt(clip['detail'], 24 if tight else 90)
        if clip['observed_at'] is not None:
            alt['observed_at'] = clip['observed_at']
        item['alternatives'].append(alt)
    return item


def _sections(score, mix, indexes):
    levels = mix.get('sections', [])
    result = []
    for idx in sorted(indexes):
        section = _pick(score['sections'][idx], ('start', 'end', 'title', 'energy', 'action', 'music_pct'))
        section['index'] = idx
        if mix.get('available') and idx < len(levels):
            section['suggested_db'] = levels[idx]['db']
        result.append(section)
    return result


def page(p, args):
    """Use a shared cursor for two ordered arrays, even when one runs out."""
    if 'kind' in args or 'has_observations' in args:
        raise ValueError('剪辑判断只支持用 query 指定主体和别称')
    start = int(args.get('offset', 0))
    limit = int(args.get('limit', 50))
    query = args.get('query', '')
    data = edit_advice.read(p['id'], {'term': query})
    if data['revision'] != p['revision']:
        raise ValueError('工程版本已变化，请从第一批重新读取剪辑判断')
    rows = data['rows']
    extras = data.get('extra_checks', [])
    score = data.get('score') or {}
    mix = data['mix']
    references = {term['name']: term.get('reference') for term in data['terms']}
    brief = _pick(data, ('revision', 'available', 'reason', 'duration', 'counts', 'outside',
                         'early_shots', 'shot_count', 'gaps', 'candidates'))
    brief.update(project_id=p['id'], cut_locks=p.get('cut_locks') or {}, query=query,
                 offset=start, total=len(rows), extra_total=len(extras),
                 items=[], extra_checks=[], next_offset=None, extra_next_offset=None,
                 score=dict(total=len(score.get('sections', [])), sections=[],
                            coverage_label=score.get('coverage_label')),
                 mix=_pick(mix, ('available', 'current', 'active', 'reason')),
                 scope='仅按定时字幕和已有画面线索判断，需抽帧复核。候选入出点是素材秒数，at 是时间线秒数。'
                       'section 对应本页 score.sections 的 index，强度是建议。遵守 cut_locks 与试听保护。',
                 paging='items 为字幕，extra_checks 为额外插镜。沿用 query，按 next_offset 续读，'
                        '为空时改用 extra_next_offset，两者都为空才结束。revision 改变须重读。')
    indexes = set()
    for i in range(start, min(start + limit, max(len(rows), len(extras)))):
        pair = {k: values[i] for k, values in (('items', rows), ('extra_checks', extras))
                if i < len(values)}
        indexes.update(r['section'] for r in pair.values() if r['section'] is not None)
        candidate = dict(brief, score=dict(brief['score'], sections=_sections(score, mix, indexes)),
                         next_offset=i+1 if i+1 < len(rows) else None,
                         extra_next_offset=i+1 if i+1 < len(extras) else None)
        for tight in (False, True):
            for key, row in pair.items():
                candidate[key] = brief[key] + [_entry(row, references, tight=tight)]
            if _size(candidate) <= PAGE_CHARS:
                break
            if i > start:
                return brief
        else:
            raise ValueError('单条镜头数据超长，请按编号读取字幕和时间线详情')
        brief = candidate
    return brief
