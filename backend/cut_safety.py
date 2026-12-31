"""User-controlled edit locks, shared by the GUI and both Agent APIs."""
from __future__ import annotations
import copy
from . import core

TARGETS = {'format': '视频画幅和帧率', 'script': '原稿', 'dialogue': '口播选段与原声', 'captions': '字幕文字与时间'}


def _dialogue(p):
    # Narration/mix selects source ranges. For synced sound pin only audible
    # portions and their positions. Silent B-roll can be freely replaced.
    mode = p.get('audio_mode', 'narration')
    out = [mode, p.get('fps'), p.get('voice_duration'), p.get('audio_ranges') or [],
           p.get('narration_draft')]
    if mode == 'mixed':
        out.append(p.get('mix_path'))
    else:
        if mode == 'narration':
            out.extend((p.get('narration'), p.get('voice_compilation'), p.get('voice_takes') or []))
        out.append(p.get('listening') or [])
        assets = {a['id']:a for a in p.get('assets', [])}
        cursor = 0
        for scene in p.get('scenes', []):
            length = scene['frames']
            for clip in [scene, *(scene.get('overlays') or [])]:
                if not clip.get('audio_enabled'):
                    continue
                asset = assets.get(clip.get('asset_id'), {})
                if asset.get('has_audio') is False or asset.get('kind') in ('graphic','image'):
                    continue
                is_base = clip is scene
                out.append((cursor, length, 'base' if is_base else 'overlay', clip.get('asset_id'),
                            asset.get('path'), clip.get('source_in',0), clip.get('speed',1),
                            clip.get('start',0), clip.get('end'), clip.get('audio_gain_db',0)))
            cursor += length
    return out


def _value(p, key):
    if key == 'format':
        return (p.get('width'), p.get('height'), p.get('fps'))
    if key == 'script':
        return p.get('script','')
    if key == 'captions':
        return ([(c.get('start'), c.get('end'), c.get('text')) for c in p.get('captions',[])],
                p.get('caption_suppression') or [])
    return _dialogue(p)


def require_unlocked(project, *keys):
    for key in keys:
        if (project.get('cut_locks') or {}).get(key):
            raise ValueError(f'{TARGETS[key]}已锁定，未保存修改。需要调整时请先在「原稿复核」中解除对应保护。')


def guard(before, after, *, manual=False):
    old = before.get('cut_locks') or {}
    if not manual and old != (after.get('cut_locks') or {}):
        raise ValueError('定稿保护已变化，请刷新后在「原稿复核」中手动调整')
    for key in TARGETS:
        if not old.get(key):
            continue
        changed = _value(before,key) != _value(after,key)
        if key == 'dialogue' and before.get('scenes'):
            changed |= (sum(s['frames'] for s in before['scenes']) !=
                        sum(s['frames'] for s in after.get('scenes',[])))
        if changed:
            require_unlocked(before,key)


def preserve_locks(current, restored):
    # Restoring content is not consent to restore an old unlock/lock state.
    if current.get('cut_locks'):
        restored['cut_locks']=copy.deepcopy(current['cut_locks'])
    else:
        restored.pop('cut_locks',None)
    guard(current,restored)


def configure(pid, body):
    """Only this dedicated, revision-checked operation may change protection."""
    if not isinstance(body, dict) or set(body)-{'expected_revision','locks','subtitle'}:
        raise ValueError('复核设置包含未知参数')
    with core.TASK_LOCK, core.LOCK:
        core.ensure_idle(pid)
        p = core.get_project(pid)
        if type(body.get('expected_revision')) is not int or p['revision'] != body['expected_revision']:
            raise ValueError('工程版本已变化，请刷新后复核')
        q = copy.deepcopy(p)
        if 'locks' in body:
            locks=body['locks']
            if not isinstance(locks,dict) or set(locks)-set(TARGETS) or any(type(x) is not bool for x in locks.values()):
                raise ValueError('定稿保护选项无效')
            current = dict(p.get('cut_locks') or {})
            current.update(locks)
            if current.get('script') and not (p.get('script') or '').strip():
                raise ValueError('请先导入原稿')
            if current.get('captions') and not p.get('captions'):
                raise ValueError('请先导入或生成字幕')
            if current.get('dialogue') and not (p.get('narration') or p.get('mix_path') or p.get('scenes')):
                raise ValueError('请先导入口播或建立时间线')
            q['cut_locks'] = {k:True for k,v in current.items() if v}
            if not q['cut_locks']:
                q.pop('cut_locks',None)
        if 'subtitle' in body:
            from .caption_layout import style_issues
            patch=body['subtitle']
            if not isinstance(patch,dict) or set(patch)-{'fixed_baseline','highlight_words','font_size','y'}:
                raise ValueError('字幕选项无效')
            style={**(p.get('caption_style') or {}),**patch}
            errors=style_issues(style)
            if errors:
                raise ValueError(errors[0]['text'])
            if style != p.get('caption_style') and p.get('production'):
                raise ValueError('精剪已锁定，请先返回源时间线再调整字幕样式')
            q['caption_style']=style
            if style.get('fixed_baseline') and style!=p.get('caption_style'):
                from .caption_fixed import check
                issues=check(q,q.get('captions',[]))
                if issues:
                    raise ValueError(issues[0]['text'])
        if q != p:
            core.commit_change(p,q,'调整定稿保护与字幕排版',manual_locks=True)
        return {'revision':q['revision'],'locks':q.get('cut_locks',{}),'caption_style':q.get('caption_style',{})}


def report(p, offset=0, limit=100):
    from . import cut_review
    review = cut_review.evaluate(p)
    rows=review['issues'][offset:offset+limit]
    stop=offset+len(rows)
    return {**review, 'revision':p['revision'], 'offset':offset, 'project_id':p['id'],
            'next_offset':stop if stop<review['total'] else None,
            'locks':p.get('cut_locks',{}), 'issues':rows}
