"""One-model continuation from actual unfinished production state, not a completion claim.

Only full runs with an explicit export target or unlimited delivery qualify. A model that repeatedly
summarizes without advancing remains reviewable instead of spending forever.
No calls are replayed, and no network/service failure is retried here.
"""
from . import core


def nudge(run, project, workflow):
    export_target=run.get('completion_target')=='export'
    checks=run.get('finish_checks',{}) if export_target else {}
    pending=checks.get('pending',[]) if checks.get('revision')==project['revision'] else []
    if (run.get('scope')!='full'
            or (not export_target and (run.get('request_limit') is not None or not run.get('delivery_directory')))
            or (not pending and (workflow.get('stage') not in ('editing','ready_to_render')
                                 or not workflow.get('next_steps')))):
        return None
    # Read-only calls and model-written progress notes do not change this token.
    # A real edit/new export can justify another continuation; not a new summary.
    token=[project['revision'],[e['id'] for e in project.get('exports',[])],
           (project.get('voice_compilation') or {}).get('id'),
           [[t['key'],t['complete'],t.get('read',0),t.get('next')] for t in checks.get('tasks',[])],
           (checks.get('dispositions') or {}).get('counts'),
           (checks.get('dispositions') or {}).get('snapshot'),
           {k:(checks.get('sequence_review') or {}).get(k) for k in ('binding','reviewed','flagged_count')}]
    old=run.get('unfinished_continuation') or {}
    attempts=old.get('attempts',0) if old.get('token')==token else 0
    if attempts>=2:
        run['continuation_stalled']=True
        return None
    run.pop('continuation_stalled',None)
    run['unfinished_continuation']={'token':token,'attempts':attempts+1}
    return {'role':'user','content':core.dump({
        'execution_checkpoint':True,'project_id':project['id'],'revision':project['revision'],
        'actual_stage':workflow['stage'],'unfinished_steps':workflow['next_steps'][:5],
        'unread_diagnostics':pending,'diagnostic_scope':checks.get('scope'),
        'problem_dispositions':checks.get('dispositions'),
        'instruction':'当前完整交付任务未完成，以上状态来自实际工程。请继续使用工具完成仍可执行的剪辑/准备/导出步骤，不能仅汇报计划就结束。先核对当前状态，勿重放已成功操作。未知产品、待回听、缺失信息应保留并明确报告，不能篡改检查、忽略错误或虚称通过；若确实无法继续，说明具体缺口。此提示不增加授权范围或请求额度。'
    })}
