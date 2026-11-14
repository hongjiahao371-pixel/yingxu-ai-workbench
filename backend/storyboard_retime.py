"""Recover unchanged shot choices after a narration recompile, never by row index.

Only the same project's saved version is readable. Matches require unchanged
caption text AND the same original speech intervals (within one output frame),
or the same complete listening recording. Changed/ambiguous units remain gaps.
This restores a draft; it neither applies a timeline nor approves its semantics.
"""
from __future__ import annotations
import copy
import json
import math
import re
from . import core, storyboard as sb


def original_spans(p, unit):
    spans=[]
    for take in p['voice_compilation'].get('mapping', []):
        lo=max(unit['start'], take['start']); hi=min(unit['end'], take['end'])
        if hi-lo <= 1e-7:
            continue
        raw_lo=take['source_start']+lo-take['start']
        raw_hi=min(take['source_end'], take['source_start']+hi-take['start'])
        if raw_hi > raw_lo:
            spans.append((raw_lo, raw_hi, lo-unit['start'], unit['end']-hi))
    return spans


def equivalent(new_p, new, old_p, old):
    if new['kind'] != old['kind']:
        return False
    if new['kind']=='listening':
        # Output timestamps change; the source, mode and gain may not.
        def recording(u):
            return {k:v for k,v in u['listening'].items() if k not in ('start','end')}
        return new['frames']==old['frames'] and recording(new)==recording(old)
    if re.sub(r'\s+', '', new['text']) != re.sub(r'\s+', '', old['text']):
        return False
    if abs(new['frames']-old['frames'])>1:
        return False
    left=original_spans(new_p,new); right=original_spans(old_p,old)
    # Silent gaps and text alone are insufficient evidence to select a shot.
    return bool(left) and len(left)==len(right) and all(
        math.isclose(a,b,abs_tol=1/new_p['fps']+1e-7)
        for x,y in zip(left,right) for a,b in zip(x,y))


def source_version(p, revision):
    matches=[v for v in p.get('versions', []) if v.get('revision')==revision]
    if len(matches)!=1:
        raise ValueError('请提供当前工程中唯一存在的历史 source_revision')
    vid=matches[0]['id']
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', vid):
        raise ValueError('历史版本编号无效')
    path=core.project_dir(p['id'])/'versions'/(vid+'.json')
    old=json.loads(path.read_text('utf8'))
    if old.get('id')!=p['id'] or old.get('revision')!=revision:
        raise ValueError('历史版本不属于当前工程或版本不一致')
    return old,vid


def retime(args):
    with core.TASK_LOCK,core.LOCK:
        p=sb.checked_project(args)
        if p.get('production') or p.get('scenes'):
            raise ValueError('仅用于口播重新编译后、尚无新时间线的工程；不会覆盖已有精剪')
        old,vid=source_version(p,args['source_revision'])
        for project in (p,old):
            if not project.get('voice_compilation') or project.get('timing_estimated'):
                raise ValueError('两版都需要真实编译的口播时间映射')
        if (p['fps']!=old['fps'] or p['voice_compilation']['source_fingerprint']
                !=old['voice_compilation']['source_fingerprint']):
            raise ValueError('原始口播或帧率改变，不能沿用旧镜头')
        previous=old.get('storyboard') or {}
        if previous.get('basis')!=sb.basis(old):
            raise ValueError('所选历史版本的镜头编排已过期，请选口播修订前的版本')
        current=p.get('storyboard') or {}
        if current.get('assignments') and current.get('basis')==sb.basis(p):
            raise ValueError('已有当前口播版本的新编排；不能覆盖，请继续补充现有草案')
        # We do not pretend to migrate finishing layers with a shot-only draft.
        for scene in old.get('scenes',[]):
            if (scene.get('labels') or scene.get('title') or scene.get('mosaic')
                    or scene.get('locked') or scene.get('exposure',0)!=0
                    or scene.get('saturation',1)!=1 or scene.get('denoise')
                    or scene.get('stabilize')):
                raise ValueError('历史镜头已有标识、调色、隐私遮挡或锁定；本工具不能丢失这些层')
        rows=sb.units(p); old_rows=sb.units(old)
        old_assets={a['id']:a for a in old['assets']}
        assets={a['id']:a for a in p['assets']}
        valid=[]; rejected=[]
        scenes={s.get('storyboard_unit'):s for s in old.get('scenes',[])}
        for row in old_rows:
            assignment=previous.get('assignments',{}).get(row['id'])
            if not assignment:
                continue
            try:
                sb.validate_assignment(old,row,assignment,old_assets,True)
                scene=scenes.get(row['id'])
                if previous.get('applied_revision') is not None:
                    if not scene or scene['asset_id']!=assignment['asset_id'] or abs(scene['source_in']-assignment['source_in'])>.002 or scene['frames']!=row['frames']:
                        raise ValueError('历史实际时间线与草案不一致')
                valid.append((row,assignment))
            except ValueError as exc:
                rejected.append({'old_unit_id':row['id'],'reason':str(exc)})
        reused={}; evidence=[]; missing=[]; consumed=set()
        for row in rows:
            candidates=[(u,a) for u,a in valid if equivalent(p,row,old,u)]
            if len(candidates)!=1 or candidates[0][0]['id'] in consumed:
                missing.append({'unit_id':row['id'],'reason':'内容/原音区间有变化或对应不唯一','text':row['text']})
                continue
            before,assignment=candidates[0]
            try:
                # Compare immutable source identity across both registered assets.
                aid=assignment['asset_id']
                if aid not in assets or str(assets[aid]['path']).casefold()!=str(old_assets[aid]['path']).casefold():
                    raise ValueError('素材身份已改变')
                sb.validate_assignment(p,row,assignment,assets,True)
            except ValueError as exc:
                missing.append({'unit_id':row['id'],'reason':str(exc),'text':row['text']})
                continue
            reused[row['id']]=copy.deepcopy(assignment)
            consumed.add(before['id'])
            evidence.append({'unit_id':row['id'],'old_unit_id':before['id'],
                'old_start':before['start'],'new_start':row['start'],
                'frames':row['frames'],'asset_id':assignment['asset_id']})
        q=copy.deepcopy(p)
        q['storyboard']={'basis':sb.basis(p),'timeline_basis':sb.timeline_basis(p),
            'assignments':reused,'created':core.now(),
            'retiming':{'source_revision':old['revision'],'version_id':vid,
                        'matches':evidence,'missing':missing,'rejected':rejected}}
        dry=args.get('dry_run',True)
        result={'revision':p['revision'],'source_revision':old['revision'],
            'dry_run':dry,'total':len(rows),'retained':len(reused),'missing_count':len(missing),
            'matches':evidence[:8],'missing_examples':missing[:8],'rejected_examples':rejected[:8],
            'can_apply':sb.status(q,rows)['can_apply'],
            'scope':'仅按相同原音区间、文字及试听身份保留先前选片；不是视觉重新验收。改变或不唯一的单元留空。不改声音、不替换时间线、不迁移调色标识。',
            'next':'dry_run=false 保存草案后，storyboard_read(next)补齐变化单元，再显式storyboard_apply。'}
        if not dry:
            if not reused:
                raise ValueError('没有可确认保留的镜头，工程未修改')
            core.commit_change(p,q,'按原音区间保留未受口播修订影响的镜头')
            result['revision']=q['revision']
        return result
