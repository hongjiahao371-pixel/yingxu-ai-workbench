"""Unified multimodal media inspection for external and internal agents.

Supports:
- frame: single high-res frame with optional normalized crop
- contact_sheet: timestamped grid of frames in a single image for fast video browsing
- audio: bounded WAV clip + objective RMS/peak dBFS metrics
- transcribe: local Whisper ASR on any asset or export clip (auto language)
"""
from __future__ import annotations

import base64
import io
import math
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFont

from . import agent_api, core, media


def _resolve_target(project: dict, args: dict) -> tuple[str, dict]:
    asset_id = args.get('asset_id')
    export_id = args.get('export_id')
    ref = bool(args.get('reference', False))
    chosen = sum(bool(x) for x in (asset_id, export_id, ref))
    if chosen != 1:
        raise ValueError('请在 asset_id、export_id、reference=true 中恰好选择一项')
    if ref:
        path = project.get('reference')
        if not path or not Path(path).is_file():
            raise ValueError('当前工程未设置可访问的参考视频')
        meta = media.probe(path)
        return 'reference', {'id': 'reference', 'name': Path(path).name, 'path': path, 'kind': 'video', **meta}
    if asset_id:
        item = next((a for a in project.get('assets', []) if a['id'] == asset_id), None)
        if not item:
            raise ValueError(f'找不到素材 {asset_id}')
        if not Path(item['path']).is_file():
            raise ValueError(f'素材文件不可访问：{item["path"]}')
        return 'asset', item
    item = next((e for e in project.get('exports', []) if e['id'] == export_id), None)
    if not item:
        raise ValueError(f'找不到导出 {export_id}')
    if not Path(item['path']).is_file():
        raise ValueError(f'导出文件不可访问：{item["path"]}')
    meta = media.probe(item['path'])
    return 'export', {**meta, **item, 'kind': 'video'}


def _fmt_ts(sec: float) -> str:
    m, s = divmod(max(0.0, float(sec)), 60.0)
    return f'{int(m):02d}:{s:05.2f}'


def _load_badge_font(size: int = 18):
    for candidate in ('C:/Windows/Fonts/msyhbd.ttc', 'C:/Windows/Fonts/arialbd.ttf', 'C:/Windows/Fonts/arial.ttf'):
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size)
            except OSError:
                pass
    return ImageFont.load_default()


def contact_sheet(args: dict) -> dict:
    p = core.get_project(args['project_id'])
    target_kind, item = _resolve_target(p, args)
    if item.get('kind') == 'audio':
        raise ValueError('纯音频素材不支持画面接触表，请改用 mode="audio" 或 mode="transcribe"')
    if item.get('kind') == 'image':
        return agent_api.frame({
            'project_id': p['id'],
            'asset_id': item['id'],
            'seconds': 0.0,
        })

    duration = float(item.get('duration') or 0.0)
    if duration <= 0:
        duration = float(media.probe(item['path']).get('duration') or 0.0)
    if duration <= 0:
        raise ValueError('无法获取视频有效时长')

    start = float(args.get('start', 0.0))
    end = float(args.get('end', duration))
    if not math.isfinite(start) or not math.isfinite(end) or start < 0:
        raise ValueError('抽帧起止时间无效')
    end = min(end, duration)
    if end <= start:
        raise ValueError('结束时间必须大于开始时间且在视频时长内')

    count = int(args.get('frames', 9))
    if not 2 <= count <= 16:
        raise ValueError('contact_sheet 抽帧数量需在 2 到 16 之间')

    if count == 2:
        times = [start, max(start, end - 0.05)]
    else:
        span = max(0.0, end - start - 0.05)
        times = [round(start + span * i / (count - 1), 3) for i in range(count)]

    cols = int(args.get('columns') or (2 if count <= 4 else 3 if count <= 9 else 4))
    cols = max(1, min(4, cols))
    rows = math.ceil(count / cols)

    src_w = int(item.get('width') or 1920)
    src_h = int(item.get('height') or 1080)
    cell_w = min(480, max(240, 1440 // cols))
    aspect = (src_h / src_w) if src_w > 0 and src_h > 0 else (9 / 16)
    cell_h = max(160, min(480, int(round(cell_w * aspect))))
    pad = 8
    canvas = Image.new('RGB', (cols * cell_w + (cols + 1) * pad, rows * cell_h + (rows + 1) * pad), (18, 20, 24))
    draw = ImageDraw.Draw(canvas)
    font = _load_badge_font(16)

    def _fetch(sec):
        return media.read_frame(item['path'], sec, width=cell_w)

    with ThreadPoolExecutor(max_workers=min(4, len(times))) as pool:
        decoded_frames = list(pool.map(_fetch, times))

    samples = []
    for idx, (sec, arr) in enumerate(zip(times, decoded_frames)):
        tile = Image.fromarray(arr)
        tile.thumbnail((cell_w, cell_h), Image.Resampling.LANCZOS)
        r, c = divmod(idx, cols)
        x0 = pad + c * (cell_w + pad)
        y0 = pad + r * (cell_h + pad)
        ox = x0 + (cell_w - tile.width) // 2
        oy = y0 + (cell_h - tile.height) // 2
        canvas.paste(tile, (ox, oy))
        tag = f'#{idx + 1} {_fmt_ts(sec)}'
        tw = draw.textlength(tag, font=font)
        draw.rectangle((x0 + 4, y0 + 4, x0 + int(tw) + 14, y0 + 28), fill=(10, 12, 16))
        draw.text((x0 + 9, y0 + 6), tag, font=font, fill=(248, 250, 252))
        samples.append({'index': idx + 1, 'seconds': sec, 'timestamp': _fmt_ts(sec)})

    buf = io.BytesIO()
    canvas.save(buf, format='JPEG', quality=86)
    return {
        'mode': 'contact_sheet',
        'target_kind': target_kind,
        'target_id': item['id'],
        'name': item.get('name', ''),
        'duration': round(duration, 3),
        'range': [round(start, 3), round(end, 3)],
        'grid': {'columns': cols, 'rows': rows, 'count': len(samples)},
        'samples': samples,
        'frame': {
            'type': 'image',
            'mimeType': 'image/jpeg',
            'data': base64.b64encode(buf.getvalue()).decode(),
        },
        'note': '每格左上角标注序号与原片秒数；发现目标画面后可用 mode="frame" 或更小区间再精确确认入出点。',
    }


def audio_clip(args: dict) -> dict:
    p = core.get_project(args['project_id'])
    target_kind, item = _resolve_target(p, args)
    if item.get('kind') == 'image':
        raise ValueError('图片素材没有音轨')
    if item.get('kind') == 'video' and not item.get('has_audio'):
        raise ValueError('该视频素材不包含音轨')

    duration = float(item.get('duration') or 0.0)
    start = float(args.get('start', 0.0))
    seconds = float(args.get('seconds', min(10.0, max(0.2, duration - start))))
    if not math.isfinite(start) or start < 0 or not 0.2 <= seconds <= 30.0:
        raise ValueError('音频截取范围无效（单次 0.2–30 秒）')
    if duration > 0 and start >= duration:
        raise ValueError('音频起点超出素材时长')

    with tempfile.TemporaryDirectory(prefix='yingxu_aud_') as tmp:
        wav_path = Path(tmp) / 'clip.wav'
        media.run([
            'ffmpeg', '-v', 'error', '-y',
            '-ss', f'{start:.3f}', '-i', item['path'], '-t', f'{seconds:.3f}',
            '-ar', '24000', '-ac', '1', '-c:a', 'pcm_s16le', str(wav_path),
        ], timeout=60)
        samples, sr = sf.read(wav_path, dtype='float32')
        raw_bytes = wav_path.read_bytes()

    if len(samples) == 0:
        raise ValueError('未能从指定区间提取到音频样本')
    rms = float(np.sqrt(np.mean(samples ** 2)))
    peak = float(np.max(np.abs(samples)))
    rms_db = round(20.0 * math.log10(max(rms, 1e-6)), 2)
    peak_db = round(20.0 * math.log10(max(peak, 1e-6)), 2)
    return {
        'mode': 'audio',
        'target_kind': target_kind,
        'target_id': item['id'],
        'name': item.get('name', ''),
        'start': round(start, 3),
        'duration': round(len(samples) / sr, 3),
        'sample_rate': sr,
        'rms_dbfs': rms_db,
        'peak_dbfs': peak_db,
        'near_silent': peak_db < -45.0,
        'audio': {
            'type': 'audio',
            'mimeType': 'audio/wav',
            'data': base64.b64encode(raw_bytes).decode(),
        },
    }


def transcribe_clip(args: dict) -> dict:
    p = core.get_project(args['project_id'])
    target_kind, item = _resolve_target(p, args)
    if item.get('kind') == 'image':
        raise ValueError('图片素材不支持语音转写')
    if item.get('kind') == 'video' and not item.get('has_audio'):
        raise ValueError('该视频素材没有音轨，无法语音转写')

    duration = float(item.get('duration') or 0.0)
    start = float(args.get('start', 0.0))
    seconds = args.get('seconds')
    if start < 0 or (duration > 0 and start >= duration):
        raise ValueError('转写起点无效')
    if seconds is not None and not (0.5 <= float(seconds) <= 600.0):
        raise ValueError('单次转写区间应在 0.5 到 600 秒之间')

    lang = args.get('language')
    if lang in ('', 'auto'):
        lang = None

    with tempfile.TemporaryDirectory(prefix='yingxu_asr_') as tmp:
        wav_path = Path(tmp) / 'speech.wav'
        cmd = ['ffmpeg', '-v', 'error', '-y']
        if start > 0:
            cmd += ['-ss', f'{start:.3f}']
        cmd += ['-i', item['path']]
        if seconds is not None:
            cmd += ['-t', f'{float(seconds):.3f}']
        cmd += ['-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', str(wav_path)]
        media.run(cmd, timeout=180)

        with media.WHISPER_LOCK:
            from faster_whisper import WhisperModel
            if media.WHISPER is None:
                engine = media.speech_backend()
                media.WHISPER = WhisperModel(
                    engine['model'],
                    device=engine['device'],
                    compute_type=engine['compute_type'],
                    cpu_threads=6,
                )
                media.WHISPER_ENGINE.update(engine)
            segs, info = media.WHISPER.transcribe(
                str(wav_path),
                language=lang,
                beam_size=5,
                word_timestamps=True,
                vad_filter=True,
            )
            rows = []
            for seg in segs:
                rows.append({
                    'start': round(start + float(seg.start), 3),
                    'end': round(start + float(seg.end), 3),
                    'text': seg.text.strip(),
                })

    return {
        'mode': 'transcribe',
        'target_kind': target_kind,
        'target_id': item['id'],
        'name': item.get('name', ''),
        'language': getattr(info, 'language', lang or 'unknown'),
        'range': [round(start, 3), round(start + float(getattr(info, 'duration', 0.0)), 3)],
        'segments': rows,
    }


def detect_scenes(args: dict) -> dict:
    """Fast local shot-boundary detection using downscaled grayscale frame differences."""
    p = core.get_project(args['project_id'])
    target_kind, item = _resolve_target(p, args)
    if item.get('kind') != 'video':
        raise ValueError('mode="scenes" 仅适用于视频素材或导出成片')

    duration = float(item.get('duration') or 0.0)
    if duration <= 0:
        duration = float(media.probe(item['path']).get('duration') or 0.0)
    if duration <= 0:
        raise ValueError('无法获取视频有效时长')

    start = float(args.get('start', 0.0))
    end = min(float(args.get('end', duration)), duration)
    if start < 0 or end <= start:
        raise ValueError('检测起止时间无效')
    span = min(end - start, 600.0)
    sample_fps = float(args.get('sample_fps', 4.0))
    if not 1.0 <= sample_fps <= 15.0:
        raise ValueError('sample_fps 需在 1 到 15 之间')
    threshold = float(args.get('threshold', 22.0))
    min_scene = float(args.get('min_scene_seconds', 0.8))

    w, h = 160, 90
    raw = media.run([
        'ffmpeg', '-v', 'error',
        '-ss', f'{start:.3f}', '-i', item['path'], '-t', f'{span:.3f}',
        '-vf', f'fps={sample_fps},scale={w}:{h}', '-pix_fmt', 'gray', '-f', 'rawvideo', '-',
    ], timeout=120)
    frame_size = w * h
    n_frames = len(raw) // frame_size
    if n_frames == 0:
        raise ValueError('未能从视频中解码出用于切点分析的帧')
    frames = np.frombuffer(raw[:n_frames * frame_size], dtype=np.uint8).reshape(n_frames, h, w).astype(np.float32)

    cuts: list[float] = []
    last_cut = start
    for i in range(1, n_frames):
        diff = float(np.mean(np.abs(frames[i] - frames[i - 1])))
        t = round(start + i / sample_fps, 3)
        if diff >= threshold and (t - last_cut) >= min_scene:
            cuts.append(t)
            last_cut = t

    boundaries = [round(start, 3), *cuts, round(start + span, 3)]
    scenes = []
    for idx in range(len(boundaries) - 1):
        a, b = boundaries[idx], boundaries[idx + 1]
        if b > a:
            scenes.append({
                'index': len(scenes) + 1,
                'start': a,
                'end': b,
                'duration': round(b - a, 3),
                'midpoint': round((a + b) / 2.0, 3),
            })

    return {
        'mode': 'scenes',
        'target_kind': target_kind,
        'target_id': item['id'],
        'name': item.get('name', ''),
        'range': [round(start, 3), round(start + span, 3)],
        'threshold': threshold,
        'cut_times': cuts,
        'scene_count': len(scenes),
        'scenes': scenes,
        'note': '本地帧差切点候选；可配合 mode="contact_sheet" 或 mode="frame" 查看每段内容后决定保留或裁切。',
    }


def detect_silence(args: dict) -> dict:
    """Fast local audio energy scan to locate speech/active spans vs. silent pauses (for jump cuts)."""
    p = core.get_project(args['project_id'])
    target_kind, item = _resolve_target(p, args)
    if item.get('kind') == 'image':
        raise ValueError('图片素材没有音轨')
    if item.get('kind') == 'video' and not item.get('has_audio'):
        raise ValueError('该视频素材不包含音轨')

    duration = float(item.get('duration') or 0.0)
    if duration <= 0:
        duration = float(media.probe(item['path']).get('duration') or 0.0)
    start = float(args.get('start', 0.0))
    end = min(float(args.get('end', duration)), duration) if duration > 0 else float(args.get('end', 600.0))
    if start < 0 or end <= start:
        raise ValueError('检测起止时间无效')
    span = min(end - start, 600.0)

    threshold_db = float(args.get('threshold_db', -38.0))
    min_silence = float(args.get('min_silence_seconds', 0.35))
    padding = float(args.get('padding', 0.08))
    if not -80.0 <= threshold_db <= -5.0:
        raise ValueError('threshold_db 需在 -80 到 -5 之间')
    if not 0.05 <= min_silence <= 10.0:
        raise ValueError('min_silence_seconds 需在 0.05 到 10 之间')
    if not 0.0 <= padding <= 0.5:
        raise ValueError('padding 需在 0 到 0.5 秒之间')

    sr = 16000
    with tempfile.TemporaryDirectory(prefix='yingxu_sil_') as tmp:
        wav_path = Path(tmp) / 'audio.wav'
        media.run([
            'ffmpeg', '-v', 'error', '-y',
            '-ss', f'{start:.3f}', '-i', item['path'], '-t', f'{span:.3f}',
            '-ar', str(sr), '-ac', '1', '-c:a', 'pcm_f32le', str(wav_path),
        ], timeout=120)
        samples, _ = sf.read(wav_path, dtype='float32')

    if len(samples) == 0:
        raise ValueError('未能从目标区间解码出音频样本')
    actual_end = round(start + len(samples) / sr, 3)

    win = int(sr * 0.05)  # 50ms windows
    n_win = max(1, len(samples) // win)
    trimmed = samples[:n_win * win].reshape(n_win, win)
    rms = np.sqrt(np.mean(trimmed ** 2, axis=1))
    db = 20.0 * np.log10(np.maximum(rms, 1e-6))
    is_silent = db < threshold_db

    silence_ranges: list[dict] = []
    i = 0
    while i < n_win:
        if is_silent[i]:
            j = i
            while j < n_win and is_silent[j]:
                j += 1
            dur = (j - i) * 0.05
            if dur >= min_silence:
                silence_ranges.append({
                    'start': round(start + i * 0.05, 3),
                    'end': round(min(actual_end, start + j * 0.05), 3),
                    'duration': round(dur, 3),
                })
            i = j
        else:
            i += 1

    # Derive padded active speech/sound ranges (complementary to silences).
    raw_active: list[tuple[float, float]] = []
    cursor = start
    for s in silence_ranges:
        if s['start'] > cursor + 0.02:
            raw_active.append((max(start, cursor - padding), min(actual_end, s['start'] + padding)))
        cursor = s['end']
    if actual_end > cursor + 0.02:
        raw_active.append((max(start, cursor - padding), actual_end))

    # Merge overlapping active ranges after padding.
    merged: list[list[float]] = []
    for a, b in raw_active:
        if merged and a <= merged[-1][1] + 0.02:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])

    speech_ranges = [
        {'start': round(a, 3), 'end': round(b, 3), 'duration': round(b - a, 3)}
        for a, b in merged if (b - a) >= 0.08
    ]
    total_sil = round(sum(s['duration'] for s in silence_ranges), 3)
    total_active = round(sum(s['duration'] for s in speech_ranges), 3)

    return {
        'mode': 'silence',
        'target_kind': target_kind,
        'target_id': item['id'],
        'name': item.get('name', ''),
        'range': [round(start, 3), actual_end],
        'threshold_db': threshold_db,
        'min_silence_seconds': min_silence,
        'padding': padding,
        'silence_count': len(silence_ranges),
        'total_silence_seconds': total_sil,
        'total_active_seconds': total_active,
        'silence_ranges': silence_ranges,
        'speech_ranges': speech_ranges,
        'note': 'speech_ranges 可直接用于 timeline_edit 的 append/replace_all 实现自动去气口（Jump Cut）粗剪。',
    }


def library_sheet(args: dict) -> dict:
    """Visual index sheet across all video/image assets in the project (paginated, up to 16 per sheet)."""
    p = core.get_project(args['project_id'])
    visual_assets = [a for a in p.get('assets', []) if a.get('kind') in ('video', 'image') and Path(a.get('path', '')).is_file()]
    query = (args.get('query') or '').strip().lower()
    if query:
        visual_assets = [a for a in visual_assets if query in (a.get('name', '') + ' ' + a.get('path', '')).lower()]
    if not visual_assets:
        raise ValueError('当前工程没有符合条件的视频或图片素材')

    offset = int(args.get('offset', 0))
    limit = max(1, min(16, int(args.get('limit', 16))))
    page = visual_assets[offset:offset + limit]
    if not page:
        raise ValueError('分页超出素材总数')

    cols = 4 if len(page) > 9 else 3 if len(page) > 4 else 2 if len(page) > 1 else 1
    rows = math.ceil(len(page) / cols)
    cell_w, cell_h, pad = 380, 214, 8
    canvas = Image.new('RGB', (cols * cell_w + (cols + 1) * pad, rows * cell_h + (rows + 1) * pad), (18, 20, 24))
    draw = ImageDraw.Draw(canvas)
    font = _load_badge_font(15)

    def _grab(asset):
        thumb = asset.get('thumbnail')
        if thumb and Path(thumb).is_file():
            try:
                return np.asarray(Image.open(thumb).convert('RGB'))
            except Exception:
                pass
        sec = 0.0 if asset['kind'] == 'image' else min(max(0.5, float(asset.get('duration', 0)) * 0.28), max(0.0, float(asset.get('duration', 0)) - 0.2))
        try:
            return media.read_frame(asset['path'], sec, width=cell_w)
        except Exception:
            return np.zeros((cell_h, cell_w, 3), dtype=np.uint8)

    with ThreadPoolExecutor(max_workers=min(6, len(page))) as pool:
        tiles = list(pool.map(_grab, page))

    from . import color_grade
    items = []
    for idx, (asset, arr) in enumerate(zip(page, tiles)):
        tile = Image.fromarray(arr)
        tile.thumbnail((cell_w, cell_h), Image.Resampling.LANCZOS)
        r, c = divmod(idx, cols)
        x0 = pad + c * (cell_w + pad)
        y0 = pad + r * (cell_h + pad)
        ox = x0 + (cell_w - tile.width) // 2
        oy = y0 + (cell_h - tile.height) // 2
        canvas.paste(tile, (ox, oy))

        cinfo = color_grade.analyze_frame_color(arr, asset)
        short_name = asset.get('name', '')
        if len(short_name) > 22:
            short_name = short_name[:10] + '..' + short_name[-10:]
        dur = round(float(asset.get('duration', 0)), 1)
        log_badge = f' [LOG:{cinfo["suggested_log_profile"]}]' if cinfo.get('likely_log') else ''
        tag = f'#{offset + idx + 1} {asset["id"][:6]} {short_name} ({dur}s){log_badge}'
        tw = draw.textlength(tag, font=font)
        bg = (140, 48, 16) if cinfo.get('likely_log') else (10, 12, 16)
        draw.rectangle((x0 + 3, y0 + 3, min(x0 + cell_w - 3, x0 + int(tw) + 12), y0 + 26), fill=bg)
        draw.text((x0 + 7, y0 + 5), tag, font=font, fill=(248, 250, 252))
        items.append({
            'index': offset + idx + 1,
            'asset_id': asset['id'],
            'name': asset.get('name', ''),
            'kind': asset.get('kind', ''),
            'duration': round(float(asset.get('duration', 0)), 3),
            'width': asset.get('width', 0),
            'height': asset.get('height', 0),
            'pix_fmt': asset.get('pix_fmt', 'unknown'),
            'likely_log': cinfo['likely_log'],
            'suggested_log_profile': cinfo['suggested_log_profile'],
        })

    buf = io.BytesIO()
    canvas.save(buf, format='JPEG', quality=84)
    next_off = offset + limit if offset + limit < len(visual_assets) else None
    return {
        'mode': 'library_sheet',
        'total_visual_assets': len(visual_assets),
        'offset': offset,
        'count': len(items),
        'next_offset': next_off,
        'items': items,
        'frame': {
            'type': 'image',
            'mimeType': 'image/jpeg',
            'data': base64.b64encode(buf.getvalue()).decode(),
        },
        'note': '全景素材视觉索引图：先凭此图筛选构图匹配的 asset_id（带 [LOG:*] 标记的为疑似灰片，需配置 log_profile 还原），再用 contact_sheet 精挑入点。',
    }


def color_check(args: dict) -> dict:
    """Analyze luma/saturation/bit-depth and detect Log footage for one target or a page of assets."""
    from . import color_grade
    p = core.get_project(args['project_id'])
    if any(args.get(k) for k in ('asset_id', 'export_id', 'reference')):
        target_kind, item = _resolve_target(p, args)
        if item.get('kind') == 'audio':
            raise ValueError('纯音频不支持色彩诊断')
        dur = float(item.get('duration') or 0.0)
        sec = float(args['seconds']) if 'seconds' in args and args['seconds'] is not None else (0.0 if item.get('kind') == 'image' else min(max(0.5, dur * 0.25), max(0.0, dur - 0.1)))
        arr = media.read_frame(item['path'], sec, width=960)
        meta = item
        if 'pix_fmt' not in meta and item.get('kind') != 'image':
            try:
                meta = {**item, **media.probe(item['path'])}
            except Exception:
                pass
        diag = color_grade.analyze_frame_color(arr, meta)
        return {
            'mode': 'color_check',
            'target_kind': target_kind,
            'target_id': item['id'],
            'name': item.get('name', ''),
            'seconds': round(sec, 3),
            **diag,
        }

    visual_assets = [a for a in p.get('assets', []) if a.get('kind') in ('video', 'image') and Path(a.get('path', '')).is_file()]
    if args.get('query'):
        qtext = str(args['query']).lower()
        visual_assets = [a for a in visual_assets if qtext in (a.get('name', '') + ' ' + a.get('path', '')).lower()]
    offset = int(args.get('offset', 0))
    limit = max(1, min(16, int(args.get('limit', 16))))
    page = visual_assets[offset:offset + limit]
    if not page:
        raise ValueError('当前工程没有可诊断的视频或图片素材')

    def _one(asset):
        dur = float(asset.get('duration') or 0.0)
        sec = 0.0 if asset['kind'] == 'image' else min(max(0.5, dur * 0.25), max(0.0, dur - 0.1))
        arr = media.read_frame(asset['path'], sec, width=640)
        diag = color_grade.analyze_frame_color(arr, asset)
        return {'asset_id': asset['id'], 'name': asset.get('name', ''), 'seconds': round(sec, 2), **diag}

    with ThreadPoolExecutor(max_workers=min(6, len(page))) as pool:
        results = list(pool.map(_one, page))
    log_hits = [r for r in results if r['likely_log']]
    return {
        'mode': 'color_check',
        'total_visual_assets': len(visual_assets),
        'offset': offset,
        'count': len(results),
        'next_offset': offset + limit if offset + limit < len(visual_assets) else None,
        'likely_log_count': len(log_hits),
        'items': results,
    }


def inspect(args: dict) -> dict:
    mode = args.get('mode', 'frame')
    if mode == 'library_sheet':
        return library_sheet(args)
    if mode == 'color_check':
        return color_check(args)
    if mode == 'frame':
        frame_args = {
            'project_id': args['project_id'],
            'seconds': float(args.get('seconds', 0.0)),
        }
        for key in ('asset_id', 'export_id', 'reference', 'crop', 'question'):
            if key in args and args[key] is not None:
                frame_args[key] = args[key]
        return agent_api.frame(frame_args)
    if mode == 'contact_sheet':
        return contact_sheet(args)
    if mode == 'audio':
        return audio_clip(args)
    if mode == 'transcribe':
        return transcribe_clip(args)
    if mode == 'scenes':
        return detect_scenes(args)
    if mode == 'silence':
        return detect_silence(args)
    raise ValueError('media_inspect 仅支持 mode=frame / contact_sheet / library_sheet / audio / transcribe / scenes / silence')
