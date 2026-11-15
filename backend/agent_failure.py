"""Bounded recovery facts after a failed atomic narration batch; never retry it."""
import json
from . import core


def narration_recovery(run, call):
    function = call.get('function') or {}
    if function.get('name') != 'narration_patch' or run.get('scope') != 'full':
        return None
    try:
        args = json.loads(function.get('arguments', '{}'))
        if not isinstance(args, dict) or args.get('project_id') != run['project_id']:
            return None
        operations = args.get('operations')
        if not isinstance(operations, list):
            return None
        project = core.get_project(run['project_id'])
        takes = (project.get('narration_draft') or {}).get('takes', [])
        existing = {t['take_id'] for t in takes}
        requested = []; omitted = False
        for op in operations:
            if not isinstance(op, dict):
                continue
            nested = op.get('take') if isinstance(op.get('take'), dict) else {}
            for tid in (op.get('take_id'), nested.get('take_id'), op.get('after_take_id')):
                if isinstance(tid, str) and len(tid)>100:
                    omitted = True
                    continue
                if isinstance(tid, str) and tid and tid not in requested:
                    requested.append(tid)
        expected = args.get('expected_revision')
        unchanged = type(expected) is int and expected == project['revision']
        return {
            'project_id': project['id'], 'current_revision': project['revision'],
            'revision_unchanged_since_expected': unchanged,
            'saved_take_count': len(takes),
            'requested_take_state': [{'take_id': tid, 'exists_in_saved_draft': tid in existing} for tid in requested[:40]],
            'requested_take_state_truncated': omitted or len(requested) > 40,
            'next_read': {'name': 'narration_read', 'arguments': {
                'project_id': project['id'], 'section': 'draft_overview', 'offset': 0, 'limit': 20}},
            'instruction': ('工程仍是提交前版本，本批操作均未保存。' if unchanged else
                            '当前版本与提交的预期版本不同，不能推断本次是否写入。') +
                '批次先整体校验才保存，不会逐项保存。以上存在性来自当前已保存草案，失败请求中新增的编号不能当作已存在。先重新读取草案，再按实际编号修订；不要直接重放或删除未保存选段。'
        }
    except Exception:
        # Recovery context must never replace the original failure or expose another project.
        return None
