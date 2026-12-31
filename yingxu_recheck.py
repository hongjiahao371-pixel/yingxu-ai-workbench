"""Read-only triage for protection decisions. Never re-rank or modify an edit."""
import argparse
import json
from collections import defaultdict
from pathlib import Path
from backend import revision_review as rr


def check_objects(schema, record, rules):
    report = record.get('report', record)
    if report.get('schema') != rr.digest(schema):
        raise ValueError('复核清单与报告不匹配')
    output = []
    for i, section in enumerate(report['sections']):
        sc = section.get('screening', {})
        results = []
        for c in sc.get('candidates', ()):
            if c.get('name') not in ('初剪', '复审'):
                continue
            hits = defaultdict(set)
            for e in c.get('content', {}).get('observations', ()):
                if e['status'] == 'uncertain':
                    continue
                for rule in rules:
                    if e['subject'] not in rule['exclude_scenes']:
                        continue
                    for word in rule['labels']:
                        if '已检出「' + word + '」' in e['text']:
                            hits[(word, e['subject'])].add(e['frame'])
            alerts = [dict(label=word, scene=scene, frames=sorted(ticks))
                      for (word, scene), ticks in hits.items() if len(ticks) >= 2]
            results.append(dict(name=c['name'], hash=c['hash'], conflicts=alerts, blocked=c['blocked']))
        if not any(t['conflicts'] for t in results):
            continue
        chosen = [t for t in results if t['name'] == sc.get('winner') and t['conflicts']]
        others = [t for t in results if not t['blocked'] and not t['conflicts']]
        output.append(dict(segment=i+1, chosen=sc['winner'], candidates=results,
                           review=others[0]['name'] if chosen and len(others)==1 else None))
    return output


def inspect(schema, record):
    report = record.get('report', record)
    if report.get('schema') != rr.digest(schema):
        raise ValueError('复核清单与报告不匹配')
    if not schema.get('content_bank', {}).get('rows'):
        raise ValueError('缺少视觉样本库')
    # Avoid overstating the role of examples grouped into the same class.
    groups = defaultdict(list)
    for row in schema['content_bank']['rows']:
        groups[row['name']].append(set(row['roles']))
    roles = {key: set.intersection(*values) for key, values in groups.items()}
    cases = []
    for i, (unit, section) in enumerate(zip(schema['units'], report['sections'], strict=True)):
        screen = section.get('screening', {})
        for candidate in screen.get('candidates', ()):
            result = candidate.get('content', {})
            for g in unit.get('sight', ()):
                if g['text'] not in result.get('missed', ()):
                    continue
                start, stop = g['range']
                inside = [t for t in result['observations'] if start <= t['frame'] < stop]
                same = [t for t in inside if roles.get(t['subject'], set()).intersection(g['roles'])]
                unsure = [t['frame'] for t in same if t['status'] == 'uncertain']
                clear = [t['frame'] for t in same if t['status'] == 'match']
                ambiguous = len(set(unsure + clear)) >= g.get('minimum', 2) and bool(unsure)
                conflict = any(t['status'] == 'conflict' for t in inside)
                if conflict:
                    guidance = '先查画面或图注冲突，保留拦截'
                elif ambiguous:
                    guidance = '首选类别多次吻合但把握不足，优先复看是否误拦'
                else:
                    guidance = '缺少足够的对应画面，复看动作起止'
                cases.append(dict(segment=i+1, candidate=candidate['name'], hash=candidate.get('hash'),
                    chosen=screen.get('winner') == candidate['name'], evidence=g['text'], range=[start,stop],
                    clear=clear, uncertain=unsure, priority_review=ambiguous and not conflict, guidance=guidance))
    return dict(scope='补充人工复看清单。段内帧号从 0 起算。未改变原稿、阈值、分数或选择。', cases=cases)


def main():
    p = argparse.ArgumentParser(description='映序 · 核对识别不足导致的保护提示')
    for key in ('schema','record','out'):
        p.add_argument('--'+key, type=Path, required=True)
    p.add_argument('--rules', type=Path)
    a = p.parse_args()
    def read(f):
        return json.loads(f.read_text('utf-8-sig'))
    schema, record = read(a.schema), read(a.record)
    result = inspect(schema, record)
    if a.rules:
        result['objects'] = check_objects(schema, record, read(a.rules))
    with a.out.open('x',encoding='utf-8') as fp:
        json.dump(result, fp, ensure_ascii=False, indent=2)
    print('需复看',len(result['cases']),'处，优先复看',sum(c['priority_review'] for c in result['cases']),'处')


if __name__ == '__main__':
    main()