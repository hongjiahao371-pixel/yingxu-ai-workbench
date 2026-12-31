"""用本机原片建立映序 0.36 的视觉样本，或给一稿绑定图注模板。"""
import argparse
import json
import os
from pathlib import Path
import re
import stat

import av
import cv2
import numpy as np
from PIL import Image, ImageOps

from backend import content_watch, local_clip
from backend.revision_review import digest, finite, need


IMAGES = {'.png': 'PNG', '.jpg': 'JPEG', '.jpeg': 'JPEG'}
VIDEOS = {'.mp4': 'mov', '.mov': 'mov', '.mkv': 'matroska', '.webm': 'matroska', '.avi': 'avi'}


def local_file(raw, base=None, output=False):
    """在接触文件系统前排除协议与网络共享，逐级拒绝重解析点。"""
    need(isinstance(raw, str) and raw and raw == raw.strip(), '请填写本机文件路径')
    name = raw.replace('\\', '/')
    need(not name.startswith('//') and ':' not in re.sub(r'^[a-zA-Z]:/', '', name)
         and '..' not in name.split('/') and not re.search(r'[\x00-\x1f<>|?*"]', name),
         '路径不能引用网络、设备、数据流或上级目录')
    path = Path(name)
    need(not path.anchor or path.is_absolute(), '请使用完整路径或普通相对路径')
    path = (base or Path.cwd()) / path
    if os.name == 'nt':
        import ctypes
        need(not path.anchor.startswith('\\\\') and
             ctypes.windll.kernel32.GetDriveTypeW(path.anchor) in (2, 3, 5, 6), '只允许本机磁盘')
        for part in path.parts[1:]:
            need(not part.endswith((' ', '.')) and not re.match(
                r'^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³]) *(\.|$)', part, re.I),
                '不能使用设备名或含糊的文件名')
    for p in [*reversed(path.parents), path]:
        try:
            info = p.lstat()
        except FileNotFoundError:
            if output and p == path:
                return path
            raise ValueError(f'本机文件或目录不存在 {p.name}') from None
        need(not stat.S_ISLNK(info.st_mode) and not (
            getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
            '路径中不能包含链接或重解析点')
    need(not output, '输出已存在，请另选新文件')
    need(stat.S_ISREG(info.st_mode), '只接受本机普通文件')
    return path


def unique_keys(pairs):
    obj = dict(pairs)
    need(len(obj) == len(pairs), 'JSON 含重复字段')
    return obj


def read_json(path):
    need(path.suffix.lower() == '.json' and path.stat().st_size <= 64 * 1024**2, '请输入不超过 64 MiB 的 JSON')
    try:
        obj = json.loads(path.read_text('utf-8-sig'), object_pairs_hook=unique_keys)
        need(isinstance(obj, dict), 'JSON 最外层应为对象')
        digest(obj)  # 同时拒绝 NaN、Infinity、指数溢出和无效 Unicode。
        return obj
    except (json.JSONDecodeError, UnicodeError, RecursionError) as err:
        raise ValueError(f'{path.name} 不是有效的 UTF-8 JSON') from err


def fields(item, keys, where):
    need(isinstance(item, dict) and set(item) == set(keys.split()), f'{where} 仅允许且必须有 {keys}')


def valid_tag(value):
    return (isinstance(value, str) and 0 < len(value) <= 80 and value == value.strip()
            and value.isprintable() and not re.search(r'[:/\\]', value))


def pair(value, low):
    return isinstance(value, list) and len(value) == 2 and all(type(n) is int and low <= n <= 8192 for n in value)


def read_image(path, layer=False):
    with Image.open(path, formats=[IMAGES[path.suffix.lower()]]) as image:
        need(not getattr(image, 'is_animated', False) and max(image.size) <= 8192
             and image.width * image.height <= 36_000_000, '需要单张图片，最长边 8192，至多 3600 万像素')
        if layer:
            need('A' in image.getbands() or 'transparency' in image.info, '图注 PNG 需带透明通道')
            rgba = np.asarray(image.convert('RGBA'))
            need(rgba[:, :, 3].min() < 255, '请使用带透明区域的图注 PNG')
            return rgba
        rgb = ImageOps.exif_transpose(image).convert('RGB')
        return cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR)


def reject_external(*args):
    raise ValueError('原片不能引用其他文件或网络资源')


def sample_frames(path, wanted):
    if path.suffix.lower() in IMAGES:
        yield None, read_image(path)
        return
    # 固定容器，禁用二次打开。按解码输出帧号取样，变帧率原片也不按秒估算。
    with path.open('rb') as handle, av.open(handle, format=VIDEOS[path.suffix.lower()],
            io_open=reject_external, options={'protocol_whitelist': 'none', 'max_pixels': '36000000'}) as video:
        need(video.streams.video, '原片没有视频流')
        stream = video.streams.video[0]
        stream.thread_count = 4
        last = max(wanted)
        for index, frame in enumerate(video.decode(stream)):
            if index in wanted:
                need(not frame.is_corrupt, f'原片第 {index} 帧损坏')
                image = frame.to_ndarray(format='bgr24')
                yield index, np.rot90(image, (int(frame.rotation or 0) // 90) % 4)
            if index == last:
                return
        raise ValueError(f'{path.name} 的样本帧号 {last} 超出视频长度')


def make_bank(cfg, manifest, base, verify_titles):
    need(type(cfg.get('edition')) is int and cfg['edition'] in (36,37,38,39,40,41,42,43,44,45,46,47) and finite(cfg.get('fps'))
         and 1 <= cfg['fps'] <= 240 and isinstance(cfg.get('units'), list) and cfg['units']
         and isinstance(cfg.get('assets'), dict) and cfg['assets'], '需要包含帧率、分段和素材的 0.36 至 0.47 配置')
    need(all(type(cfg.get(k, False)) is bool for k in ('verify_titles', 'require_content')), '复核开关应为布尔值')
    fields(manifest, 'samples', '样本清单')
    rows = manifest['samples']
    need(isinstance(rows, list) and 2 <= len(rows) <= 256, '需要 2 至 256 个样本')
    groups, roles_by_name = {}, {}
    for i, row in enumerate(rows):
        where = f'samples[{i}]'
        need(isinstance(row, dict) and isinstance(row.get('path'), str), f'{where} 缺少 path')
        ext = Path(row['path']).suffix.lower()
        need(ext in IMAGES or ext in VIDEOS, f'{where} 原片格式不支持')
        fields(row, 'path name roles frame' if ext in VIDEOS else 'path name roles', where)
        frame = row.get('frame')
        need(ext in IMAGES or type(frame) is int and frame >= 0, f'{where} 帧号应为非负整数')
        name, roles = row['name'], row['roles']
        need(valid_tag(name) and isinstance(roles, list) and roles and all(map(valid_tag, roles))
             and len(set(roles)) == len(roles), f'{where} 名称或用途无效，不能含路径或重复用途')
        need(roles_by_name.setdefault(name, set(roles)) == set(roles), f'{where} 同名样本的用途应一致')
        group = groups.setdefault(local_file(row['path'], base), {})
        need(frame not in group, f'{where} 重复引用同一帧')
        group[frame] = i
    need(len(roles_by_name) >= 2, '至少标注两种不同名称，才能比较相似度')
    examples = [None] * len(rows)
    for path, wanted in groups.items():
        for frame, image in sample_frames(path, wanted):
            i = wanted[frame]
            view = cv2.resize(image, (640, 360), interpolation=cv2.INTER_AREA)
            examples[i] = (rows[i]['name'], rows[i]['roles'], view)
    root = os.environ.get('YINGXU_CLIP_DIR') or str(local_clip.DEFAULT)
    for filename in local_clip.FILES:
        local_file(os.path.join(root, filename))
    result = dict(cfg, content_bank=content_watch.bank(examples), require_content=True)
    if verify_titles:
        result['verify_titles'] = True
    return result


def bind_labels(record, manifest, base):
    plan, report = record.get('plan'), record.get('report')
    need(isinstance(plan, dict) and isinstance(report, dict) and report.get('engine') in ('0.36','0.37','0.38','0.39','0.40','0.41','0.42','0.43','0.44','0.45','0.46','0.47')
         and report.get('result') == digest(plan), '需要同一稿的 0.36 方案和报告，请核对方案摘要')
    need(isinstance(plan.get('segments'), list) and plan['segments'], '方案缺少分段')
    fields(manifest, 'size labels', '图注清单')
    size, rows = manifest['size'], manifest['labels']
    need(pair(size, 1) and isinstance(rows, list), '画幅应为 [宽,高]，图注应为数组')
    keys = {}
    for i, segment in enumerate(plan['segments']):
        need(isinstance(segment, dict) and isinstance(segment.get('labels'), list), f'第 {i} 段缺少 labels 数组')
        for j, label in enumerate(segment['labels']):
            need(isinstance(label, list) and len(label) == 5 and type(label[0]) is type(label[1]) is int
                 and 0 <= label[0] < label[1] and isinstance(label[4], str), '方案图注格式无效')
            keys[i, j] = digest([i, label])
    need(len(set(keys.values())) == len(keys), '同一段有完全相同的图注，无法区分')
    templates = {}
    for n, row in enumerate(rows):
        where = f'labels[{n}]'
        fields(row, 'segment label xy png', where)
        i, j = row['segment'], row['label']
        need(type(i) is type(j) is int and (i, j) in keys, f'{where} 索引越界或重复')
        need(pair(row['xy'], 0), f'{where} 左上角坐标应为非负整数')
        path = local_file(row['png'], base)
        need(path.suffix.lower() == '.png', f'{where} 请提供局部透明 PNG')
        rgba = read_image(path, layer=True)
        need(list(rgba.shape[1::-1]) != size, f'{where} 请裁出图注区域')
        template = content_watch.plate(rgba, row['xy'], size)
        # 用图层自身做可检测性检查，不把它当作成片检出证据。
        bgr = cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGR)
        need(content_watch.present(bgr, dict(template, rect=[0, 0, 1, 1])) is True,
             f'{where} 请保留足够明亮和暗色的实心区域')
        templates[keys.pop((i, j))] = template
    if keys:
        i, j = next(iter(keys))
        raise ValueError(f'缺少第 {i} 段第 {j} 条图注的模板，索引从 0 开始')
    return dict(record, report=dict(report, label_templates=templates))


def main(argv=None):
    parser = argparse.ArgumentParser(description='映序 0.36 · 本机视觉样本和图注模板', allow_abbrev=False)
    modes = parser.add_subparsers(dest='mode', required=True)
    bank = modes.add_parser('bank', help='给配置添加本机视觉样本', allow_abbrev=False)
    bank.add_argument('--schema', required=True, help='原始 0.36 至 0.47 配置')
    bank.add_argument('--verify-titles', action='store_true', help='在成片复核时强制检查图注模板是否齐全')
    labels = modes.add_parser('labels', help='给对应方案和报告绑定图注模板', allow_abbrev=False)
    labels.add_argument('--record', required=True, help='包含 plan 和 report 的 JSON 文件')
    for mode in (bank, labels):
        mode.add_argument('--manifest', required=True, help='本机 JSON 标注清单')
        mode.add_argument('--out', required=True, help='另存为新的 JSON 文件')
    args = parser.parse_args(argv)
    try:
        out = local_file(args.out, output=True)
        need(out.suffix.lower() == '.json', '请另存为 .json 文件')
        path = local_file(args.manifest)
        manifest = read_json(path)
        if args.mode == 'bank':
            result = make_bank(read_json(local_file(args.schema)), manifest, path.parent, args.verify_titles)
            count = len(result['content_bank']['rows'])
        else:
            result = bind_labels(read_json(local_file(args.record)), manifest, path.parent)
            count = len(result['report']['label_templates'])
        data = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False).encode('utf8')
        with out.open('xb') as stream:
            stream.write(data)
        print(json.dumps({'mode': args.mode, 'count': count}))
    except (ValueError, OSError, OverflowError, Image.DecompressionBombError, av.error.FFmpegError, cv2.error) as err:
        parser.error(str(err))
    except ImportError:
        parser.error('缺少本机视觉依赖，请检查视觉引擎安装')


if __name__ == '__main__':
    main()
