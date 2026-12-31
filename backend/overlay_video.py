"""Timestamp-based, alpha-preserving video input for a single overlay."""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image


class OverlayVideo:
    """Keep only the displayed frame and one lookahead frame, even for VFR."""

    def __init__(self, asset):
        self.path = Path(asset['path'])
        self.pixel_format = asset.get('pix_fmt')
        self.container = None
        self.frames = self.current = self.next_frame = None

    def _open(self):
        try:
            import av
        except ImportError as exc:
            raise ValueError('视频叠层需要 PyAV，请安装工作台 requirements.txt 中的 av 依赖') from exc

        self.container = av.open(str(self.path), mode='r')
        if not self.container.streams.video:
            raise ValueError('没有可解码的视频轨道')
        self.stream = stream = self.container.streams.video[0]
        self.origin = stream.start_time or 0
        self.tick = float(stream.time_base)
        self.has_alpha = any(k.lower() == 'alpha_mode' and v == '1'
                             for k, v in stream.metadata.items())
        formats = [stream.codec_context.format]
        if self.pixel_format and self.pixel_format != 'unknown':
            try:
                formats.append(av.VideoFormat(self.pixel_format))
            except ValueError:
                pass  # FFprobe may know newer pixel formats than PyAV.
        self.has_alpha |= any(c.is_alpha for fmt in formats if fmt for c in fmt.components)

    def _read_at(self, seconds):
        if self.container is None:
            self._open()
        # The last PTS at or before the target is the frame on screen.
        # The tiny tolerance compensates for roundoff at exact frame cuts.
        target = self.origin + math.floor(seconds / self.tick + 1e-6)
        if self.stream.duration is not None and target >= self.origin + self.stream.duration:
            raise ValueError('已超出视频轨道时长')
        if (self.frames is None or target < self.current.pts or
                (target - self.current.pts) * self.tick > 1.0):
            if self.frames is not None or target > self.origin:
                self.container.seek(target, stream=self.stream, backward=True, any_frame=False)
            self.frames = self.container.decode(self.stream)
            self.current = None
            self.next_frame = next(self.frames, None)

        while self.next_frame is not None:
            if self.next_frame.pts is None:
                raise ValueError('缺少视频帧时间戳')
            if self.next_frame.pts > target:
                break
            self.current = self.next_frame
            self.next_frame = next(self.frames, None)

        frame = self.current
        if frame is None or frame.is_corrupt:
            raise ValueError('没有有效的视频帧')
        if self.next_frame is None and frame.duration and target >= frame.pts + frame.duration:
            raise ValueError('视频提前结束')
        if self.has_alpha and not any(c.is_alpha for c in frame.format.components):
            raise ValueError('解码器未保留透明通道，请转为带透明通道的 QuickTime Animation MOV')
        image = Image.fromarray(frame.to_ndarray(format='rgba'))
        if frame.rotation:
            image = image.rotate(frame.rotation, expand=True)
        return image

    def read_at(self, seconds):
        try:
            return self._read_at(seconds)
        except (OSError, ValueError, RuntimeError) as exc:
            self.close()
            raise ValueError(f'视频叠层 {self.path.name} 在 {seconds:.6f} 秒解码失败，{exc}') from exc

    def close(self):
        self.frames = self.current = self.next_frame = None
        if self.container is not None:
            self.container.close()
            self.container = None
