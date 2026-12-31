"""Opt-in, reversible attenuation on independent music, before final mix."""
import copy
import hashlib
from pathlib import Path
import numpy as np
from . import core, score_plan


def _basis(p):
    # Picture-only edits are fine. Changes to cue positions, shot boundaries or
    # the underlying music invalidate the suggested gain moves.
    plan=(p.get('sound_design') or {}).get('music',{'mode':'selected'})
    data=[p.get('fps'),p.get('audio_mode'),p.get('timing_estimated'),p.get('listening',[]),
          [s['frames'] for s in p.get('scenes',[])],
          [[c.get(k) for k in ('start','end','text')] for c in p.get('captions',[])],plan]
    paths=[]
    if plan.get('mode')=='selected' and p.get('music'):
        paths=[p['music']]
    elif plan.get('mode')=='segments':
        assets={a['id']:a for a in p.get('assets',[])}
        paths=[assets.get(s['asset_id'],{}).get('path') for s in plan.get('segments',[])]
    try:
        data.append([core.fingerprint(f) for f in dict.fromkeys(paths)])
    except (OSError,TypeError,ValueError):
        return None
    return hashlib.sha256(core.dump(data).encode()).hexdigest()


def valid(p):
    curve=p.get('score_automation') or {}
    return bool(curve.get('basis') and curve['basis']==_basis(p))


def describe(p,score):
    active=bool(p.get('score_automation'))
    reason=''
    if p.get('production'):reason='精剪声音已锁定，返回普通时间线后再调整。'
    elif p.get('timing_estimated') or not p.get('captions'):reason='需要准确的带时间字幕。'
    elif not p.get('scenes'):reason='先完成镜头编排。'
    elif p.get('audio_mode')=='mixed':reason='成品混音无法单独调整配乐。'
    elif score['coverage_state']!='planned':reason=score['coverage_label']+'。请先在声音工作台确认独立配乐。'
    elif not _basis(p):reason='配乐文件暂不可用。'
    sections=[]
    for s in score['sections']:
        # Preserve the mixer's complete silence during listening windows.
        # The score describes relative intensity; convert it into a conservative
        # level adjustment, never amplification or a hard cut.
        trim=0 if s['kind'] in ('listen','break') or not s['music_pct'] else min(6.,max(0.,(62-s['energy'])*.11))
        sections.append(dict(start=s['start'],end=s['end'],db=round(-trim,1)))
    if not reason and not any(s['db']<0 for s in sections):reason='现有配乐区间无需额外压低。'
    return dict(active=active,current=active and valid(p),available=not reason,reason=reason,
                removable=active and not p.get('production'),sections=sections)


def apply(pid,body):
    if (not isinstance(body,dict) or set(body)-{'expected_revision','action','dry_run','check_id'}
            or body.get('action') not in ('enable','disable') or type(body.get('expected_revision')) is not int
            or type(body.get('dry_run',True)) is not bool):
        raise ValueError('配乐调整参数无效')
    with core.TASK_LOCK,core.LOCK:
        core.ensure_idle(pid)
        p=core.get_project(pid)
        if p['revision']!=body['expected_revision']:raise ValueError('工程已变化，请重新分析')
        if p.get('production'):raise ValueError('精剪声音已锁定')
        change=body['action']=='enable'
        q=copy.deepcopy(p)
        if change:
            desc=describe(p,score_plan.plan(p))
            if not desc['available']:raise ValueError(desc['reason'])
            curve=dict(basis=_basis(p),sections=desc['sections'])
            if not curve['basis']:raise ValueError('配乐已变化，请重新分析')
            if curve==p.get('score_automation'):raise ValueError('已使用当前方案')
            q['score_automation']=curve
        elif not q.pop('score_automation',None):
            raise ValueError('没有已启用的分段调整')
        rows=q.get('score_automation',{}).get('sections',[])
        token=hashlib.sha256(core.dump([pid,p['revision'],body['action'],q.get('score_automation')]).encode()).hexdigest()
        info=dict(revision=p['revision'],action=body['action'],sections=rows,
                  changed=sum(r['db']<0 for r in rows),min_db=min([r['db'] for r in rows]+[0]))
        if body.get('dry_run',True):return dict(info,dry_run=True,check_id=token)
        if token!=body.get('check_id'):raise ValueError('请先预检并确认同一份配乐调整')
        saved=core.commit_change(p,q,'应用分段配乐音量' if change else '撤回分段配乐音量')
        info.update(revision=saved['revision'],dry_run=False)
        return info


def attenuate(p,music,sr=48000):
    """Multiply one stem in place. No time edits, no new source or audio generation."""
    if not p.get('score_automation') or not valid(p):return
    moves=p['score_automation']['sections']
    prev=0.
    n=len(music)
    for s in moves:
        lo=max(0,round(s['start']*sr));hi=min(n,round(s['end']*sr))
        if hi<=lo:continue
        level=float(s['db'])
        if not -6<=level<=0:raise ValueError('分段配乐音量无效，请重新预检')
        ramp=min(round(.34*sr),hi-lo)
        if prev!=level and ramp:
            db=np.linspace(prev,level,ramp,dtype=np.float32)
            music[lo:lo+ramp]*=(10**(db/20))[:,None]
        else:ramp=0
        music[lo+ramp:hi]*=10**(level/20)
        prev=level
