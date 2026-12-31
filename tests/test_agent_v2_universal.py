"""End-to-end tests for Agent Core v2 universal editing workflow & dual-mode MCP."""
from __future__ import annotations

import base64
import json
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
import uvicorn
from fastapi.testclient import TestClient
from PIL import Image

from backend import agent_api, agent_v2, core, media
from backend.server import app


def _make_video_with_audio(path: Path, color: str, freq: int, duration: float = 4.0, size: str = '640x360', fps: int = 30) -> Path:
    media.run([
        'ffmpeg', '-v', 'error', '-y',
        '-f', 'lavfi', '-i', f'color=c={color}:s={size}:r={fps}:d={duration}',
        '-f', 'lavfi', '-i', f'sine=frequency={freq}:sample_rate=48000:duration={duration}',
        '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
        '-c:a', 'aac', '-b:a', '128k',
        '-shortest', str(path),
    ], timeout=60)
    return path


def _make_audio(path: Path, freq: int, duration: float = 5.0) -> Path:
    media.run([
        'ffmpeg', '-v', 'error', '-y',
        '-f', 'lavfi', '-i', f'sine=frequency={freq}:sample_rate=48000:duration={duration}',
        '-c:a', 'pcm_s16le', str(path),
    ], timeout=60)
    return path


def _make_sticker(path: Path, color=(255, 210, 40, 220)) -> Path:
    im = Image.new('RGBA', (160, 90), color)
    im.save(path)
    return path


def _client() -> TestClient:
    return TestClient(app, headers={'X-Workbench': '1'})


def _call_core(client: TestClient, name: str, arguments: dict) -> dict:
    resp = client.post('/api/agent/call', json={'name': name, 'arguments': arguments, 'toolset': 'core'})
    assert resp.status_code == 200, f'{name} failed: {resp.text}'
    return resp.json()


def _wait_job(client: TestClient, job_id: str, timeout: float = 120.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        st = _call_core(client, 'job_manage', {'action': 'status', 'job_id': job_id})
        if st['status'] in ('done', 'error', 'cancelled'):
            return st
        time.sleep(0.25)
    raise AssertionError(f'Job {job_id} timed out')


def test_core_vs_full_toolset_schema_reduction():
    client = _client()
    core_resp = client.get('/api/agent/tools?toolset=core').json()
    full_resp = client.get('/api/agent/tools?toolset=full').json()
    default_resp = client.get('/api/agent/tools').json()

    assert core_resp['toolset'] == 'core'
    assert len(core_resp['tools']) == 15
    assert len(full_resp['tools']) == len(agent_api.TOOLS)
    assert len(default_resp['tools']) == len(agent_api.TOOLS)

    core_chars = len(json.dumps(core_resp['tools'], ensure_ascii=False))
    full_chars = len(json.dumps(full_resp['tools'], ensure_ascii=False))
    # Core v2 schema should cut context size dramatically (>65% smaller).
    assert core_chars < full_chars * 0.35, f'Expected compact schema: core={core_chars}, full={full_chars}'


def test_vertical_vlog_with_clip_audio_speed_dissolve_pip_bgm_and_captions(tmp_path):
    client = _client()
    clip1 = _make_video_with_audio(tmp_path / 'day1_street.mp4', '0x3366cc', 440, duration=4.0)
    clip2 = _make_video_with_audio(tmp_path / 'day1_cafe.mp4', '0xcc5533', 660, duration=4.0)
    bgm = _make_audio(tmp_path / 'bgm.wav', 220, duration=6.0)
    sticker = _make_sticker(tmp_path / 'badge.png')

    # 1. Create a 9:16 60fps vertical timeline-audio project (no narration file required!)
    created = _call_core(client, 'project_manage', {
        'action': 'create',
        'name': '东京竖屏 Vlog 测试',
        'width': 540,
        'height': 960,
        'fps': 60,
        'fit_mode': 'cover',
        'audio_mode': 'timeline',
    })
    pid = created['project_id']
    rev = created['revision']
    assert created['width'] == 540 and created['height'] == 960 and created['fps'] == 60
    assert created['audio_mode'] == 'timeline' and created['fit_mode'] == 'cover'

    # 2. Import media files directly (incremental + fingerprint reuse)
    imp = _call_core(client, 'media_import', {'project_id': pid, 'paths': [str(clip1), str(clip2), str(bgm), str(sticker)]})
    assert imp['imported'] == 4 and imp['errors'] == []
    rev = imp['revision']

    imp_again = _call_core(client, 'media_import', {'project_id': pid, 'paths': [str(clip1)]})
    assert imp_again['imported'] == 0 and imp_again['reused'] == 1 and imp_again['revision'] == rev

    by_name = {a['name']: a['id'] for a in imp['assets']}
    a1, a2, abgm, astk = by_name['day1_street.mp4'], by_name['day1_cafe.mp4'], by_name['bgm.wav'], by_name['badge.png']

    # 3. Multimodal inspection: Contact Sheet + Audio levels
    sheet = _call_core(client, 'media_inspect', {'project_id': pid, 'mode': 'contact_sheet', 'asset_id': a1, 'frames': 6})
    assert sheet['grid']['count'] == 6 and len(sheet['samples']) == 6
    assert sheet['frame']['type'] == 'image' and len(base64.b64decode(sheet['frame']['data'])) > 1000

    aud = _call_core(client, 'media_inspect', {'project_id': pid, 'mode': 'audio', 'asset_id': a1, 'start': 0.5, 'seconds': 1.5})
    assert aud['near_silent'] is False and aud['rms_dbfs'] > -30
    assert aud['audio']['type'] == 'audio'

    # 4. Dry-run and apply timeline with speed, zoom, clip audio, and dissolve transition
    ops = [
        {'op': 'append', 'clip': {'asset_id': a1, 'source_in': 0.2, 'duration': 2.0, 'speed': 1.5, 'zoom': 1.15, 'audio_enabled': True, 'audio_gain_db': -3.0}},
        {'op': 'append', 'clip': {'asset_id': a2, 'source_in': 0.0, 'duration': 2.0, 'transition_in': {'type': 'dissolve', 'duration': 0.4}, 'audio_enabled': True, 'audio_gain_db': -2.0}},
    ]
    dry = _call_core(client, 'timeline_edit', {'project_id': pid, 'expected_revision': rev, 'operations': ops, 'dry_run': True})
    assert dry['dry_run'] is True and dry['can_apply'] is True and dry['scenes'] == 2
    assert core.get_project(pid)['revision'] == rev

    applied = _call_core(client, 'timeline_edit', {'project_id': pid, 'expected_revision': rev, 'operations': ops, 'dry_run': False})
    rev = applied['revision']
    s1_id = applied['operations'][0]['scene_id']
    assert applied['scenes'] == 2 and abs(applied['duration'] - 4.0) < 0.02

    # Optimistic lock rejects stale revision
    stale = client.post('/api/agent/call', json={'name': 'timeline_edit', 'toolset': 'core', 'arguments': {
        'project_id': pid, 'expected_revision': 0, 'operations': [{'op': 'delete', 'scene_id': s1_id}],
    }})
    assert stale.status_code == 400 and '冲突' in stale.json()['detail']

    # 5. Add PiP sticker overlay + double-line label
    ov = _call_core(client, 'overlay_edit', {
        'project_id': pid,
        'expected_revision': rev,
        'scene_id': s1_id,
        'overlays': [{'asset_id': astk, 'x': 0.65, 'y': 0.08, 'w': 0.28, 'h': 0.10, 'opacity': 0.9}],
        'labels': [{'primary': 'Day 1 · 东京', 'secondary': '竖屏 60fps 实拍', 'x': 0.5, 'y': 0.16}],
    })
    rev = ov['revision']

    # 6. Import SRT captions
    cap = _call_core(client, 'caption_edit', {
        'project_id': pid,
        'expected_revision': rev,
        'action': 'import_srt',
        'srt_text': '1\n00:00:00,200 --> 00:00:01,800\n第一段街景原声与加速\n\n2\n00:00:02,200 --> 00:00:03,800\n叠化切入咖啡馆\n',
    })
    rev = cap['revision']
    assert cap['captions_count'] == 2

    # 7. Add BGM with voice_priority ducking (also guards against nested TASK_LOCK deadlock)
    aud_edit = _call_core(client, 'audio_edit', {
        'project_id': pid,
        'expected_revision': rev,
        'music_asset_id': abgm,
        'music_db': -18,
        'ducking': 'voice_priority',
    })
    rev = aud_edit['revision']

    # 8. Render full export and verify actual MP4 output (resolution, fps, non-silent audio, full decode)
    job = _call_core(client, 'render_video', {'project_id': pid, 'mode': 'export'})
    finished = _wait_job(client, job['job_id'])
    assert finished['status'] == 'done', f'Render failed: {finished}'
    export_entry = finished['result']
    out_mp4 = Path(export_entry['path'])
    assert out_mp4.is_file()

    meta = media.probe(out_mp4)
    assert meta['width'] == 540 and meta['height'] == 960
    assert abs(meta['fps'] - 60.0) < 0.5
    assert abs(meta['duration'] - 4.0) < 0.12
    assert meta['has_audio'] is True

    # Confirm actual rendered audio contains real signal (clip audio + BGM)
    wav_check = tmp_path / 'out_audio.wav'
    media.run(['ffmpeg', '-v', 'error', '-y', '-i', out_mp4, '-ar', '48000', '-ac', '2', '-c:a', 'pcm_f32le', wav_check])
    samples, _ = sf.read(wav_check, dtype='float32')
    assert float(np.sqrt(np.mean(samples ** 2))) > 0.01

    # 9. Verify & Deliver export
    chk = _call_core(client, 'export_verify', {'project_id': pid, 'action': 'check', 'export_id': export_entry['id']})
    assert chk['can_copy'] is True

    dest_dir = tmp_path / 'delivered'
    dest_dir.mkdir()
    delivered = _call_core(client, 'export_verify', {
        'project_id': pid,
        'action': 'deliver',
        'export_id': export_entry['id'],
        'destination': str(dest_dir),
    })
    assert Path(delivered['path']).is_file()
    assert delivered['sha256'] == chk['sha256']


def test_timeline_atomic_ops_split_trim_move_delete_and_restore(tmp_path):
    client = _client()
    clip1 = _make_video_with_audio(tmp_path / 'a.mp4', '0x228844', 330, duration=5.0)
    clip2 = _make_video_with_audio(tmp_path / 'b.mp4', '0x884422', 550, duration=5.0)

    created = _call_core(client, 'project_manage', {'action': 'create', 'name': '原子编辑测试', 'preset': '16:9_1080p', 'fps': 30, 'audio_mode': 'timeline'})
    pid = created['project_id']
    imp = _call_core(client, 'media_import', {'project_id': pid, 'paths': [str(clip1), str(clip2)]})
    rev = imp['revision']
    a_id = next(x['id'] for x in imp['assets'] if x['name'] == 'a.mp4')
    b_id = next(x['id'] for x in imp['assets'] if x['name'] == 'b.mp4')

    # Append 2 clips
    r1 = _call_core(client, 'timeline_edit', {
        'project_id': pid,
        'expected_revision': rev,
        'operations': [
            {'op': 'append', 'clip': {'asset_id': a_id, 'source_in': 0.5, 'duration': 2.0, 'speed': 1.5}},
            {'op': 'append', 'clip': {'asset_id': b_id, 'source_in': 0.0, 'duration': 2.0}},
        ],
    })
    rev = r1['revision']
    s1 = r1['operations'][0]['scene_id']
    s2 = r1['operations'][1]['scene_id']

    # Split first clip at 1.0s (speed=1.5 -> right half source_in should advance by 1.5s to 2.0s)
    r2 = _call_core(client, 'timeline_edit', {
        'project_id': pid,
        'expected_revision': rev,
        'operations': [{'op': 'split', 'scene_id': s1, 'at_seconds': 1.0}],
    })
    rev = r2['revision']
    v_before_split = r2['backup_version_id']
    s1_right = r2['operations'][0]['new_scene_id']
    tl = _call_core(client, 'project_inspect', {'project_id': pid, 'section': 'timeline'})
    assert tl['total'] == 3
    assert abs(tl['items'][1]['source_in'] - 2.0) < 0.01

    # Trim, move, and delete in one atomic transaction
    r3 = _call_core(client, 'timeline_edit', {
        'project_id': pid,
        'expected_revision': rev,
        'operations': [
            {'op': 'trim', 'scene_id': s2, 'trim_start': 0.3, 'trim_end': 0.2},
            {'op': 'move', 'scene_id': s2, 'to_index': 0},
            {'op': 'delete', 'scene_id': s1_right},
        ],
    })
    rev = r3['revision']
    tl2 = _call_core(client, 'project_inspect', {'project_id': pid, 'section': 'timeline'})
    assert tl2['total'] == 2
    assert tl2['items'][0]['id'] == s2 and abs(tl2['items'][0]['duration'] - 1.5) < 0.05

    # Restore previous version
    restored = _call_core(client, 'project_manage', {
        'action': 'restore',
        'project_id': pid,
        'expected_revision': rev,
        'version_id': v_before_split,
    })
    assert restored['revision'] == rev + 1
    tl3 = _call_core(client, 'project_inspect', {'project_id': pid, 'section': 'timeline'})
    assert tl3['total'] == 2 and tl3['items'][0]['id'] == s1


def test_real_stdio_mcp_core_mode_and_tool_pack(tmp_path):
    clip = _make_video_with_audio(tmp_path / 'sample.mp4', '0x4477aa', 440, duration=3.0)

    # Start real local uvicorn server bound to an ephemeral port
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    sock.close()

    config = uvicorn.Config(app, host='127.0.0.1', port=port, log_level='error')
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    deadline = time.time() + 10.0
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    assert server.started

    try:
        def run_mcp(msgs):
            proc = subprocess.run(
                [sys.executable, '-X', 'utf8', 'agent_mcp.py', '--url', f'http://127.0.0.1:{port}', '--no-start', '--toolset', 'core'],
                input='\n'.join(json.dumps(m, ensure_ascii=False) for m in msgs) + '\n',
                capture_output=True, text=True, encoding='utf-8', timeout=40,
            )
            assert proc.returncode == 0, proc.stderr
            return {row['id']: row for row in (json.loads(line) for line in proc.stdout.splitlines() if line.strip())}

        # 1. Handshake + list core tools + create project + list tool_pack
        r1 = run_mcp([
            {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'pytest', 'version': '1'}}},
            {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
            {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'workbench_status', 'arguments': {}}},
            {'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call', 'params': {'name': 'project_manage', 'arguments': {'action': 'create', 'name': 'MCP通用测试', 'preset': '9:16_1080p'}}},
            {'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call', 'params': {'name': 'tool_pack', 'arguments': {'action': 'list'}}},
        ])
        tools = r1[2]['result']['tools']
        assert len(tools) == 15
        assert {t['name'] for t in tools} == agent_v2.CORE_TOOL_NAMES

        status_data = json.loads(r1[3]['result']['content'][0]['text'])
        assert status_data['toolset'] == 'core-v2'

        proj = json.loads(r1[4]['result']['content'][0]['text'])
        pid = proj['project_id']

        packs = json.loads(r1[5]['result']['content'][0]['text'])['packs']
        assert len(packs) == 5

        # 2. Import media + Contact Sheet image block + Legacy tool passthrough via tool_pack
        r2 = run_mcp([
            {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18'}},
            {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'media_import', 'arguments': {'project_id': pid, 'paths': [str(clip)]}}},
            {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'tool_pack', 'arguments': {'action': 'describe', 'tool_name': 'narration_read'}}},
            {'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call', 'params': {'name': 'tool_pack', 'arguments': {'action': 'call', 'tool_name': 'quality_check', 'arguments': {'project_id': pid}}}},
        ])
        imp = json.loads(r2[2]['result']['content'][0]['text'])
        aid = imp['assets'][0]['id']

        desc = json.loads(r2[3]['result']['content'][0]['text'])
        assert desc['tool']['name'] == 'narration_read'

        qc = json.loads(r2[4]['result']['content'][0]['text'])
        assert 'issues' in qc

        # 3. Verify contact sheet arrives as real MCP image block + JSON metadata
        r3 = run_mcp([
            {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18'}},
            {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'media_inspect', 'arguments': {'project_id': pid, 'mode': 'contact_sheet', 'asset_id': aid, 'frames': 4}}},
        ])
        blocks = r3[2]['result']['content']
        assert any(b['type'] == 'image' and b['mimeType'] == 'image/jpeg' for b in blocks)
        meta_block = next(b for b in blocks if b['type'] == 'text')
        assert json.loads(meta_block['text'])['grid']['count'] == 4
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_motion_caption_styles_transitions_and_pip_video_audio(tmp_path):
    client = _client()
    # Photo for Ken Burns motion
    photo = tmp_path / 'photo.png'
    im = Image.new('RGB', (800, 600), (40, 120, 200))
    im.save(photo)

    # Silent main screen-recording video
    main_vid = tmp_path / 'screen.mp4'
    media.run([
        'ffmpeg', '-v', 'error', '-y',
        '-f', 'lavfi', '-i', 'color=c=0x224466:s=640x360:r=30:d=3.0',
        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(main_vid),
    ], timeout=60)

    # Talking-head PiP video WITH audio (880Hz)
    pip_vid = _make_video_with_audio(tmp_path / 'pip_cam.mp4', '0xdd8822', 880, duration=3.0, size='320x180', fps=30)

    created = _call_core(client, 'project_manage', {
        'action': 'create',
        'name': '教程画中画与运镜测试',
        'width': 640,
        'height': 360,
        'fps': 30,
        'fit_mode': 'cover',
        'audio_mode': 'timeline',
        'caption_style': {'preset': 'card', 'position': 'lower_third', 'bg_opacity': 0.78},
    })
    pid = created['project_id']
    imp = _call_core(client, 'media_import', {'project_id': pid, 'paths': [str(photo), str(main_vid), str(pip_vid)]})
    rev = imp['revision']
    by_name = {a['name']: a['id'] for a in imp['assets']}

    r_tl = _call_core(client, 'timeline_edit', {
        'project_id': pid,
        'expected_revision': rev,
        'operations': [
            {'op': 'append', 'clip': {'asset_id': by_name['photo.png'], 'duration': 1.5, 'motion': {'kind': 'zoom_in', 'amount': 0.2}}},
            {'op': 'append', 'clip': {
                'asset_id': by_name['screen.mp4'], 'duration': 2.0,
                'transition_in': {'type': 'wipe_left', 'duration': 0.4},
                'transition_out': {'type': 'fade_black', 'duration': 0.4},
            }},
        ],
    })
    rev = r_tl['revision']
    s2 = r_tl['operations'][1]['scene_id']

    # Add video PiP overlay WITH border + audio_enabled=True
    r_ov = _call_core(client, 'overlay_edit', {
        'project_id': pid,
        'expected_revision': rev,
        'scene_id': s2,
        'overlays': [{
            'asset_id': by_name['pip_cam.mp4'],
            'x': 0.68, 'y': 0.08, 'w': 0.28, 'h': 0.28,
            'start': 0.1, 'end': 1.8, 'source_in': 0.0,
            'audio_enabled': True, 'audio_gain_db': -3.0,
            'border_width': 4, 'border_color': '#FFE45E',
        }],
    })
    rev = r_ov['revision']

    r_cap = _call_core(client, 'caption_edit', {
        'project_id': pid,
        'expected_revision': rev,
        'action': 'replace',
        'captions': [{'start': 0.2, 'end': 3.0, 'text': '卡片字幕条与画中画原声测试'}],
    })
    rev = r_cap['revision']

    job = _call_core(client, 'render_video', {'project_id': pid, 'mode': 'export'})
    done = _wait_job(client, job['job_id'])
    assert done['status'] == 'done', done
    out_mp4 = Path(done['result']['path'])
    assert out_mp4.is_file()

    # Main video was silent, so audible signal proves PiP video audio was mixed in!
    wav_check = tmp_path / 'pip_mix.wav'
    media.run(['ffmpeg', '-v', 'error', '-y', '-i', out_mp4, '-ar', '48000', '-ac', '2', '-c:a', 'pcm_f32le', wav_check])
    samples, _ = sf.read(wav_check, dtype='float32')
    assert float(np.sqrt(np.mean(samples ** 2))) > 0.01

    # Verify final frame fades toward black due to transition_out=fade_black
    last_frame = media.read_frame(out_mp4, 3.45, width=320)
    assert float(np.mean(last_frame)) < 45.0


def test_local_scene_cut_and_silence_jump_cut_detection(tmp_path):
    client = _client()
    # 3 distinct solid-color scenes (red 2s, white 2s, black 2s)
    multi = tmp_path / 'multi_scene.mp4'
    media.run([
        'ffmpeg', '-v', 'error', '-y',
        '-f', 'lavfi', '-i', 'color=c=red:s=320x180:r=30:d=2',
        '-f', 'lavfi', '-i', 'color=c=white:s=320x180:r=30:d=2',
        '-f', 'lavfi', '-i', 'color=c=black:s=320x180:r=30:d=2',
        '-filter_complex', '[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]',
        '-map', '[v]', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(multi),
    ], timeout=60)

    # Audio with 1.5s tone + 1.2s silence + 1.5s tone
    sr = 16000
    t = np.arange(int(sr * 1.5)) / sr
    tone = (0.3 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
    gap = np.zeros(int(sr * 1.2), dtype=np.float32)
    speech_wav = tmp_path / 'talk_with_pause.wav'
    sf.write(speech_wav, np.concatenate([tone, gap, tone]), sr)

    created = _call_core(client, 'project_manage', {'action': 'create', 'name': '智能感知测试'})
    pid = created['project_id']
    imp = _call_core(client, 'media_import', {'project_id': pid, 'paths': [str(multi), str(speech_wav)]})
    by_name = {a['name']: a['id'] for a in imp['assets']}

    sc = _call_core(client, 'media_inspect', {'project_id': pid, 'mode': 'scenes', 'asset_id': by_name['multi_scene.mp4']})
    assert sc['scene_count'] == 3 and len(sc['cut_times']) == 2
    assert abs(sc['cut_times'][0] - 2.0) < 0.4 and abs(sc['cut_times'][1] - 4.0) < 0.4

    sil = _call_core(client, 'media_inspect', {'project_id': pid, 'mode': 'silence', 'asset_id': by_name['talk_with_pause.wav']})
    assert sil['silence_count'] == 1
    assert len(sil['speech_ranges']) == 2
    assert sil['total_silence_seconds'] >= 1.0


def test_yingxu_cli_direct_end_to_end_and_save_media(tmp_path):
    clip = _make_video_with_audio(tmp_path / 'cli_clip.mp4', '0x33aa77', 520, duration=2.5, size='320x180', fps=30)
    data_dir = tmp_path / 'cli_data'
    media_out = tmp_path / 'saved_media'
    env = {'AICUT_DATA_DIR': str(data_dir), 'PYTHONUTF8': '1'}

    def run_cli(*cli_args):
        import os
        full_env = {**os.environ, **env}
        proc = subprocess.run(
            [sys.executable, '-X', 'utf8', 'yingxu_cli.py', '--direct', *cli_args],
            capture_output=True, text=True, encoding='utf-8', env=full_env, timeout=120,
        )
        assert proc.returncode == 0, f'CLI failed: {proc.stderr}\n{proc.stdout}'
        return json.loads(proc.stdout)

    tools = run_cli('tools')
    assert tools['count'] == 15

    # Ensure calling without --json never hangs on non-TTY stdin
    status_no_json = run_cli('call', 'workbench_status')
    assert status_no_json['toolset'] == 'core-v2'

    sch = run_cli('schema', 'timeline_edit')
    assert sch['name'] == 'timeline_edit'

    proj = run_cli('call', 'project_manage', '--json', json.dumps({'action': 'create', 'name': 'CLI测试', 'width': 320, 'height': 180, 'fps': 30}))
    pid = proj['project_id']

    imp = run_cli('call', 'media_import', '--json', json.dumps({'project_id': pid, 'paths': [str(clip)]}))
    aid = imp['assets'][0]['id']
    rev = imp['revision']

    sheet = run_cli('call', 'media_inspect', '--json', json.dumps({'project_id': pid, 'mode': 'contact_sheet', 'asset_id': aid, 'frames': 4}), '--save-media', str(media_out))
    saved_jpg = Path(sheet['frame']['saved_path'])
    assert saved_jpg.is_file() and saved_jpg.stat().st_size > 1000

    run_cli('call', 'timeline_edit', '--json', json.dumps({'project_id': pid, 'expected_revision': rev, 'operations': [{'op': 'append', 'clip': {'asset_id': aid, 'duration': 2.0}}]}))

    rendered = run_cli('call', 'render_video', '--json', json.dumps({'project_id': pid, 'mode': 'export'}), '--wait')
    assert rendered['job']['status'] == 'done'
    assert Path(rendered['job']['result']['path']).is_file()


def test_cinematic_hero_titles_lighting_clean_captions_library_sheet_and_tighten(tmp_path):
    client = _client()
    # Two distinct video clips + one photo
    c1 = _make_video_with_audio(tmp_path / 'nas_left.mp4', '0x446688', 440, duration=3.0, size='640x360', fps=30)
    c2 = _make_video_with_audio(tmp_path / 'nas_right.mp4', '0x886644', 550, duration=3.0, size='640x360', fps=30)

    # Voiceover with long internal pause (1.2s tone + 0.9s silence + 1.2s tone = 3.3s)
    sr = 16000
    t = np.arange(int(sr * 1.2)) / sr
    tone = (0.3 * np.sin(2 * np.pi * 380 * t)).astype(np.float32)
    gap = np.zeros(int(sr * 0.9), dtype=np.float32)
    voice = tmp_path / 'voice_loose.wav'
    sf.write(voice, np.concatenate([tone, gap, tone]), sr)

    created = _call_core(client, 'project_manage', {
        'action': 'create',
        'name': '电影感合成与紧致口播测试',
        'width': 640,
        'height': 360,
        'fps': 30,
        'fit_mode': 'cover',
        'audio_mode': 'narration',
        'caption_style': {'preset': 'clean', 'position': 'bottom', 'font_size': 38, 'strip_punctuation': True},
    })
    pid = created['project_id']

    # 1. Fast scan import
    imp = _call_core(client, 'media_import', {'project_id': pid, 'paths': [str(c1), str(c2), str(voice)], 'fast_scan': True})
    assert imp['imported'] == 3 and imp['errors'] == []
    rev = imp['revision']
    by_name = {a['name']: a['id'] for a in imp['assets']}

    # 2. Library visual index sheet across all visual assets
    lib = _call_core(client, 'media_inspect', {'project_id': pid, 'mode': 'library_sheet', 'limit': 16})
    assert lib['total_visual_assets'] == 2 and lib['count'] == 2
    assert lib['frame']['type'] == 'image' and len(base64.b64decode(lib['frame']['data'])) > 1000

    # 3. Bind narration + auto-tighten pauses via audio_edit (100% inside Core v2!)
    aud = _call_core(client, 'audio_edit', {
        'project_id': pid,
        'expected_revision': rev,
        'narration_asset_id': by_name['voice_loose.wav'],
        'tighten_narration': {'enabled': True, 'threshold_db': -38.0, 'min_silence': 0.25, 'keep_gap': 0.10},
        'auto_sfx': False,
    })
    rev = aud['revision']
    tr = aud['tighten_narration']
    assert tr['saved_seconds'] >= 0.65
    assert tr['after_duration'] < 2.75
    tight_frames = max(30, int(round(tr['after_duration'] * 30)))
    f1 = tight_frames // 2
    f2 = tight_frames - f1

    # 4. Build timeline with keyframed dark-to-bright reveal, left spotlight, and hero titles (incl. behind_subject)
    tl = _call_core(client, 'timeline_edit', {
        'project_id': pid,
        'expected_revision': rev,
        'operations': [{
            'op': 'replace_all',
            'clips': [
                {
                    'asset_id': by_name['nas_left.mp4'],
                    'frames': f1,
                    'lighting': {
                        'brightness_keyframes': [{'t': 0.0, 'value': 0.12}, {'t': 0.8, 'value': 1.0}],
                        'spotlight': {'side': 'left', 'dim_other': 0.35, 'start': 0.0, 'end': 2.0},
                        'vignette': 0.3,
                    },
                    'hero_titles': [{
                        'text': 'RK3588C',
                        'x': 0.5, 'y': 0.22, 'size': 2.0,
                        'opacity': 0.92, 'glow': 0.35, 'animation': 'blur_in',
                        'behind_subject': True,
                    }],
                },
                {
                    'asset_id': by_name['nas_right.mp4'],
                    'frames': f2,
                    'hero_titles': [{
                        'text': '满血版',
                        'subtitle': 'RK3588',
                        'x': 0.5, 'y': 0.24, 'size': 2.2,
                        'animation': 'slide_up', 'behind_subject': False,
                    }],
                },
            ],
        }],
    })
    rev = tl['revision']

    # 5. Clean subtitle with punctuation that should be auto-stripped during render
    cap = _call_core(client, 'caption_edit', {
        'project_id': pid,
        'expected_revision': rev,
        'action': 'replace',
        'captions': [{'start': 0.05, 'end': tr['after_duration'] - 0.05, 'text': '一台用的是 RK3588C，另一台是满血版！'}],
    })
    rev = cap['revision']

    # 6. Render & verify actual frames (first frame dark from brightness_keyframes, mid frame bright)
    job = _call_core(client, 'render_video', {'project_id': pid, 'mode': 'export'})
    done = _wait_job(client, job['job_id'])
    assert done['status'] == 'done', done
    out_mp4 = Path(done['result']['path'])
    assert out_mp4.is_file()

    f_start = media.read_frame(out_mp4, 0.0, width=320)
    f_mid = media.read_frame(out_mp4, 0.9, width=320)
    assert float(np.mean(f_mid)) > float(np.mean(f_start)) + 25.0


def test_color_science_log_recovery_color_check_and_high_quality_render(tmp_path):
    from backend import color_grade
    client = _client()

    # 1. Pure math check: S-Log3 gray ramp keeps neutrals neutral & expands dynamic range
    gray_slog = np.array([[[0.16, 0.16, 0.16], [0.42, 0.42, 0.42], [0.58, 0.58, 0.58]]], dtype=np.float64)
    graded_gray = color_grade.apply_grade_float(gray_slog, {'log_profile': 'slog3'})
    # Neutrals stay neutral (R == G == B)
    assert np.allclose(graded_gray[..., 0], graded_gray[..., 1], atol=1e-4)
    assert np.allclose(graded_gray[..., 1], graded_gray[..., 2], atol=1e-4)
    # Highlights expand substantially upward compared to flat input
    assert float(graded_gray[0, 2, 0]) > 0.72 and float(graded_gray[0, 0, 0]) < 0.12

    # 2. Synthesize a flat 10-bit 4:2:2 pseudo-S-Log3 clip (high floor ~42, low ceiling ~130, low sat)
    flat_img = tmp_path / 'flat_slog3.png'
    arr = np.zeros((360, 640, 3), dtype=np.uint8)
    arr[:, :320] = [46, 48, 52]
    arr[:, 320:] = [126, 128, 130]
    arr[90:270, 200:440] = [88, 94, 102]
    Image.fromarray(arr).save(flat_img)

    slog_vid = tmp_path / 'C9999_slog3.mp4'
    media.run([
        'ffmpeg', '-v', 'error', '-y', '-loop', '1', '-i', str(flat_img), '-t', '2.0',
        '-vf', 'fps=30', '-c:v', 'libx264', '-pix_fmt', 'yuv422p10le',
        '-color_range', 'pc', str(slog_vid),
    ], timeout=60)

    created = _call_core(client, 'project_manage', {
        'action': 'create',
        'name': '色彩科学与高画质测试',
        'width': 640,
        'height': 360,
        'fps': 30,
        'fit_mode': 'cover',
        'audio_mode': 'timeline',
        'color_grade': {'preset': 'clean_bright'},
        'export_quality': 'high',
    })
    pid = created['project_id']
    imp = _call_core(client, 'media_import', {'project_id': pid, 'paths': [str(slog_vid)], 'fast_scan': True})
    aid = imp['assets'][0]['id']
    rev = imp['revision']

    # 3. Auto color_check detects flat 10-bit 4:2:2 clip as likely S-Log3
    chk = _call_core(client, 'media_inspect', {'project_id': pid, 'mode': 'color_check', 'asset_id': aid})
    assert chk['likely_log'] is True
    assert chk['suggested_log_profile'] == 'slog3'

    # library_sheet also surfaces likely_log metadata
    ls = _call_core(client, 'media_inspect', {'project_id': pid, 'mode': 'library_sheet'})
    assert ls['items'][0]['likely_log'] is True
    assert ls['items'][0]['suggested_log_profile'] == 'slog3'

    # 4. Timeline with motion + per-scene slog3 recovery -> render at quality='high'
    tl = _call_core(client, 'timeline_edit', {
        'project_id': pid,
        'expected_revision': rev,
        'operations': [{
            'op': 'append',
            'clip': {
                'asset_id': aid,
                'duration': 1.2,
                'motion': {'kind': 'zoom_in', 'amount': 0.1},
                'color_grade': {'log_profile': 'slog3', 'sharpen': 0.3},
            },
        }],
    })
    rev = tl['revision']

    job = _call_core(client, 'render_video', {'project_id': pid, 'mode': 'export', 'quality': 'high'})
    done = _wait_job(client, job['job_id'])
    assert done['status'] == 'done', done
    out_mp4 = Path(done['result']['path'])
    assert out_mp4.is_file()
    q_meta = json.loads(Path(done['result']['quality']).read_text(encoding='utf-8'))
    assert q_meta['quality_profile'] == 'high'

    # Verify recovered frame actually expanded highlight & dynamic range vs flat source
    rec_frame = media.read_frame(out_mp4, 0.5, width=640)
    rec_luma = 0.2126 * rec_frame[:, :, 0] + 0.7152 * rec_frame[:, :, 1] + 0.0722 * rec_frame[:, :, 2]
    p5, p95 = np.percentile(rec_luma, [5, 95])
    assert p95 > 165.0 and (p95 - p5) > 130.0
