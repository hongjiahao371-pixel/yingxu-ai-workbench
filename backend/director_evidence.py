"""Local, bounded frame evidence. No project store, network or media cache."""
from __future__ import annotations

import base64
from dataclasses import dataclass
from io import BytesIO
import math
import os
from pathlib import Path
import queue
import re
import subprocess
import threading
import time

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps


_SIDE = 384
_MAX_SECONDS = 15
_MAX_SCENES = 12
_TIMEOUT = 25
_STAMP = re.compile(rb"showinfo[^\]]*\]\s*n:\s*(\d+)\s+pts:\s*(-?\d+)\b.*?\bs:(\d+)x(\d+)")
_PREVIEW = "原片预览，非导出成片。时间按主轨入点和速度换算，未合成字幕、叠画、转场、调色及画面变换。"


def _range(start, end):
    try:
        start, end = float(start), float(end)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("需要有效的起止秒数") from None
    if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end):
        raise ValueError("起点必须非负，终点必须晚于起点")
    if end - start > _MAX_SECONDS + 1e-7:
        raise ValueError("一次最多分析 15 秒，请缩短区间")
    return start, end


def _local(path):
    """Reject URLs and network shares before any file or decoder access."""
    raw = str(path).replace("\\", "/")
    if raw.startswith("//") or ":" in re.sub(r"^[A-Za-z]:/", "", raw):
        raise ValueError("只能查看本地媒体")
    path = Path(path).absolute()
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 5, 6):
            raise ValueError("只能查看本地媒体")
    path = path.resolve()
    if str(path).replace("\\", "/").startswith("//") or not path.is_file():
        raise ValueError("本地媒体不可用")
    return path


def _video(path, lo, hi, speed, deadline, hw_format=None):
    """Seek once and stream RGB proxies. Pair each with its original display PTS."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ValueError("本地解码超时，请缩短区间")
    # Never synthesize samples with an fps filter. Trim in the same time base
    # as showinfo so a seek between frames cannot silently relabel the first.
    download = f"hwdownload,format={hw_format}," if hw_format else ""
    vf = (f"settb=AVTB,trim=start_pts={round(lo*1e6)}:end_pts={round(hi*1e6)},"
          f"select=isnan(prev_selected_t)+gte(t-prev_selected_t\\,{.016*max(1,speed):.6f}),"
          f"{download}scale={_SIDE}:{_SIDE}:force_original_aspect_ratio=decrease:"
          "force_divisible_by=2:flags=fast_bilinear,format=rgb24,showinfo=checksum=0")
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-v", "info",
           "-threads", "4", "-filter_threads", "1", "-ss", f"{lo:.6f}",
           "-t", f"{hi-lo+.05:.6f}", "-copyts", "-start_at_zero",
           "-max_pixels", "36000000", "-protocol_whitelist", "file",
           "-format_whitelist", "mov,matroska,webm,avi,mpegts,mpeg,asf,flv,hevc,h264",
           "-i", str(path), "-map", "0:v:0", "-an", "-sn", "-vf", vf,
           "-threads", "1", "-frames:v", "960", "-fps_mode", "passthrough",
           "-f", "rawvideo", "-"]
    if hw_format:
        cmd[1:1] = ["-hwaccel", "d3d11va", "-hwaccel_output_format", "d3d11"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    stamps = queue.SimpleQueue()

    def read_stamps():
        try:
            for line in iter(lambda: proc.stderr.readline(8192), b""):
                match = _STAMP.search(line)
                if match:
                    stamps.put(tuple(map(int, match.groups())))
        finally:
            stamps.put(None)

    reader = threading.Thread(target=read_stamps, daemon=True)
    timer = threading.Timer(remaining, proc.kill)
    reader.start()
    timer.start()
    try:
        count = 0
        while (stamp := stamps.get()) is not None:
            index, pts, width, height = stamp
            if index != count or not (0 < width <= _SIDE and 0 < height <= _SIDE):
                raise ValueError("无法核对画面与显示时间")
            raw = proc.stdout.read(width * height * 3)
            if len(raw) != width * height * 3:
                raise ValueError("本地解码中断")
            count += 1
            yield pts / 1e6, np.frombuffer(raw, np.uint8).reshape(height, width, 3)
        if proc.wait() or not count:
            if time.monotonic() >= deadline:
                raise ValueError("本地解码超时，请缩短区间")
            raise ValueError("所选区间没有可核对时间的视频帧")
    finally:
        timer.cancel()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        reader.join()
        proc.stdout.close()
        proc.stderr.close()


@dataclass
class _Sample:
    at: float
    source: float | None
    rgb: np.ndarray
    scene: int


def _sheet(samples, preview):
    cols = 2 if len(samples) <= 4 else 3
    w = max(180, max(s.rgb.shape[1] for s in samples))
    rows = [samples[i:i+cols] for i in range(0, len(samples), cols)]
    heights = [max(s.rgb.shape[0] for s in row) for row in rows]
    sheet = Image.new("RGB", ((w+4)*cols, sum(heights)+30*len(rows)), "#10141b")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=17)
    try:
        secondary = ImageFont.truetype("msyh.ttc", 15)
        source, still = "原片", "静帧"
    except OSError:
        secondary = ImageFont.load_default(size=15)
        source, still = "SRC", "STILL"
    y = 0
    for row, h in zip(rows, heights):
        for i, sample in enumerate(row):
            x = i*(w+4)
            frame = Image.fromarray(sample.rgb)
            sheet.paste(frame, (x+2+(w-frame.width)//2, y+(h-frame.height)//2))
            mins, ms = divmod(round(sample.at*1000), 60000)
            draw.text((x+6, y+h+4), f"{mins:02d}:{ms/1000:06.3f}", font=font, fill="#f4f6fa")
            if preview:
                label = f"{source if sample.source is not None else still} {sample.scene}"
                if w >= 300 and sample.source is not None:
                    label += f"  {sample.source:.3f}s"
                draw.text((x+w-5, y+h+4), label, font=secondary, fill="#87e6cb", anchor="ra")
        y += h+30
    for quality in (89, 78, 63, 45):
        out = BytesIO()
        sheet.save(out, format="JPEG", quality=quality)
        if out.tell() <= 1_425_000:
            return base64.b64encode(out.getvalue()).decode("ascii")
    raise ValueError("联系表过大，请缩短区间")


class _Analysis:
    """Keep scalar measurements and a bounded reservoir of time and action samples."""
    def __init__(self, start, end, preview):
        self.start, self.end, self.preview = start, end, preview
        self.warnings = [_PREVIEW] if preview else []
        self.limit = min(15, max(6, 3*math.ceil((end-start)/1.5)))
        self.anchors, self.peaks, self.scenes = {}, {}, {}
        self.previous = self.gray = self.peak = None
        self.measurements, self.changes = [], []
        self.run = self.longest = 0.
        self.still_count = 0
        self.gaps = False

    def add(self, sample):
        t = sample.at
        if self.previous and t <= self.previous.at:
            raise ValueError("解码画面的显示时间未递增")
        self.scenes.setdefault(sample.scene, sample)
        # Dense uniform candidates ensure a quiet hold and the ends of an
        # action remain visible even when another part of the shot is busier.
        fraction = (t-self.start) / (self.end-self.start)
        self.anchors.setdefault(int(fraction*self.limit*2), sample)
        gray = cv2.cvtColor(sample.rgb, cv2.COLOR_RGB2GRAY)
        gray = cv2.resize(gray, (max(1, gray.shape[1]//2), max(1, gray.shape[0]//2)),
                          interpolation=cv2.INTER_AREA)
        self.measurements.append((gray.mean(), (gray < 32).mean(),
                                  cv2.Laplacian(gray, cv2.CV_32F).var()))
        if (self.previous and self.previous.scene == sample.scene and
                self.gray.shape == gray.shape and t-self.previous.at <= .25):
            delta = cv2.absdiff(gray, self.gray)
            change = float(delta.mean())
            local = float(cv2.resize(delta, (8, 6), interpolation=cv2.INTER_AREA).max())
            self.changes.append(change)
            if self.peak is None or change > self.peak[0]:
                self.peak = (change, sample)
            if change < 1.4 and local < 6:
                self.still_count += 1
                self.run += t-self.previous.at
                self.longest = max(self.longest, self.run)
            else:
                self.run = 0.
                bucket = int(fraction*(self.limit//3))
                strength = max(change, .35*local)
                if bucket not in self.peaks or strength > self.peaks[bucket][0]:
                    self.peaks[bucket] = (strength, sample, self.previous)
        else:
            if self.previous and self.previous.scene == sample.scene:
                self.gaps = True
            self.run = 0.
        self.previous, self.gray = sample, gray

    def finish(self):
        if not self.previous:
            reason = self.warnings[-1] if len(self.warnings) > int(self.preview) else "请检查区间和本地素材"
            raise ValueError("该区间没有可用画面。" + reason)
        chosen = {}
        self.limit = min(15, max(self.limit, len(self.scenes)+2))

        def keep(sample):
            if len(chosen) < self.limit:
                chosen[sample.at] = sample

        keep(next(iter(self.scenes.values())))
        keep(self.previous)
        if self.peak and self.peak[0] > 0:
            keep(self.peak[1])
        for sample in self.scenes.values():
            keep(sample)
        peaks = sorted(self.peaks.values(), key=lambda p: -p[0])
        for _, sample, _ in peaks:
            keep(sample)
        # Reserve most remaining cells for even coverage, and show the frame
        # immediately before the largest change when there is room.
        if peaks:
            keep(peaks[0][2])
        candidates = {s.at: s for s in self.anchors.values() if s.at not in chosen}
        while len(chosen) < self.limit and candidates:
            farthest = max(candidates, key=lambda t: min(abs(t-c) for c in chosen))
            keep(candidates.pop(farthest))
        samples = [chosen[t] for t in sorted(chosen)]
        brightness, dark, sharpness = np.mean(self.measurements, axis=0)
        pairs = len(self.changes)
        metrics = {
            "sampled_frames": len(self.measurements), "compared_pairs": pairs,
            "mean_change": round(sum(self.changes)/pairs, 3) if pairs else None,
            "peak_change": round(self.peak[0], 3) if pairs else None,
            "peak_at": self.peak[1].at if self.peak and self.peak[0] else None,
            "still_ratio": round(self.still_count/pairs, 4) if pairs else None,
            "longest_still_seconds": round(self.longest, 3) if pairs else None,
            "brightness": round(float(brightness), 2), "dark_ratio": round(float(dark), 4),
            "sharpness": round(float(sharpness), 2),
            "explanation": ("缩略帧按真实显示时间顺序采样，约每秒最多 60 帧，联系表选取首尾、分散时点与变化峰值，极短动作仍可能漏看。"
                            "亮度和相邻帧平均灰度差范围 0–255，暗部为灰度低于 32 的像素。"
                            "相邻差低于 1.4 且各分区差低于 6 记为近静止。清晰度为拉普拉斯方差，仅宜比较相似构图。"
                            "变化也可能源自转场、字幕或运镜。静止、低照度、低纹理及景深不能单独判定为卡帧、曝光或失焦问题。")
        }
        if self.preview:
            metrics["explanation"] += "原片预览不跨镜头比较，静态图每镜仅计一次。"
        if not pairs:
            self.warnings.append("没有可比较的连续视频帧，无法据此判断动作或停顿。")
        if self.gaps:
            self.warnings.append("部分画面间隔超过 0.25 秒或尺寸改变，已跳过这些区间的相邻帧比较。")
        return {"mode": "source_preview" if self.preview else "export",
                "sheet": _sheet(samples, self.preview), "times": [s.at for s in samples],
                "source_times": [s.source for s in samples], "metrics": metrics,
                "warnings": self.warnings}


def _segment(result, path, lo, hi, source_in, speed, scene, deadline, asset=None):
    source_end = source_in+(hi-lo)*speed
    hw_format = None
    if os.name == "nt" and asset and max(asset.get("width") or 0, asset.get("height") or 0) >= 3000:
        hw_format = {"yuv420p10le": "p010le", "yuv420p": "nv12"}.get(asset.get("pix_fmt"))

    def frames():
        if hw_format:
            # A failed device/filter negotiation must not discard a usable
            # source. Restart in software only before consuming any sample.
            emitted = False
            try:
                for item in _video(path, source_in, source_end, speed, deadline, hw_format):
                    emitted = True
                    yield item
                return
            except ValueError:
                if emitted:
                    raise
        yield from _video(path, source_in, source_end, speed, deadline)

    for pts, rgb in frames():
        # Source PTS are quantized to microseconds. Keep the true timeline
        # start even if converting a fractional frame boundary rounds down.
        t = max(lo, round(lo+(pts-source_in)/speed, 6))
        if t < hi:
            result.add(_Sample(t, pts, rgb, scene))
    if (not result.previous or result.previous.scene != scene or
            hi-result.previous.at > .25):
        result.warnings.append(f"{lo:.3f}–{hi:.3f} 秒的末段缺少可核对的画面。")


def inspect(path, start, end, *, offset=0):
    """Inspect file-relative seconds. Offset labels and metrics for local exports."""
    start, end = _range(start, end)
    if type(offset) not in (int, float) or not math.isfinite(offset) or offset < 0:
        raise ValueError("导出起始时间无效")
    result = _Analysis(start+offset, end+offset, False)
    try:
        _segment(result, _local(path), result.start, result.end, start, 1., 1, time.monotonic()+_TIMEOUT)
    except (OSError, TypeError):
        raise ValueError("请检查本地视频文件和 FFmpeg") from None
    return result.finish()


def inspect_timeline(project, start, end):
    """Preview only the underlying primary-track sources, without rendering."""
    start, end = _range(start, end)
    result = _Analysis(start, end, True)
    fps = float(project["fps"])
    if not 0 < fps <= 1000:
        raise ValueError("工程帧率无效")
    assets = {a["id"]: a for a in project["assets"]}
    deadline = time.monotonic()+_TIMEOUT
    position = count = 0
    for index, scene in enumerate(project["scenes"], 1):
        begin = position/fps
        if begin >= end:
            break
        position += int(scene["frames"])
        lo, hi = max(begin, start), min(position/fps, end)
        if hi <= lo:
            continue
        count += 1
        if count > _MAX_SCENES or time.monotonic() >= deadline:
            result.warnings.append(f"已达到本地取样上限，{lo:.3f} 秒之后未检查，请缩短区间。")
            break
        try:
            if (scene.get("mosaic") or scene.get("redactions") or
                    scene.get("id") in (project.get("visual_protection") or {})):
                raise ValueError("镜头含遮挡处理，跳过原片以保护隐私")
            asset = assets[scene["asset_id"]]
            path = _local(asset["path"])
            if asset.get("kind") == "image":
                with Image.open(path, formats=("JPEG", "PNG", "WEBP", "BMP")) as image:
                    if image.width*image.height > 36_000_000:
                        raise ValueError("静态图超出取样尺寸上限")
                    image.thumbnail((_SIDE, _SIDE))
                    rgb = np.asarray(ImageOps.exif_transpose(image).convert("RGB"))
                    result.add(_Sample(lo, None, rgb, index))
                continue
            speed = float(scene.get("speed", 1))
            source = float(scene.get("source_in", 0))+(lo-begin)*speed
            if not (.25 <= speed <= 4 and math.isfinite(source) and source >= 0):
                raise ValueError("原片入点或速度无效")
            _segment(result, path, lo, hi, source, speed, index, deadline, asset)
        except (KeyError, TypeError, OSError, ValueError, Image.DecompressionBombError) as exc:
            reason = str(exc) if isinstance(exc, ValueError) else "原片不可用"
            result.warnings.append(f"镜头 {index}（{lo:.3f}–{hi:.3f} 秒）取样不完整。{reason}")
    if position/fps < end-1e-6 and count <= _MAX_SCENES:
        result.warnings.append("选择范围超出工程时间线，仅检查可用片段。")
    return result.finish()
