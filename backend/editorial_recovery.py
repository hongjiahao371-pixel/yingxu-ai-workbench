"""Expose source-bound, same-project recovery to an external editing agent."""
import copy
import json
from pathlib import Path

from . import (caption_refine, core, editorial_screening, narration, production,
               production_build, reviewed_picture, reviewed_repairs, sound_design)
from .storyboard_retime import source_version


def reference(project, revision):
    donor, _ = source_version(project, revision)
    for p in (project, donor):
        if not p.get('voice_compilation') or narration.compilation_issues(p):
            raise ValueError('原音或试听的来源校验失败')
    if project['voice_compilation']['source_fingerprint'] != donor['voice_compilation']['source_fingerprint']:
        raise ValueError('参考版采用了不同的原音')
    plan = donor.get('production') or {}
    for entry in reversed(donor.get('exports', [])):
        if entry.get('revision') != revision or entry.get('kind') != '完整成片':
            continue
        # Bind the retained reference to the actual complete file and native render receipt.
        report = json.loads(Path(entry['quality']).read_text('utf8'))
        if (report.get('full_decode') and report.get('frames')==donor['voice_compilation']['total_frames']
                and report.get('plan_digest')==plan.get('plan_digest')==production.digest(plan.get('plan'))
                and report.get('sha256')==entry['sha256']==production.sha(entry['path'])
                and not production.dependency_check(plan['plan'])):
            return donor
    raise ValueError('请指定保有完整导出及有效制作凭据的参考版本')


def plan(args):
    p = core.get_project(args['project_id'])
    donor = reference(p, args['source_revision'])
    from .caption_regression import words as actual_words
    words, basis = actual_words(p)
    rows = editorial_screening.inspect(p, words)
    groups, ops = reviewed_repairs.speech_operations(p, donor, rows)
    aligned = reviewed_picture.clock(p)==reviewed_picture.clock(donor)
    pictures = reviewed_picture.differences(p, donor) if aligned else {}
    return {'revision':p['revision'], 'source_revision':args['source_revision'], 'word_basis':basis,
            'groups':groups,'operations':ops,'picture_clock_aligned':aligned,
            'picture_scene_ids':list(pictures), 'caption_take_ids':[r['take_id'] for r in rows if r['kind']=='caption_layout'],
            'scope':'剪点取自指定参考版的原音复核记录；画面差异还要按当前剪辑意图选择。'}


def apply(args):
    with core.TASK_LOCK, core.LOCK:
        core.ensure_idle(args['project_id'])
        p = core.get_project(args['project_id'])
        if p['revision'] != args['expected_revision']:
            raise ValueError('工程版本已变化')
        donor = reference(p, args['source_revision'])
        takes = args.get('caption_take_ids', [])
        scenes = args.get('scene_ids', [])
        if not takes and not scenes:
            raise ValueError('请选择需要恢复的字幕或画面')
        if takes and (p.get('caption_suppression') or donor.get('caption_suppression')):
            raise ValueError('存在手动隐藏字幕范围，请单独核对')
        if p.get('production') and not production.status(p,True).get('ready'):
            raise ValueError('当前制作计划已失效')
        q = reviewed_picture.restore(p, donor, scenes) if scenes else copy.deepcopy(p)
        if takes:
            captions = reviewed_repairs.reviewed_captions(q, donor, takes)
            caption_refine.apply_captions(q, q, captions)
        selected = set(takes)
        affected = [(t['start'],t['end']) for t in q['voice_compilation']['mapping'] if t['take_id'] in selected]
        for lo,hi,s in reviewed_picture.ranges(q):
            start,end = lo/q['fps'],hi/q['fps']
            if any(start<b and a<end for a,b in affected) or any(s['id']==sid or s['id'].startswith(sid+'_') for sid in scenes):
                s['subtitle'] = ''.join(c['text'] for c in q['captions'] if start<c['end'] and end>c['start'])
        if q.get('sound_design') and sound_design.current_design(p):
            q['sound_design']['timeline_signature'] = sound_design.timeline_signature(q)
        if q.get('production'):
            q['production']['project_basis'] = production.basis(q)
            q['production']['mix_basis'] = production_build.mix_basis(q)
        if q.get('scenes'):
            preflight = production_build.preflight(q)
            if not preflight['can_prepare']:
                raise ValueError('返修预检失败：'+'；'.join(x['text'] for x in preflight['issues'] if x['severity']=='error'))
        changed = q != p
        dry = args.get('dry_run', True)
        if changed and not dry:
            core.commit_change(p,q,'按同一原音恢复指定字幕与已复核画面')
        return {'revision':q['revision'],'changed':changed,'dry_run':dry,'saved':changed and not dry,
                'caption_take_ids':takes,'scene_ids':scenes,'shots':len(q['scenes']),'captions':len(q['captions'])}
