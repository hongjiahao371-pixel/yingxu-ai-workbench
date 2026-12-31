"""Generate a private object_bank from annotated local source frames."""
import argparse
import base64
import json
import math
from pathlib import Path

import cv2
from backend.object_sight import _prepare


def rect(points):
    if (not isinstance(points, list) or len(points) != 4
            or any(type(a) is not int for a in points)):
        raise ValueError('位置须为四个整数 [左,上,右,下]')
    x, y, r, b = points
    if not (0 <= x < r <= 640 and 0 <= y < b <= 360):
        raise ValueError('标注超出 640 × 360 参考画面')
    return points


def build(items, folder):
    if not isinstance(items, list) or not 1 <= len(items) <= 96:
        raise ValueError('一次提供 1 到 96 个参考框')
    result = []
    last = None
    for row in items:
        key, kind = row['source'], row['kind']
        if not all(isinstance(i, str) and i.strip() and len(i) < 64 and not set('/\\:').intersection(i)
                   for i in (kind, key)):
            raise ValueError('请使用简短的类别与素材代号')
        src = (folder / row['file']).resolve(strict=True)
        if not src.is_file():
            raise ValueError('素材需为本机文件')
        sec = float(row.get('seconds', 0))
        if not math.isfinite(sec) or sec < 0:
            raise ValueError('取样时刻必须是非负秒数')
        box = rect(row['box'])
        region = rect(row.get('region', box))
        x, y, r, b = region
        if not (box[0] <= x and box[1] <= y and box[2] >= r and box[3] >= b):
            raise ValueError('参考纹理必须位于定位框内')
        if last != (src, sec):
            cap = cv2.VideoCapture(str(src), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 2])
            try:
                if sec:
                    cap.set(cv2.CAP_PROP_POS_MSEC, sec * 1000)
                ok, img = cap.read()
            finally:
                cap.release()
            if not ok:
                raise ValueError(f'{key} 无法解码第 {sec} 秒')
            frame = cv2.cvtColor(cv2.resize(img, (640, 360), interpolation=cv2.INTER_AREA),
                                 cv2.COLOR_BGR2GRAY)
            last = (src, sec)
        patch = frame[y:b, x:r]
        scale = min(1, 112 / max(patch.shape))
        if min(patch.shape) * scale < 12:
            raise ValueError('参考纹理过窄')
        patch = cv2.resize(patch, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        ok, data = cv2.imencode('.jpg', patch, [cv2.IMWRITE_JPEG_QUALITY, 87])
        if not ok:
            raise ValueError('参考纹理编码失败')
        gray = base64.b64encode(data).decode('ascii')
        if not _prepare(gray, r-x, b-y):
            raise ValueError(f'{key} 纹理不足，请选择带有外缘和细节的区域')
        result.append(dict(kind=kind, source=key, seconds=sec, box=box, region=region, gray=gray))
    return dict(version=1, size=[640, 360], references=result)


def main():
    parser = argparse.ArgumentParser(description='根据本地原片标注生成私有物体样本库')
    parser.add_argument('marks', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    opt = parser.parse_args()
    try:
        bank = build(json.loads(opt.marks.read_text('utf-8-sig')), opt.marks.resolve().parent)
        with opt.out.open('x', encoding='utf8') as f:
            json.dump(bank, f, ensure_ascii=False, separators=(',', ':'))
        print('已写入', len(bank['references']), '个本地参考框')
    except (KeyError, ValueError, TypeError, OSError, cv2.error) as e:
        parser.error(str(e))


if __name__ == '__main__':
    main()
