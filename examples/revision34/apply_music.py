"""Apply the selected plan's envelope to a pre-aligned local music stem."""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend import emotion_curve, revision_review


def read(path):
    return json.loads(path.read_text('utf-8-sig'))


def main():
    p=argparse.ArgumentParser(description='对单段已对齐的纯配乐分轨应用 0.33 音量曲线。')
    for key in ['schema','decision','music','out']:
        p.add_argument('--'+key,type=Path,required=True)
    p.add_argument('--unit',type=int,required=True,help='按顺序从 1 开始计数')
    a=p.parse_args()
    cfg=read(a.schema);record=read(a.decision)
    plan=record['plan'];r=record['report']
    if cfg.get('edition')!=33 or r['schema']!=revision_review.digest(cfg) or r['result']!=revision_review.digest(plan):
        p.error('所选方案与 0.33 配置或报告记录不一致')
    if not 1<=a.unit<=len(cfg['units']):p.error('段序号越界')
    unit=cfg['units'][a.unit-1];seg=plan['segments'][a.unit-1]
    if unit['id']!=seg['id'] or not (seg.get('music') or [0])[0]:p.error('此段没有可处理的配乐')
    if a.out.exists() or a.out.suffix.lower()!='.wav':p.error('请提供一个尚不存在的 WAV 输出路径')
    info=sf.info(a.music)
    if abs(info.frames-round(unit['frames']*info.samplerate/cfg['fps']))>1:
        p.error('配乐段长与目标段不一致，请先裁成相同长度')
    music,rate=sf.read(a.music,always_2d=True)
    if not np.isfinite(music).all():p.error('音频样本包含无效数值')
    g=emotion_curve.bed_envelope(len(music),rate,cfg['fps'],seg,bed=music,unit=unit)
    with a.out.open('xb') as stream:
        sf.write(stream,music*g[:,None],rate,format='WAV',subtype='FLOAT')
    print(emotion_curve.measure(cfg,unit,seg,a.out)['summary'])


if __name__=='__main__':main()
