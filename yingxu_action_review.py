"""Read-only review of unresolved actions after 0.37 or 0.38 candidate selection."""
from pathlib import Path
import argparse
import json
from backend import action_comparison
from backend.revision_review import digest


def _unresolved37(item, goal):
    question = '动作时长或置信不足，请人工核对' + goal['text']
    return (goal['text'] in item['missed']
            or any(e['frame'] == goal['range'][0] and e['text'] == question for e in item['flags']))


def _states(unit, content):
    samples = content.get('samples', 0)
    if type(samples) is not int or samples < 0:
        raise ValueError('动作复核样本数无效')
    rows = action_comparison.windows(unit, content)
    # Empty content banks carry no observations, even if a stale result says "ok".
    return [row['state'] if samples else 'review' for row in rows]


def inspect(schema, report):
    try:
        return _inspect(schema, report)
    except (AttributeError, KeyError, IndexError, TypeError) as exc:
        raise ValueError(f'动作复核清单或报告格式不符，{exc}') from exc


def _inspect(schema, report):
    if (schema.get('edition') not in (37,38,39,40,41,42,43,44,45,46,47) or report.get('engine') != '0.'+str(schema['edition'])
            or not report.get('verified') or report.get('schema') != digest(schema)
            or not report.get('video')):
        raise ValueError('需要与清单匹配、已完成合成验证的 0.37 至 0.47 报告')
    roles = {}
    for ref in (schema.get('content_bank') or {}).get('rows', []):
        roles.setdefault(ref['name'], set()).update(ref['roles'])
    if len(schema['units']) != len(report['sections']):
        raise ValueError('成片与清单段数不符')
    pending = []
    modern = schema['edition'] in (38,39,40,41,42,43,44,45,46,47)
    for num, (unit, row) in enumerate(zip(schema['units'], report['sections']), 1):
        review = row['screening']
        final = review['final']
        if final['hash'] != report['video'] or final['blocked']:
            raise ValueError('成片指纹不一致或合成未通过')
        candidates = review['candidates']
        if len(candidates) != 2 or sum(c['name'] == review['winner'] for c in candidates) != 1:
            raise ValueError('候选记录不完整')
        other = next(c for c in candidates if c['name'] != review['winner'])
        content = final['content']
        goals = [g for g in unit.get('sight', []) if g.get('sequence')]
        if modern:
            current = _states(unit, content)
            alternative = _states(unit, other['content'])
            # A run in one interval cannot compensate for losing a different
            # confirmed interval, even when the two goals have the same label.
            preserves = all((old != 'ok' or new == 'ok') and (new != 'short' or old == 'short')
                            for old, new in zip(current, alternative, strict=True))
        for index, goal in enumerate(goals):
            a, b = goal['range']
            if modern:
                if current[index] == 'ok':
                    continue
            elif not _unresolved37(content, goal):
                continue
            issue = dict(section=num, frame=a, action=goal['text'], chosen=review['winner'],
                         status='回看当前镜头', compare=None)
            pending.append(issue)
            alt = other['content']
            if modern:
                issue.update(end=b, reason=action_comparison.STATUS[current[index]]
                             if content.get('samples') else '没有可用样本，请人工核对')
                if (alternative[index] != 'ok' or not preserves or review['guard']
                        or unit.get('locked') or not action_comparison.safe_upgrade(other, final)):
                    continue
            elif (other['blocked'] or alt['conflicts'] or other['penalty'] > final['penalty']
                    or not alt['samples'] or _unresolved37(alt, goal) or review['guard']
                    or not set(content['cue_hits']).issubset(alt['cue_hits'])
                    or not set(alt['missed']).issubset(content['missed'])):
                continue
            for run in alt['temporal']['runs']:
                start, end = max(a, run['start']), min(b, run['end'])
                if (run['confirmed'] and run['active'] and run['clear'] > 0
                        and end - start - 1 >= goal.get('duration', .34) * schema['fps']
                        and roles.get(run['subject'], set()).intersection(goal['roles'])):
                    issue.update(status='另一稿有连续动作，请并排核对',
                                 compare=dict(name=other['name'], sha256=other['hash'],
                                              start=start, end=end, subject=run['subject']))
                    break
    return dict(video=report['video'], pending=pending, modified=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='复看暂缓确认的动作，保留已选方案')
    for opt in ('schema', 'record', 'out'):
        parser.add_argument('--'+opt, type=Path, required=True)
    args = parser.parse_args()
    try:
        raw = json.loads(args.record.read_text('utf-8-sig'))
        if not isinstance(raw, dict):
            raise ValueError('动作复核报告格式不符')
        result = inspect(json.loads(args.schema.read_text('utf-8-sig')), raw.get('report', raw))
        with args.out.open('x', encoding='utf8') as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print('待复看', len(result['pending']), '项')
    except (KeyError, ValueError, OSError, TypeError) as exc:
        parser.error(str(exc))
