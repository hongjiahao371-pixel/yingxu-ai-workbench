"""Persistent, input-bound dispositions; never a perceptual quality certificate.

Candidates cannot be marked "fixed". A fresh diagnostic must stop detecting
them. Deferred findings remain visible and block delivery, without forcing
an agent to invent evidence or edit protected content merely to finish.
"""
import json
from . import core

SCOPE = ('记录逐项判断及依据，不证明候选一定是错误，也不代表全片看过或听审通过。'
         '待复核仍是未解决；重新检查不再检出仅说明本项诊断变化，不等于修复质量验收。')
STATUSES = ('needs_fix', 'deferred', 'not_an_error')
ACTIONABLE = ('unreviewed', 'needs_recheck', 'needs_fix')


def requires_original_audio(check, candidate):
    return (check in ('verification_issues', 'verification_gaps', 'mix')
            or candidate.get('kind') == 'caption_text_candidate')


def path(pid):
    return core.project_dir(pid) / 'diagnostic_review.json'


def state(pid):
    file = path(pid)
    return json.loads(file.read_text('utf8')) if file.is_file() else {'revision': 0, 'records': []}


def current_groups(p):
    from .agent_finish_checks import catalog
    latest = next((e for e in reversed(p.get('exports', []))
                   if e.get('kind') == '完整成片' and e['revision'] == p['revision']), None)
    return catalog(p, {'latest_export': latest})


def view(p, groups=None, saved=None):
    from .agent_finish_checks import digest
    groups = current_groups(p) if groups is None else groups
    saved = state(p['id']) if saved is None else saved
    previous = {r['id']: r for r in saved['records']}
    items = []
    latest = next((e for e in reversed(p.get('exports', []))
                   if e.get('kind') == '完整成片' and e['revision'] == p['revision']), None)
    artifact = None
    if latest:
        from .production import stamp
        try:
            artifact = [latest['id'], stamp(latest['path'])]
        except OSError:
            artifact = [latest['id'], 'missing']
    for g in groups:
        if not g['ready']:
            continue
        for ident, candidate in zip(g['ids'], g['rows']):
            ident = g['key'] + ':' + ident
            old = previous.get(ident)
            binding = g['binding']
            if candidate.get('kind') == 'shot_product_candidate':
                binding = digest([binding, p['revision'], artifact])
            unsupported_dismissal = (old and old['status'] == 'not_an_error'
                                     and requires_original_audio(g['key'], candidate))
            valid = old and old['binding'] == binding and not unsupported_dismissal
            item = {'id': ident, 'check': g['key'], 'label': g['label'],
                    'binding': binding, 'source_binding': g['binding'], 'candidate': candidate,
                    'status': old['status'] if valid else 'needs_recheck' if old else 'unreviewed'}
            if old:
                item['decision'] = {k: old[k] for k in ('status', 'note', 'evidence', 'created', 'project_revision')}
                item['decision_current'] = bool(valid)
                if unsupported_dismissal:
                    item['recheck_reason'] = '旧判断仅据文字排除了口播相关差异，需要核对原音；不修改或超出本轮范围不等于没有错误。'
            if g['key'] == 'export_scan':
                item['required_frame_seconds'] = scan_frames(p, candidate)
            items.append(item)
    ids = {x['id'] for x in items}
    ready = {g['key']: g for g in groups if g['ready'] and g.get('disposition_ready', True)}
    history = []
    for ident, old in previous.items():
        if ident in ids:
            continue
        g = ready.get(old['check'])
        status = ('no_longer_detected' if g and old['binding'] != g['binding'] else 'awaiting_check')
        history.append({**old, 'previous_status': old['status'], 'status': status})
    token = digest({'project_id': p['id'], 'revision': p['revision'],
                    'groups': [{k: v for k, v in g.items() if k != 'rows'} for g in groups],
                    'bindings': [[x['id'], x['binding']] for x in items]})
    return {'revision': p['revision'], 'review_revision': saved['revision'],
            'snapshot': token, 'items': items, 'history': history,
            'unavailable': [g for g in groups if not g['ready'] or not g.get('disposition_ready', True)]}


def summarize(p, data):
    counts = {key: sum(x['status'] == key for x in data['items'])
              for key in (*ACTIONABLE, *STATUSES[1:])}
    pending = sum(counts[k] for k in ACTIONABLE)
    historical_open = [x for x in data['history'] if x['status'] == 'awaiting_check'
                       and x['previous_status'] != 'not_an_error']
    next_step = None
    if pending:
        next_step = {'tool': 'diagnostic_read', 'arguments': {
            'project_id': p['id'], 'status': 'actionable', 'offset': 0, 'limit': 5}}
    return {'revision': p['revision'], 'review_revision': data['review_revision'],
            'snapshot': data['snapshot'], 'total': len(data['items']), 'counts': counts,
            'actionable': pending, 'deferred': counts['deferred'],
            'awaiting_check': len(historical_open),
            'no_longer_detected': sum(x['status'] == 'no_longer_detected' for x in data['history']),
            'checks_unavailable': len(data['unavailable']),
            'triage_complete': not pending and not data['unavailable'] and not historical_open,
            'unresolved': pending + counts['deferred'] + len(historical_open),
            'next': next_step, 'scope': SCOPE, 'quality_accepted': False}


def summary(p, groups=None):
    return summarize(p, view(p, groups))


def read(args):
    p = core.get_project(args['project_id'])
    data = view(p)
    rows = data['history'] if args.get('section') == 'history' else data['items']
    if args.get('check'):
        rows = [x for x in rows if x['check'] == args['check']]
    status = args.get('status', 'all')
    if status != 'all':
        rows = [x for x in rows if x['status'] in ACTIONABLE] if status == 'actionable' else [x for x in rows if x['status'] == status]
    start = args.get('offset', 0)
    end = start + args.get('limit', 5)
    return {k: data[k] for k in ('revision', 'review_revision', 'snapshot', 'unavailable')} | {
        'summary': summarize(p, data), 'total': len(rows), 'items': rows[start:end],
        'next_offset': end if end < len(rows) else None, 'scope': SCOPE}


def scan_frames(p, candidate):
    fps = p.get('fps', 30)
    a, b = candidate['start'], candidate['end']
    if candidate.get('kind') in ('flash', 'jump'):
        return [max(0, a - 1 / fps), a, b]
    return [a, (a + b) / 2, max(a, b - 1 / fps)]


def validate_evidence(p, item, update):
    """No audio dismissal without hearing; visual dismissals bind real frames."""
    note, evidence = update.get('note', '').strip(), update.get('evidence', '').strip()
    if len(note) < 8 or len(evidence) < 8:
        raise ValueError('每条候选都需要具体判断及依据（各至少 8 个字符），不能只填已检查或已修复')
    if update['status'] != 'not_an_error':
        return
    if requires_original_audio(item['check'], item['candidate']):
        raise ValueError('口播差异、漏句或字幕中文措辞差异不能仅凭文字认定无误；不修改或超出本轮范围不等于没有错误。可返修后重新核对，或保留 deferred 待复核')
    visual = item['check'] == 'export_scan' or item['candidate'].get('kind') == 'shot_product_candidate'
    if not visual:
        return
    from . import delivery
    ids = update.get('evidence_ids', [])
    proofs = [x for x in delivery.state(p['id'])['evidence']
              if x['id'] in ids and x['kind'] == 'frame' and delivery.evidence_current(p, x)]
    latest = next((e for e in reversed(p['exports']) if e.get('kind') == '完整成片' and e['revision'] == p['revision']), None)
    proofs = [x for x in proofs if latest and delivery.same_render_family(p, x['export_id'], latest['id'])]
    times = [delivery.entry(p, x['export_id']).get('start', 0) + x['start'] for x in proofs]
    row = item['candidate']
    if item['check'] == 'export_scan':
        needed = scan_frames(p, row)
        if not all(any(abs(t - wanted) < .51 / p.get('fps', 30) for t in times) for wanted in needed):
            raise ValueError('画面扫描候选需提取当前导出的前、中、后对应帧；使用 required_frame_seconds，不可拿单帧关闭时序问题')
    elif not any(row.get('start', 0) <= t <= row.get('end', row.get('start', 0)) for t in times):
        raise ValueError('镜头对应候选需要当前导出相应区间的实际画面依据')


def update(args):
    pid = args['project_id']
    with core.TASK_LOCK, core.LOCK:
        core.ensure_idle(pid)
        p = core.get_project(pid)
        if p['revision'] != args['expected_revision']:
            raise ValueError('工程版本已变化，请重新读取候选')
        saved = state(pid)
        if saved['revision'] != args['expected_review_revision']:
            raise ValueError('问题处理记录已变化，请重新读取')
        data = view(p, saved=saved)
        if data['snapshot'] != args['snapshot']:
            raise ValueError('检查依据已变化，请重新读取；旧检查不能用于新音轨或新导出')
        current = {x['id']: x for x in data['items']}
        updates = args['items']
        if not 1 <= len(updates) <= 10 or len({x['id'] for x in updates}) != len(updates):
            raise ValueError('一次处理 1–10 条不同候选')
        records = []
        for item in updates:
            if item['id'] not in current:
                raise ValueError('候选编号不存在或已失效；修改字幕或重跑检查后须重新 diagnostic_read 获取当前 id 和 snapshot，不能保存旧编号。')
            if item['status'] not in STATUSES:
                raise ValueError('状态无效；不支持手写 fixed/已修复，须修改后重新检查')
            row = current[item['id']]
            validate_evidence(p, row, item)
            record = {'id': row['id'], 'check': row['check'], 'binding': row['binding'],
                      'candidate': row['candidate'], 'project_revision': p['revision'],
                      'status': item['status'], 'note': item['note'].strip(),
                      'evidence': item['evidence'].strip(), 'evidence_ids': item.get('evidence_ids', [])}
            old = next((r for r in reversed(saved['records']) if r['id'] == row['id']), None)
            # Repeating the same assertion must not reset the no-progress guard.
            if old and all(old.get(k) == v for k, v in record.items() if k != 'project_revision'):
                continue
            records.append({**record, 'created': core.now()})
        if records:
            saved['records'].extend(records)
            saved['revision'] += 1
            core.write_json(path(pid), saved)
        return {'revision': p['revision'], 'review_revision': saved['revision'],
                'recorded': len(records), 'summary': summarize(p, view(p, saved=saved)), 'scope': SCOPE}
