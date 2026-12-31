"""Offline, measured three-stem music-balance exercise. No network, no model.

Only task.json is an input for the remote model. All audio stays local.
prepare() makes a controlled imbalance on a copy; apply() validates five
relative gains + one pause parameter. No FFmpeg expression comes from a model.
"""
from __future__ import annotations
import argparse
import json
import math
from pathlib import Path
import re
import subprocess

import numpy as np
import soundfile as sf


SR = 48000
HOP = 1920  # 40 ms
MIN_GAP = 6  # 240 ms
DEFAULT_CUTS = (0, 2.4, 6.16, 8.08, 12.16)
DEFAULT_BOOSTS = (0, 11, 9, 0, 11)


def _save(p, data):
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def _read(path, start=0, frames=-1):
    x, sr = sf.read(path, start=start, frames=frames, always_2d=True, dtype='float64')
    if sr != SR or x.shape[1] != 2 or not np.isfinite(x).all() or (frames > 0 and len(x) != frames):
        raise ValueError('需要等长、有限值的 48 kHz 立体声分轨。')
    return x


def _db(x):
    return round(10*math.log10(max(float(np.mean(x*x)), 1e-12)), 2)


def _power(db):
    return np.power(10., np.asarray(db)/20.)


def _windows(v):
    mask = np.array([_db(v[k:k+HOP]) > -36 for k in range(0,len(v),HOP)])
    changes = np.flatnonzero(np.diff(np.r_[True,mask,True])).reshape(-1,2)
    gaps = [(int(i*HOP), min(int(j*HOP),len(v))) for i,j in changes if j-i >= MIN_GAP]
    return np.repeat(mask,HOP)[:len(v)],gaps


def _envelope(n, starts, values, gaps=(), restore=0):
    """Symmetric raised-cosine segment transitions. No instantaneous jumps."""
    shape = np.empty(n)
    for a,b,g in zip(starts,starts[1:]+[n],values):
        shape[a:b] = g
    for i,cut in enumerate(starts[1:]):
        w = round(SR*.060)
        u = .5-.5*np.cos(np.linspace(0,np.pi,2*w))
        shape[cut-w:cut+w] = values[i]*(1-u)+values[i+1]*u
    if restore:
        for a,b in gaps:
            w = min(round(SR*.100),(b-a)//2)
            ramp = .5-.5*np.cos(np.linspace(0,np.pi,w))
            shape[a:a+w] += restore*ramp
            shape[a+w:b-w] += restore
            shape[b-w:b] += restore*ramp[::-1]
    return _power(shape)[:,None]


def _measure(path, ffmpeg):
    """Read back the PCM file, then run the BS.1770 meter on that file."""
    audio = _read(path)
    cmd = [str(ffmpeg),'-nostdin','-hide_banner','-nostats','-v','info','-i',str(path),
           '-af','ebur128=peak=true:framelog=verbose','-f','null','-']
    p = subprocess.run(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                       stderr=subprocess.PIPE,timeout=30,check=True)
    msg = p.stderr.decode('utf-8','replace')
    def find(key):
        values = re.findall(key + r':\s+(-?\d+(?:\.\d+)?)\s+d?B?(?:FS|TP|LUFS)',msg)
        if not values:
            raise ValueError('FFmpeg 未返回可用的响度与真峰值。')
        return float(values[-1])
    return dict(sample_rate=SR,channels=2,samples=len(audio),duration_s=len(audio)/SR,
                integrated_lufs=find('I'),true_peak_dbtp=find('Peak'),
                sample_peak_dbfs=round(20*math.log10(float(np.max(abs(audio)))),2))


def _render(path, v, m, fx, starts, ffmpeg):
    active,gaps = _windows(v)
    total = v + m + fx
    if np.max(np.abs(total)) >= 1:
        raise ValueError('该混音会发生 PCM 削波，未写入。请降低测试增益。')
    sf.write(path,total,SR,subtype='PCM_24')
    audio = _read(path)
    if len(audio) != len(v) or np.max(abs(audio-total)) > 1.3e-7:
        raise ValueError('PCM 回读与混音不一致。')
    result = _measure(path,ffmpeg)
    segments = []
    for a,b in zip(starts,starts[1:]+[len(v)]):
        mask = active[a:b]
        if not mask.any():
            raise ValueError('选用的分段里缺少有效口播。')
        # Measure rendered music by nulling the unchanged dialogue and SFX.
        vd = _db(v[a:b][mask])
        md = _db((audio[a:b]-v[a:b]-fx[a:b])[mask])
        segments.append(dict(start_s=a/SR,end_s=b/SR,active_s=round(float(mask.sum()/SR),3),
                             voice_dbfs=vd,music_dbfs=md,fx_dbfs=_db(fx[a:b][mask]),
                             voice_over_music_db=round(vd-md,2)))
    result['segments'] = segments
    result['pauses'] = [dict(start_s=a/SR,end_s=b/SR,music_dbfs=_db(audio[a:b]-v[a:b]-fx[a:b]))
                        for a,b in gaps]
    return result


def _inspect(x):
    margins = [s['voice_over_music_db'] for s in x['segments']]
    return dict(margins_in_band=sum(12 <= g <= 20 for g in margins),
                margin_min_db=min(margins),margin_max_db=max(margins),
                peak_ok=x['true_peak_dbtp']<=-1,
                loudness_ok=-17<=x['integrated_lufs']<=-13)


def _validate(payload, count):
    if type(payload) is not dict or set(payload) != {'music_db','pause_restore_db'}:
        raise ValueError('只能提供 music_db 与 pause_restore_db。')
    gains,restore = payload['music_db'],payload['pause_restore_db']
    def valid(x,lo,hi):
        return type(x) in (int,float) and lo<=x<=hi and math.isfinite(x)
    if type(gains) is not list or len(gains)!=count or not all(valid(x,-18,0) for x in gains):
        raise ValueError('music_db 须为与分段数量一致的 −18 到 0 dB 有限数字数组。')
    if not valid(restore,0,4):
        raise ValueError('pause_restore_db 须为 0 到 4 dB 的有限数字。')
    return gains,restore


def _apply(folder, payload, ffmpeg, filename):
    folder = Path(folder)
    task = json.loads((folder/'task.json').read_text('utf-8'))
    source = task['measurements']
    starts = [round(s['start_s']*SR) for s in source['segments']]
    values,restore = _validate(payload,len(starts))
    n = source['samples']
    if type(n) is not int or not starts or starts[0] != 0 or min(np.diff(starts+[n])) < SR*.2:
        raise ValueError('本地量测时轴已改变，请重新准备样本。')
    v,m,fx = (_read(folder/(stem+'.wav'),frames=n) for stem in ['voice','music','fx'])
    original = _read(folder/'before.wav')
    if len(original) != n or np.max(abs(original-v-m-fx)) > 1.3e-7:
        raise ValueError('与原测量不一致的本地分轨，请重新准备样本。')
    _,gaps = _windows(v)
    cfg = _envelope(n,starts,values,gaps,restore)
    measurement = _render(folder/filename,v,m*cfg,fx,starts,ffmpeg)
    checks = _inspect(measurement)
    # Subtract the music delta from the rendered difference. Only PCM24
    # quantisation error is allowed in the protected voice + effect bus.
    residual = float(np.max(abs((_read(folder/filename)-original) - (m*cfg-m))))
    checks.update(samples_preserved=measurement['samples']==n,voice_fx_unchanged=residual<=2.5e-7,
                  voice_fx_peak_error=residual)
    # Pauses measured relative to the same settings without the requested lift.
    plain = m*_envelope(n,starts,values)
    changes = [round(_db(m[a:b]*cfg[a:b])-_db(plain[a:b]),2) for a,b in gaps]
    checks['pause_lifts_db'] = changes
    checks['pause_change_ok'] = bool(changes and all(0 <= g <= 4.01 for g in changes)
                                     and np.median(changes)>=.4)
    return dict(settings=payload,measurements=measurement,checks=checks)


def apply(folder, payload, ffmpeg='ffmpeg'):
    """The caller supplies parsed JSON from a model. No network is used."""
    result = _apply(folder,payload,ffmpeg,'model.wav')
    _save(Path(folder)/'model_metrics.json',result)
    return result


def prepare(folder, voice, music, fx, *, start_frame=1117,end_frame=1589,
            fps_num=30000,fps_den=1001,master_db=-1.30,reference_mix=None,
            cuts=DEFAULT_CUTS,boosts=DEFAULT_BOOSTS,ffmpeg='ffmpeg'):
    """Use synchronized 48 kHz stereo sources; the frame out point is exclusive."""
    folder = Path(folder)
    folder.mkdir(parents=True,exist_ok=True)
    if min(fps_num,fps_den)<=0 or not 0<=start_frame<end_frame:
        raise ValueError('帧率或区间无效。')
    a,b = [round(i*SR*fps_den/fps_num) for i in (start_frame,end_frame)]
    n = b-a
    starts = [round(t*SR) for t in cuts]
    if not starts or starts[0]!=0 or len(starts)!=len(boosts) or min(np.diff(starts+[n]))<SR*.2:
        raise ValueError('分段与配乐增益数量必须一致，分段从 0 开始且不少于 0.2 秒。')
    v,m,f = [_read(p,a,n)*_power(master_db) for p in (voice,music,fx)]
    delta = None
    if reference_mix is not None:
        delta = float(np.max(abs(_read(reference_mix,a,n)-(v+m+f))))
        if delta>2e-6:
            raise ValueError('所选时间窗的分轨与目标成片母带不符。')
    ref = _render(folder/'reference.wav',v,m,f,starts,ffmpeg)
    # Synthetic fault only affects the copied music stem, never the source files.
    m = m*_envelope(n,starts,list(boosts))
    for key,track in [('voice',v),('music',m),('fx',f)]:
        sf.write(folder/(key+'.wav'),track,SR,subtype='DOUBLE')
    before = _render(folder/'before.wav',v,m,f,starts,ffmpeg)
    task = dict(
        instruction='这是中文口播混音的匿名分轨量测。保持口播和动作声不变。口播活跃段内按时段评估音乐相对电平，平衡清晰度与原有节奏，避免一刀切。让 240 ms 以上停顿里的音乐轻微回升。'
                    '数值为按 40 ms 切块、口播 RMS 高于 −36 dBFS 的块内合并 RMS。停顿为低于阈值的连续块，不能据此声称听过声音。'
                    '任务目标为分段口播高于配乐约 12 至 20 dB，整段 −17 至 −13 LUFS、真峰值不超过 −1 dBTP。'
                    '只返回 JSON 对象。music_db 为依时间顺序对各段当前配乐施加的相对增益数组，每段一个 −18 到 0 的数字。'
                    'pause_restore_db 为 0 到 4 的单个数字，表示停顿内配乐相对于调整后增益回升的 dB。相邻段自动平滑。',
        measurements=before)
    _save(folder/'task.json',task)
    # A local, measurement-only baseline, not an API answer or hand-picked oracle.
    settings = dict(music_db=[round(max(-18,min(0,s['voice_over_music_db']-16)),1)
                              for s in before['segments']],pause_restore_db=2)
    local = _apply(folder,settings,ffmpeg,'after.wav')
    report = dict(provenance='本地测量基准，非模型结果。before 为刻意修改的副本，reference 为原三轨求和。'
                  '仅验证电平和时长，不代表可懂度或听感已验收。',source_frame_interval=[start_frame,end_frame],
                  fps=[fps_num,fps_den],source_sample_interval=[a,b],source_master_gain_db=master_db,
                  max_source_error=delta,music_fault_db=list(boosts),reference=ref,
                  before=before,before_checks=_inspect(before),after=local)
    _save(folder/'metrics.json',report)
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('folder',type=Path)
    ap.add_argument('--source',nargs=3,metavar=('VOICE','MUSIC','FX'),type=Path)
    ap.add_argument('--reference-mix',type=Path)
    ap.add_argument('--apply',type=Path,metavar='JSON')
    ap.add_argument('--ffmpeg',default='ffmpeg')
    args = ap.parse_args()
    if bool(args.source)==bool(args.apply):
        ap.error('请选择 --source 或 --apply 其一。')
    if args.source:
        result = prepare(args.folder,*args.source,reference_mix=args.reference_mix,ffmpeg=args.ffmpeg)['after']
    else:
        result = apply(args.folder,json.loads(args.apply.read_text('utf-8-sig')),ffmpeg=args.ffmpeg)
    print(json.dumps(result['checks'],ensure_ascii=False))


if __name__ == '__main__':
    main()
