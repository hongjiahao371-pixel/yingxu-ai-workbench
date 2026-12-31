"""Generate an optional transparent guide track from a reviewed, centre-cropped 16:9 plan."""
import argparse
from fractions import Fraction
from io import BytesIO
import json
from pathlib import Path
import subprocess
import tempfile
from PIL import Image, ImageDraw
from backend.tutorial_region import cue


def png(points):
    frame=Image.new('RGBA',(1920,1080))
    if points:
        d=ImageDraw.Draw(frame)
        d.line(points,fill=(8,24,24,208),width=10,joint='curve')
        d.line(points,fill=(93,247,220,248),width=6,joint='curve')
    with BytesIO() as stream:
        frame.save(stream,format='PNG',compress_level=1)
        return stream.getvalue()


def frames(cfg, plan):
    if not 1<=cfg['fps']<=120:
        raise ValueError('请检查帧率')
    for u,seg in zip(cfg['units'],plan['segments'],strict=True):
        if u['id']!=seg['id'] or sum(x[2] for x in seg['shots'])!=u['frames']:
            raise ValueError('段落与方案的编号或帧数不一致')
        for i in range(u['frames']):
            yield cue(cfg,u,seg,i)


def export(cfg,plan,path):
    if path.suffix.lower()!='.mov' or path.exists():
        raise ValueError('请指定新的 .mov 文件路径')
    rings=list(frames(cfg,plan))
    marked=sum(map(bool,rings))
    if not marked:
        raise ValueError('没有可用的标记，请核对轨迹、教程提示、锁定状态和素材范围')
    fps=Fraction(cfg['fps']).limit_denominator(100000)
    blank=png([])
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        out=Path(tmp)/'guide.mov'
        args=['ffmpeg','-loglevel','error','-nostdin','-f','image2pipe','-framerate',str(fps),
              '-vcodec','png','-i','pipe:0','-an','-c:v','qtrle','-pix_fmt','argb','-threads','3',str(out)]
        with subprocess.Popen(args,stdin=subprocess.PIPE) as proc:
            for points in rings:
                proc.stdin.write(png(points) if points else blank)
            proc.stdin.close()
            if proc.wait():
                raise RuntimeError('透明轨编码失败')
        raw=subprocess.check_output(['ffprobe','-v','error','-of','json','-show_streams',str(out)])
        video,=json.loads(raw)['streams']
        if video['pix_fmt']!='argb' or int(video['nb_frames'])!=len(rings) or Fraction(video['avg_frame_rate'])!=fps:
            raise ValueError('轨道长度、帧率或透明通道核验失败')
        if path.exists():
            raise FileExistsError(path)
        out.rename(path)
    print(f'透明轨已导出，共 {len(rings)} 帧，其中 {marked} 帧带有标记')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='根据教程提示和已标注椭圆导出 1080p 透明轨')
    for name in ['schema','plan','out']:
        parser.add_argument('--'+name,required=True,type=Path)
    a=parser.parse_args()
    export(json.loads(a.schema.read_text('utf-8-sig')),json.loads(a.plan.read_text('utf-8-sig')),a.out)
