"""Timeline music coverage, on the same sample clock as the mixer.

This inspects authored placement, not audibility or listening quality. Stale
plans and embedded mixes must never masquerade as verified music coverage.
"""
from pathlib import Path
from . import sound_design as sd

SR = 48000


def merge(windows):
    result = []
    for lo, hi in sorted(windows):
        if hi <= lo:
            continue
        if result and lo <= result[-1][1]:
            result[-1][1] = max(result[-1][1], hi)
        else:
            result.append([lo, hi])
    return result


def subtract(windows, removed):
    result = []
    for lo, hi in windows:
        for a, b in removed:
            if b <= lo:
                continue
            if a >= hi:
                break
            if lo < a:
                result.append([lo, a])
            lo = max(lo, b)
            if lo >= hi:
                break
        if lo < hi:
            result.append([lo, hi])
    return result


def report(p):
    count = sum(s['frames'] for s in p['scenes']) * SR // p['fps']
    def samples(rows):
        return merge((max(0, round(x['start'] * SR)), min(count, round(x['end'] * SR))) for x in rows)
    def spans(windows):
        return [dict(start=a / SR, end=b / SR, seconds=(b-a) / SR) for a, b in windows]
    listening = samples(p.get('listening', []))
    required = subtract([[0, count]], listening) if count else []
    design = sd.current_design(p) if p.get('audio_mode') != 'mixed' else None
    mode = (p.get('sound_design') or {}).get('music', {}).get('mode', 'selected')
    state = 'planned'
    music = []
    issues = []
    known = True
    if p.get('audio_mode') == 'mixed':
        state, mode, known = 'embedded_mix_unverified', 'mixed', False
    elif p.get('suspended_sound_design'):
        state, known = 'suspended', False
    elif p.get('sound_design') and not design:
        state, known = 'stale', False
    elif mode == 'none':
        state, required = 'intentionally_none', []
    elif mode == 'segments':
        music = samples(design['music'].get('segments', []))
    elif p.get('music'):
        if Path(p['music']).is_file():
            # The selected track loops to timeline length in render.audio_mix.
            music = [[0, count]] if count else []
        else:
            state = 'missing_source'
            issues.append(dict(severity='error', code='music_source_missing', text='所选 BGM 文件不可访问，请重新选择配乐；不能沿用不存在的文件导出。'))
    else:
        state = 'not_selected'
    covered = subtract(music, listening) if known else []
    gaps = subtract(required, covered) if known else []
    gap_rows = spans(gaps)
    scene_rows = []
    pos = 0
    for scene in p['scenes']:
        end = pos + scene['frames']
        scene_rows.append((round(pos * SR / p['fps']), round(end * SR / p['fps']), scene['id']))
        pos = end
    for row, (lo, hi) in zip(gap_rows, gaps):
        ids = [sid for a, b, sid in scene_rows if a < hi and b > lo]
        row.update(scene_ids=ids[:30], scene_count=len(ids))
        row['caption_excerpt'] = ' / '.join(c.get('text', '') for c in p.get('captions', [])
            if c['start'] * SR < hi and c['end'] * SR > lo)[:240]
    if gaps and state != 'missing_source':
        examples = '、'.join(f'{a/SR:.3f}–{b/SR:.3f} 秒' for a, b in gaps[:3])
        issues.append(dict(severity='review', code='music_coverage_gaps', gap_count=len(gaps),
            uncovered_seconds=sum(b-a for a, b in gaps) / SR,
            text=f'有 {len(gaps)} 段未安排 BGM（已排除试听）：{examples}。用 sound_read(section=coverage) 定位，确认是留白还是漏配；有效分段方案用 sound_plan(action=fill_gaps,cues=[]) 仅补缺口，保留原配乐音效。'))
    required_seconds = sum(b-a for a, b in required) / SR
    covered_seconds = sum(b-a for a, b in covered) / SR if known else None
    return dict(state=state, mode=mode, timeline_seconds=count / SR,
        required_seconds=required_seconds if known else None,
        covered_seconds=covered_seconds, uncovered_seconds=sum(b-a for a, b in gaps) / SR if known else None,
        coverage_ratio=covered_seconds / required_seconds if known and required_seconds else None,
        gap_count=len(gaps) if known else None, gaps=gap_rows,
        listening_windows=spans(listening), covered_windows=spans(covered), issues=issues,
        scope='按混音采样时钟检查已编排配乐，试听自动静音不算漏配；覆盖不证明素材非静音、实际听感或口播压制合格。完整混音和过期方案不推断覆盖率。')


def summary(report):
    return {k: v for k, v in report.items() if k not in ('gaps', 'listening_windows', 'covered_windows', 'issues')}
