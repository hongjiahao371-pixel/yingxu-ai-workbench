"""Offline audio handoff: remixed stems or preserved imported audio edits.

The mastering stage is deliberately not represented as editable native effects.
An imported channel route/gain is baked into that clip's stereo media, once.
"""
from __future__ import annotations
import copy
import shutil
from pathlib import Path
import numpy as np
import soundfile as sf
from . import production as pr

RATE = 48000
LAYOUTS = ('mix', 'stems', 'original')
ROLES = {'voice': '口播', 'music': 'BGM', 'sfx': '音效', 'listening': '试听原录音'}


def binding(p):
    return pr.digest({'fps': p['fps'], 'frames': sum(s['frames'] for s in p['scenes']),
                      **{k: p.get(k) for k in ('audio_mode', 'mix_path')},
                      'audio_ranges': p.get('audio_ranges') or []})


def recipe(p):
    return (p.get('interchange') or {}).get('editable_audio')


def validate(p, layout):
    if layout not in LAYOUTS:
        raise ValueError('声音交接方式无效')
    state = p.get('production')
    if layout != 'mix' and state and state.get('origin') != 'workbench':
        raise ValueError('这份外部精剪只有完整混音，不能还原分轨；请选择完整混音')
    if layout == 'stems' and p['audio_mode'] == 'mixed':
        raise ValueError('当前工程只有完整混音，不能分离口播/BGM/音效；导入副本可选“保留导入音频剪点”')
    if layout == 'original':
        rec = recipe(p)
        if not rec or not rec.get('clips'):
            raise ValueError('没有保留的导入音频剪点，请选择完整混音或工作台分轨')
        if rec.get('binding') != binding(p) or not Path(p.get('mix_path') or '').is_file() or pr.sha(p['mix_path']) != rec.get('mix_sha256'):
            raise ValueError('导入后声音或时间线长度已变化，原音频剪点已失效；请选择当前完整混音')
        for clip in rec['clips']:
            path = Path(clip['path'])
            if not path.is_file() or pr.sha(path) != clip['sha256']:
                raise ValueError('保留的音频片段缺失或内容已变化，请重新导入源工程')


def preserve_clip(folder, index, row, samples):
    """Persist the exact samples that contributed to the imported float mix."""
    path = folder / 'editable_audio' / f'clip_{index:04d}.wav'
    path.parent.mkdir(exist_ok=True)
    sf.write(path, samples, RATE, subtype='FLOAT')
    return {'path': str(path), 'sha256': pr.sha(path), 'track': row['track'],
            'track_name': row.get('track_name') or '原音轨 ' + str(row['track'] + 1),
            'name': row['name'], 'start_samples': round(row['start'] * RATE),
            'samples': len(samples), 'original': copy.deepcopy(row)}


def coalesce_stereo(clips, folder, task):
    """Rejoin only explicitly linked L/R pairs, avoiding track doubling each trip."""
    groups = {}
    for clip in clips:
        row = clip['original']
        pair = row.get('stereo_pair')
        key = (tuple(pair), row['path'], row['source_in'], clip['start_samples'], clip['samples']) if pair else ('single', clip['path'])
        groups.setdefault(key, []).append(clip)
    result = []
    for group in groups.values():
        routes = {(c['original'].get('source_channel'), c['original'].get('output_channel')) for c in group}
        if len(group) != 2 or routes != {(0, 0), (1, 1)}:
            result.extend(group)
            continue
        a, b = sorted(group, key=lambda c: c['original']['output_channel'])
        dest = folder / 'editable_audio' / ('pair_' + str(len(result)) + '.wav')
        with sf.SoundFile(a['path']) as left, sf.SoundFile(b['path']) as right, sf.SoundFile(dest, 'w', samplerate=RATE, channels=2, subtype='FLOAT') as out:
            while left.tell() < left.frames:
                task.check()
                out.write(left.read(RATE*10, dtype='float32', always_2d=True) + right.read(RATE*10, dtype='float32', always_2d=True))
        merged = {**a, 'path': str(dest), 'sha256': pr.sha(dest),
                  'original_channels': [a['original'], b['original']]}
        merged.pop('original')
        result.append(merged)
    return result


def track_rows(p, folder, task, layout, target):
    """Return stereo clip rows. Each source has gain/routing already applied."""
    validate(p, layout)
    warnings = []
    if layout == 'original':
        rows = []
        # Copy only the baked clip media. No later dependence on a temp import file.
        for i, clip in enumerate(recipe(p)['clips']):
            task.check()
            start, duration = clip['start_samples'] / RATE, clip['samples'] / RATE
            if target in ('premiere', 'resolve') and any(abs(v * p['fps'] - round(v * p['fps'])) > p['fps'] / RATE + 1e-6 for v in (start, duration)):
                raise ValueError('原音频含非整帧剪点；XML 不静默改变剪点，请使用 OTIO/剪映或完整混音')
            dest = folder / f'imported_audio_{i:04d}.wav'
            shutil.copy2(clip['path'], dest)
            if pr.sha(dest) != clip['sha256']:
                raise ValueError('导入音频复制校验失败')
            rows.append({'track': clip['track'], 'track_name': clip['track_name'], 'name': clip['name'],
                         'path': str(dest), 'start': start, 'duration': duration, 'source_in': 0})
        warnings.append('保留导入音频的分轨与剪点；原固定音量和左右声道路由已烘焙到每个音频片段，可重新调节音量，原生音频效果未转换。')
        return rows, warnings
    if layout != 'stems':
        raise ValueError('分轨模式无效')
    # A prepared production copies its locked AAC mix, so generate stems from
    # the current source recipe instead of guessing siblings of the AAC file.
    if p.get('production'):
        stem_folder = folder / 'stems'
        stem_folder.mkdir()
        from .render import audio_mix
        audio_mix(p, task, stem_folder)
    else:
        stem_folder = folder
    rows = []
    duration = sum(s['frames'] for s in p['scenes']) / p['fps']
    for role, label in ROLES.items():
        path = stem_folder / ('stem_' + role + '.wav')
        if not path.exists():
            continue
        info = sf.info(path)
        if info.samplerate != RATE or info.channels != 2 or abs(info.frames / RATE - duration) > 1 / RATE:
            raise ValueError('分轨时长或声道不匹配：' + label)
        # Silence is not an editable contribution; keep it out of the timeline.
        with sf.SoundFile(path) as stream:
            audible = False
            for chunk in stream.blocks(blocksize=RATE * 10, dtype='float32', always_2d=True):
                task.check()
                if np.any(chunk):
                    audible = True
                    break
        if audible:
            rows.append({'track': len(rows), 'track_name': label, 'name': label, 'path': str(path),
                         'start': 0, 'duration': duration, 'source_in': 0})
    if not rows:
        raise ValueError('当前工程没有非静音分轨，请使用完整混音')
    warnings.append('分轨保留已剪口播、BGM 避让/淡变、音效和独立试听；全片母带响度处理未施加到分轨，合并试听不等同最终母带。参考混音单独保存，不叠加进时间线。')
    return rows, warnings


def replace_tracks(timeline, rows, fps, target):
    import opentimelineio as otio
    rt, tr = otio.opentime.RationalTime, otio.opentime.TimeRange
    while len(timeline.tracks) > 1:
        del timeline.tracks[-1]
    # FCP7 has frame-based edits; OTIO/drafts preserve sample-based audio cuts.
    rate = fps if target in ('premiere', 'resolve') else RATE
    grouped = {}
    for row in sorted(rows, key=lambda r: (r['track'], r['start'])):
        grouped.setdefault(row['track'], []).append(row)
    for group in grouped.values():
        lanes = []
        for row in group:
            start, duration = round(row['start'] * rate), round(row['duration'] * rate)
            if duration <= 0:
                raise ValueError('音频片段短于交换格式的时间精度')
            lane = next((l for l in lanes if l[1] <= start), None)
            if lane is None:
                track = otio.schema.Track(name=group[0]['track_name'] + (f' · 叠加 {len(lanes)+1}' if lanes else ''), kind='Audio')
                timeline.tracks.append(track)
                lane = [track, 0]
                lanes.append(lane)
            track, pos = lane
            if pos < start:
                track.append(otio.schema.Gap(source_range=tr(rt(0, rate), rt(start-pos, rate))))
            ref = otio.schema.ExternalReference(target_url=Path(row['path']).resolve().as_uri(),
                available_range=tr(rt(0, rate), rt(duration, rate)))
            ref.metadata['fcp_xml'] = {'media': {'audio': {'channelcount': '2', 'samplecharacteristics': {'depth': '32', 'samplerate': '48000'}}}}
            track.append(otio.schema.Clip(name=row['name'], media_reference=ref,
                source_range=tr(rt(0, rate), rt(duration, rate))))
            lane[1] = start + duration


def expected_rows(timeline, folder):
    from .editor_interchange import local_path
    import opentimelineio as otio
    rows = []
    for ti, track in enumerate(timeline.tracks):
        if track.kind != 'Audio':
            continue
        for clip in track:
            if isinstance(clip, otio.schema.Gap):
                continue
            rows.append({'track': ti-1, 'path': local_path(clip.media_reference.target_url, folder),
                         'start': clip.range_in_parent().start_time.to_seconds(),
                         'duration': clip.source_range.duration.to_seconds(),
                         'source_in': clip.source_range.start_time.to_seconds(), 'gain': 1})
    return rows


def verify_rows(expected, actual, xml=False):
    if xml:
        expanded = []
        for row in expected:
            for channel in (0, 1):
                expanded.append({**row, 'track': row['track']*2+channel,
                                 'source_channel': channel, 'output_channel': channel})
        expected = expanded
    keys = ('track', 'path', 'start', 'duration', 'source_in', 'gain') + (('source_channel', 'output_channel') if xml else ())
    order = lambda r: (r['track'], r['start'], r['path'])
    expected, actual = sorted(expected, key=order), sorted(actual, key=order)
    if len(expected) != len(actual):
        raise ValueError('音频分轨数量回读不一致')
    for a, b in zip(expected, actual):
        for k in keys:
            equal = abs(a[k]-b[k]) <= 1/RATE+1e-6 if isinstance(a[k], (int, float)) else a[k] == b[k]
            if not equal:
                raise ValueError('音频分轨回读不一致：' + k)
