"""Artifact-bound diagnostic read coverage, never an assertion of editorial quality.

The model can finish a render while forgetting entire diagnostic pages. Record
only complete tool results returned to the Agent; a summary, stale result,
or truncated archive does not count as reading the missing candidates.
"""
import hashlib
from . import core, content_audit, sound_coverage


SCOPE = '仅记录 Agent 已取得的当前完整检查结果，不证明模型理解、候选已解决、全片看过或听审通过。'


def digest(value):
    return hashlib.sha256(core.dump(value).encode()).hexdigest()


def music_binding(p):
    return digest({k: p.get(k) for k in ('scenes', 'listening', 'sound_design',
        'suspended_sound_design', 'music', 'music_db', 'sfx_db', 'audio_mode', 'mix_path', 'score_automation')})


def remember(run, name, args, result, project, step=None):
    """Called after result_message; archived payloads need complete journal reads."""
    from . import agent_history
    if not isinstance(result, dict) or result.get('error'):
        return
    if name == 'agent_history_read' and args.get('section') == 'result':
        archive = run.get('diagnostic_archives', {}).get(str(args.get('step')))
        if not archive or result.get('run_id') != run.get('id'):
            return
        start = args.get('char_offset', 0)
        expected = archive['text'][start:start + len(result.get('text', ''))]
        if result.get('text') != expected or result.get('total_chars') != len(archive['text']):
            return
        spans = sorted([*archive['ranges'], [start, start + len(expected)]])
        merged = []
        for lo, hi in spans:
            if merged and lo <= merged[-1][1]:merged[-1][1] = max(merged[-1][1], hi)
            else:merged.append([lo, hi])
        archive['ranges'] = merged
        if merged and merged[0] == [0, len(archive['text'])]:
            for receipt in archive.get('receipts', [archive]):
                store_read(run, receipt['key'], receipt['binding'], receipt['ids'])
            del run['diagnostic_archives'][str(args['step'])]
        return
    if name == 'diagnostic_read':
        if args.get('section', 'issues') != 'issues':
            return
        receipts = {}
        for row in result.get('items', []):
            key, binding = row['check'], row['source_binding']
            receipts.setdefault((key, binding), {'key': key, 'binding': binding, 'ids': []})['ids'].append(row['id'].split(':', 1)[1])
        serialized = core.dump(agent_history.redact(result))
        if len(serialized) > agent_history.INLINE_RESULT_LIMIT:
            if step is not None and receipts:
                run.setdefault('diagnostic_archives', {})[str(step)] = {
                    'receipts': list(receipts.values()), 'text': serialized, 'ranges': [[0, 10000]]}
        else:
            for receipt in receipts.values():
                store_read(run, receipt['key'], receipt['binding'], receipt['ids'])
        return
    key = binding = None
    rows = result.get('items', [])
    if name == 'content_audit' and args.get('basis', 'timeline') == 'timeline':
        if args.get('section', 'issues') not in ('issues', 'summary'):
            return
        key, binding = 'content', result.get('signature')
        # A filtered summary does not deliver any of its candidates.
        rows = [] if args.get('section') == 'summary' else rows
        ids = [r['candidate_id'] for r in rows]
    elif name == 'sound_read' and args.get('section') == 'coverage':
        key, binding = 'music', music_binding(project)
        ids = [digest(r) for r in rows]
    elif name == 'sound_read' and args.get('section') == 'mix_checks':
        if not result.get('current'):return
        key, binding = 'mix', digest([result['binding'], result['created']])
        ids = [digest(r) for r in rows]
    elif name == 'narration_read' and args.get('section') in ('verification_issues', 'verification_gaps'):
        if not result.get('current'):
            return
        from . import narration_verification as nv
        current = nv.read({'project_id': project['id']})
        if not current.get('current'):
            return
        key, binding = args['section'], digest([current['binding'], current['created']])
        ids = [digest(r) for r in rows]
    elif name == 'export_scan_read':
        if not result.get('file_current') or not result.get('project_current'):
            return
        key, binding = 'export_scan', digest([args['export_id'], result['sha256'], result.get('version')])
        ids = [digest(r) for r in rows]
    else:
        return
    if not binding:
        return
    serialized = core.dump(agent_history.redact(result))
    if len(serialized) > agent_history.INLINE_RESULT_LIMIT:
        if step is not None:
            run.setdefault('diagnostic_archives', {})[str(step)] = {
                'key': key, 'binding': binding, 'ids': ids, 'text': serialized,
                'ranges': [[0, 10000]]}  # The journal sends exactly this excerpt.
        return
    store_read(run, key, binding, ids)


def store_read(run, key, binding, ids):
    state = run.setdefault('diagnostic_reads', {})
    old = state.get(key, {})
    seen = set(old.get('seen', [])) if old.get('binding') == binding else set()
    seen.update(ids)
    state[key] = {'binding': binding, 'seen': sorted(seen)}


def catalog(p, workflow):
    """Current diagnostic inputs shared by read coverage and disposition tracking."""
    from . import narration_verification as nv, narration_coverage, export_scan
    import json
    groups = []

    def group(key, label, binding, rows, tool, args):
        groups.append({'key': key, 'label': label, 'binding': binding, 'rows': rows,
            'ids': [x['candidate_id'] if key == 'content' else digest(x) for x in rows],
            'tool': tool, 'args': args, 'ready': True})

    audit = content_audit.analyze(p)
    if audit['available']:
        group('content', '文稿、字幕与镜头对应', audit['signature'], audit['issues'],
              'content_audit', {'basis': 'timeline', 'section': 'issues'})
    if p.get('scenes'):
        music = sound_coverage.report(p)
        group('music', '配乐覆盖与试听留白', music_binding(p), music['gaps'], 'sound_read', {'section': 'coverage'})
        groups[-1]['disposition_ready'] = music['gap_count'] is not None
    if p.get('voice_compilation'):
        current = nv.read({'project_id': p['id']})
        if not current.get('current'):
            groups.append({'key': 'narration_verify', 'label': '重新识别实际剪后口播', 'ready': False,
                'next': {'tool': 'run_job', 'arguments': {'project_id': p['id'], 'kind': 'narration_verify'}}})
        else:
            data = json.loads(nv.destination(p).read_text('utf8'))
            binding = digest([current['binding'], current['created']])
            for key, label, rows in (
                ('verification_issues', '口播重录与文字差异', data['issues']),
                ('verification_gaps', '文稿漏句候选', narration_coverage.candidates(p, data))):
                group(key, label, binding, rows, 'narration_read', {'section': key})
    if (p.get('production') or {}).get('origin') == 'workbench' and p.get('audio_mode') != 'mixed':
        from . import mix_verification as mv
        current = mv.read({'project_id': p['id'], 'limit': 1})
        if not current.get('current'):
            groups.append({'key':'mix','label':'实际口播、配乐与音效分轨检查','ready':False,
                'next':{'tool':'run_job','arguments':{'project_id':p['id'],'kind':'mix_check'}}})
        else:
            data=json.loads(mv.destination(p).read_text('utf8'))
            group('mix','实际混音电平候选',digest([current['binding'],current['created']]),
                  data['issues'],'sound_read',{'section':'mix_checks'})
    latest = workflow.get('latest_export')
    if latest:
        scan = export_scan.read({'project_id': p['id'], 'export_id': latest['id'], 'limit': 1})
        if not scan.get('file_current') or not scan.get('project_current'):
            groups.append({'key': 'export_scan', 'label': '实际成片黑帧、闪帧及静止检查', 'ready': False,
                'next': {'tool': 'run_job', 'arguments': {'project_id': p['id'], 'kind': 'export_scan', 'export_id': latest['id']}}})
        else:
            data = json.loads(export_scan.path(p['id'], latest['id']).read_text('utf8'))
            group('export_scan', '实际成片扫描候选', digest([latest['id'], scan['sha256'], scan.get('version')]),
                  data['candidates'], 'export_scan_read', {'export_id': latest['id']})
    return groups


def report(run, p, workflow):
    from . import diagnostic_review
    from . import sequence_review
    tasks = []
    state = run.get('diagnostic_reads', {})

    def page(key, label, binding, ids, tool, args):
        old = state.get(key, {})
        seen = set(old.get('seen', [])) if old.get('binding') == binding else set()
        unread = [i for i, value in enumerate(ids) if value not in seen]
        complete = old.get('binding') == binding and not unread
        next_read = {'tool': tool, 'arguments': {'project_id': p['id'], **args,
                     'offset': unread[0] if unread else 0, 'limit': 5}}
        for step, archive in run.get('diagnostic_archives', {}).items():
            if not any(r['key'] == key and r['binding'] == binding for r in archive.get('receipts', [archive])):continue
            offset = archive['ranges'][0][1]
            next_read = {'tool': 'agent_history_read', 'arguments': {
                'project_id': p['id'], 'run_id': run['id'], 'section': 'result',
                'step': int(step), 'char_offset': offset}}
            break
        tasks.append({'key': key, 'label': label, 'complete': complete,
            'total': len(ids), 'read': len(ids) - len(unread),
            'next': None if complete else next_read})

    groups = catalog(p, workflow)
    for g in groups:
        if not g['ready']:
            tasks.append({k: v for k, v in g.items() if k != 'ready'} | {'complete': False})
        else:
            page(g['key'], g['label'], g['binding'], g['ids'], g['tool'], g['args'])
    latest = workflow.get('latest_export')
    dispositions = diagnostic_review.summary(p, groups)
    pending = [t['next'] for t in tasks if not t['complete']]
    if dispositions['next']:
        pending.append(dispositions['next'])
    sequence=sequence_review.coverage(p)
    if latest and run.get('allow_vision') and (not sequence.get('complete') or sequence.get('flagged_count')):
        pending.append({'tool':'sequence_read','arguments':{'project_id':p['id'],'section':'summary'}})
    return {'revision': p['revision'], 'export_id': latest['id'] if latest else None,
        'complete': all(t['complete'] for t in tasks), 'tasks': tasks,
        'pending': pending, 'scope': SCOPE, 'dispositions': dispositions,
        'sequence_review':sequence, 'full_visual_review': False, 'full_audio_review': False}
