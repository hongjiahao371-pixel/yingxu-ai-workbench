"""Agent-friendly JSON CLI for Yingxu AI Editing Workbench (Core v2).

Supports two modes:
- Default (HTTP): connects to the running local workbench at the port recorded in
  data/server.port (falls back to the first free local port)
- --direct: runs in-process without needing a background HTTP server (ideal for
  CLI agents, scripts, and isolated AICUT_DATA_DIR runs; use --wait with render_video)

Examples:
  python -X utf8 yingxu_cli.py tools
  python -X utf8 yingxu_cli.py schema timeline_edit
  python -X utf8 yingxu_cli.py --direct call project_manage --json '{"action":"create","name":"Vlog","preset":"9:16_1080p"}'
  python -X utf8 yingxu_cli.py --direct call media_inspect --json '{"project_id":"...","mode":"contact_sheet","asset_id":"..."}' --save-media ./tmp_frames
  python -X utf8 yingxu_cli.py --direct call render_video --json '{"project_id":"...","mode":"export"}' --wait
"""
from __future__ import annotations

import argparse
import base64
import binascii
import json
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

import wb_port


def _http_request(base_url: str, path: str, body: dict | None = None, timeout: int = 120) -> dict:
    parsed = urlparse(base_url)
    if parsed.hostname not in ('127.0.0.1', 'localhost', '::1') or parsed.scheme != 'http':
        raise ValueError('仅支持连接本机工作台地址 (127.0.0.1 / localhost)')
    req = urllib.request.Request(
        base_url.rstrip('/') + path,
        data=None if body is None else json.dumps(body, ensure_ascii=False, allow_nan=False).encode('utf-8'),
        headers={'X-Workbench': '1', 'Content-Type': 'application/json'},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read()).get('detail', f'HTTP {exc.code}')
        except Exception:
            detail = f'HTTP {exc.code}'
        raise ValueError(str(detail)) from None
    except OSError as exc:
        raise ValueError(f'无法连接本机工作台 {base_url}（可先启动 launch.py，或加 --direct 参数本地直连）：{exc}') from None


def _load_direct():
    from backend import agent_api, agent_v2, server
    return agent_api, agent_v2, server


_MEDIA_EXT = {'image/jpeg': '.jpg', 'image/jpg': '.jpg', 'image/png': '.png',
              'audio/wav': '.wav', 'audio/x-wav': '.wav', 'audio/mpeg': '.mp3', 'audio/mp3': '.mp3'}


def _save_media_blocks(value: dict, out_dir: Path, prefix: str) -> dict:
    """Write just the media fields emitted by the MCP bridge, in its media order."""
    if not isinstance(value, dict):
        return value
    result = dict(value)
    name = re.sub(r'[^a-zA-Z0-9_-]', '_', prefix)[:48] or 'clip'
    created: list[Path] = []

    def save(row, key, location):
        item = row.get(key)
        if not isinstance(item, dict) or 'data' not in item:
            return
        kind = 'image' if key == 'frame' else 'audio'
        mime = item.get('mimeType', 'image/jpeg' if kind == 'image' else 'audio/wav')
        if (item.get('type') != kind or not isinstance(mime, str)
                or not mime.startswith(kind + '/') or mime not in _MEDIA_EXT):
            raise ValueError(f'{location} 的媒体类型无法识别')
        payload = item['data']
        if not isinstance(payload, str) or not payload:
            raise ValueError(f'{location} 缺少媒体数据')
        try:
            raw = base64.b64decode(payload, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError(f'{location} 的媒体数据无法解码') from None
        index = len(created)
        # Exclusive creation also covers parallel calls and duplicate source names.
        with tempfile.NamedTemporaryFile(dir=out_dir, prefix=f'{name}_{index:02d}_',
                                         suffix=_MEDIA_EXT[mime], delete=False) as f:
            path = Path(f.name)
            created.append(path)
            f.write(raw)
        row[key] = {k: v for k, v in item.items() if k != 'data'}
        row[key].update(mimeType=mime, saved_path=str(path.resolve()), media_index=index,
                        byte_count=len(raw))

    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        save(result, 'frame', 'frame')
        for group in ('source_frames', 'sequence_frames', 'comparison_frames'):
            if not isinstance(result.get(group), list):
                continue
            result[group] = [dict(r) if isinstance(r, dict) else r for r in result[group]]
            for i, row in enumerate(result[group]):
                if isinstance(row, dict):
                    save(row, 'frame', f'{group}[{i}].frame')
        save(result, 'audio', 'audio')
    except BaseException:
        # No caller has received the paths yet. Leave pre-existing files untouched.
        for path in created:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    return result


def _parse_json_args(args_ns) -> dict:
    if args_ns.file:
        raw = Path(args_ns.file).read_text(encoding='utf-8-sig')
    elif args_ns.json == '-' or getattr(args_ns, 'stdin', False):
        raw = sys.stdin.read().strip() or '{}'
    elif args_ns.json is not None:
        raw = args_ns.json
    else:
        raw = '{}'
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError('工具参数必须是 JSON 对象')
    return value


def _wait_job(job_id: str, *, direct: bool, url: str, timeout: float) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if direct:
            _, agent_v2, server = _load_direct()
            st = agent_v2.execute('job_manage', {'action': 'status', 'job_id': job_id}, server.start_job)
        else:
            st = _http_request(url, '/api/agent/call', {'name': 'job_manage', 'arguments': {'action': 'status', 'job_id': job_id}, 'toolset': 'core'})
        if st.get('status') in ('done', 'error', 'cancelled'):
            return st
        time.sleep(0.3)
    raise ValueError(f'等待任务 {job_id} 超时（>{timeout}s）')


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')

    parser = argparse.ArgumentParser(description='映序 AI 剪辑工作台 · Agent 命令行工具（Core v2）')
    parser.add_argument('--url', default=None, help='本机工作台 HTTP 地址（默认按端口文件/可用端口解析）')
    parser.add_argument('--direct', action='store_true', help='进程内直连工作台后端，无需启动 HTTP 服务')
    parser.add_argument('--toolset', choices=('core', 'full'), default='core', help='工具集模式（默认 core 15 项通用工具）')

    sub = parser.add_subparsers(dest='command', required=True)

    sub.add_parser('tools', help='列出可用工具名称与简介')

    p_schema = sub.add_parser('schema', help='查看指定工具的完整 JSON Schema')
    p_schema.add_argument('tool_name', help='工具名')

    p_call = sub.add_parser('call', help='调用指定工具并输出结构化 JSON')
    p_call.add_argument('tool_name', help='工具名')
    p_call.add_argument('--json', default=None, help='JSON 对象参数字符串（传 - 表示从 stdin 读取）')
    p_call.add_argument('--file', default=None, help='从 JSON 文件读取参数')
    p_call.add_argument('--stdin', action='store_true', help='从标准输入读取 JSON 参数')
    p_call.add_argument('--save-media', default=None, help='保存主图、原片多帧、镜头组图、对照帧和音频。保留时间与编号，在各媒体块返回 saved_path 和从 0 开始的 media_index')
    p_call.add_argument('--wait', action='store_true', help='若返回 job_id，自动阻塞等待任务完成')
    p_call.add_argument('--timeout', type=float, default=600.0, help='--wait 超时秒数（默认 600）')

    p_wait = sub.add_parser('wait', help='等待指定后台任务完成')
    p_wait.add_argument('job_id', help='任务编号')
    p_wait.add_argument('--timeout', type=float, default=600.0, help='超时秒数（默认 600）')

    ns = parser.parse_args(argv)
    if ns.url is None:
        try:
            ns.url = wb_port.base_url()
        except Exception:
            ns.url = f'http://127.0.0.1:{wb_port.PREFERRED_PORT}'
    try:
        if ns.command == 'tools':
            if ns.direct:
                agent_api, agent_v2, _ = _load_direct()
                tools = agent_v2.CORE_TOOLS if ns.toolset == 'core' else agent_api.TOOLS
            else:
                tools = _http_request(ns.url, f'/api/agent/tools?toolset={ns.toolset}')['tools']
            out = {'toolset': ns.toolset, 'count': len(tools), 'tools': [{'name': t['name'], 'description': t['description']} for t in tools]}
            print(json.dumps(out, ensure_ascii=False, indent=2))
            return 0

        if ns.command == 'schema':
            if ns.direct:
                agent_api, agent_v2, _ = _load_direct()
                pool = agent_v2.CORE_TOOLS + [t for t in agent_api.TOOLS if t['name'] not in agent_v2.CORE_TOOL_NAMES]
            else:
                pool = _http_request(ns.url, f'/api/agent/tools?toolset={ns.toolset}')['tools']
            entry = next((t for t in pool if t['name'] == ns.tool_name), None)
            if not entry:
                raise ValueError(f'找不到工具：{ns.tool_name}')
            print(json.dumps(entry, ensure_ascii=False, indent=2))
            return 0

        if ns.command == 'wait':
            res = _wait_job(ns.job_id, direct=ns.direct, url=ns.url, timeout=ns.timeout)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get('status') == 'done' else 1

        if ns.command == 'call':
            params = _parse_json_args(ns)
            if ns.direct:
                agent_api, agent_v2, server = _load_direct()
                use_v2 = (ns.toolset == 'core' and ns.tool_name in agent_v2.CORE_TOOL_NAMES) or (
                    ns.toolset != 'full' and ns.tool_name in agent_v2.CORE_TOOL_NAMES and ns.tool_name not in {t['name'] for t in agent_api.TOOLS}
                )
                fn = agent_v2.execute if use_v2 else agent_api.execute
                res = fn(ns.tool_name, params, server.start_job)
            else:
                res = _http_request(ns.url, '/api/agent/call', {'name': ns.tool_name, 'arguments': params, 'toolset': ns.toolset})

            if ns.wait and isinstance(res, dict) and res.get('job_id'):
                job_res = _wait_job(res['job_id'], direct=ns.direct, url=ns.url, timeout=ns.timeout)
                res = {'submitted': res, 'job': job_res}
                if job_res.get('status') != 'done':
                    print(json.dumps(res, ensure_ascii=False, indent=2))
                    return 1

            if ns.save_media:
                res = _save_media_blocks(res, Path(ns.save_media), ns.tool_name)

            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

    except (ValueError, json.JSONDecodeError, OSError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
