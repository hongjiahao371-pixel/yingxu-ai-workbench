"""Locate evidence for review on the current cut, without a reference timeline."""
import re

from . import caption_segments, core, narration_local_review


_EQ = re.compile(r'自定义\s*EQ|EQ\s*自定义|自定义均衡器', re.I)
_UI = re.compile(r'APP|应用|界面|设备页|预设|音效页', re.I)
_CONTROL = re.compile(r'频段滑块|均衡器曲线|频段增益|拖动滑块')
_LIST = re.compile(r'需求|之类|等功能|认证|[、/]')


def inspect(project, words):
    takes = (project.get('voice_compilation') or {}).get('mapping', [])
    captions = project.get('captions', [])
    findings = []
    for take in takes:
        lo, hi = take['start'], take['end']
        cues = [c for c in captions if lo < c['end'] and c['start'] < hi]
        problems = caption_segments.flags(cues)
        if problems:
            findings.append(dict(kind='caption_layout', take_id=take['take_id'],
                                 start=lo, end=hi, evidence=problems))
        # Each take is clipped separately so collapsed sequences cannot straddle edits.
        scoped = [w for w in words if lo <= (w['start'] + w['end']) / 2 < hi]
        abnormal = narration_local_review.timing_candidates([{'words': scoped}], lo, hi)
        if abnormal:
            findings.append(dict(kind='possible_restart', take_id=take['take_id'],
                                 start=lo, end=hi, evidence=abnormal))

    assets = {a['id']: a for a in project.get('assets', [])}
    cursor = 0
    fps = project['fps']
    for scene in project.get('scenes', []):
        start, end = cursor / fps, (cursor + scene['frames']) / fps
        cursor += scene['frames']
        asset = assets.get(scene['asset_id'], {})
        if asset.get('graphic_spec', {}).get('template') == 'eq_adjust':
            continue
        for cue in captions:
            overlap = min(cue['end'], end) - max(cue['start'], start)
            if overlap < .45 or not _EQ.search(cue['text']) or _LIST.search(cue['text']):
                continue
            description = asset.get('description') or ''
            if _CONTROL.search(description):
                # General asset metadata cannot attest to the selected input range.
                kind = 'eq_check_source_range'
            else:
                kind = 'eq_controls_unconfirmed' if _UI.search(description) else 'eq_visual_unverified'
            findings.append(dict(kind=kind, scene_id=scene['id'], asset_id=scene['asset_id'],
                                 start=max(start, cue['start']), end=min(end, cue['end']),
                                 source_in=scene['source_in'] + max(0, cue['start'] - start),
                                 text=cue['text'], evidence=description[:400]))
    return findings


def read(args):
    from .caption_regression import words as audio_words
    p = core.get_project(args['project_id'])
    words, basis = audio_words(p)
    rows = inspect(p, words)
    offset, limit = args.get('offset', 0), args.get('limit', 20)
    return {'revision': p['revision'], 'total': len(rows), 'items': rows[offset:offset+limit],
            'next_offset': offset + limit if offset + limit < len(rows) else None,
            'audio_checked': bool(words), 'word_basis': basis,
            'scope': '按剪后字音定位疑似重录，按现有字幕和素材描述定位自定义 EQ 演示。需复查局部原音与实际帧；只作筛查。'}
