"""Versioned, full-resolution short-GOP browser media; never an export proxy."""
from pathlib import Path
import av
import os
import subprocess
import tempfile
from .layer_origin import _check


def build(source, destination, fps, expected, width=3840, height=2160):
    dst=Path(destination)
    dst.parent.mkdir(parents=True,exist_ok=True)
    _check(not dst.exists() and not dst.is_symlink(),'请使用新的定位缓存')
    with tempfile.TemporaryDirectory(dir=dst.parent,prefix='seek-') as td:
        tmp=Path(td)/'short.mp4'
        def write(codec):
            cfg=(['-preset','p3','-cq','14','-b:v','0','-rc','vbr'] if codec=='h264_nvenc'
                 else ['-preset','veryfast','-crf','14','-threads','4'])
            args=['ffmpeg','-nostdin','-v','error','-xerror','-y','-threads','3','-i',str(source),
                '-filter_threads','2','-map','0:v:0','-an','-vf',f'fps={fps:.12f}:round=up,setsar=1',
                '-c:v',codec,*cfg,'-pix_fmt','yuv420p','-g','6','-bf','0','-colorspace','bt709',
                '-color_range','tv','-color_primaries','bt709','-color_trc','bt709','-movflags','faststart',str(tmp)]
            subprocess.run(args,check=True,capture_output=True,timeout=7200)
        try:write('h264_nvenc')
        except subprocess.CalledProcessError:write('libx264')
        with av.open(str(tmp)) as f:
            v=f.streams.video[0]
            _check((v.width,v.height)==(width,height) and abs(float(v.average_rate)-fps)<.002
                   and v.frames==expected and not v.has_b_frames,'定位缓存尺寸、帧数或帧率不匹配')
        os.rename(tmp,dst)
    return dst
