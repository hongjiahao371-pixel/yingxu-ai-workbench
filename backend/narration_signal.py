"""Bounded measurements of the actual compiled waveform, not ASR confidence.

No recognition, model calls, new files, editing or acceptance decisions.
"""
import hashlib,math
import numpy as np
import soundfile as sf
from . import core,narration,narration_verification as verify

VERSION='compiled-signal-v1'
THRESHOLD_DB=-50
MIN_QUIET=.04
SCOPE='直接测量当前精剪口播的实际采样。低于阈值不等于无语音，高于阈值也可能只是噪声；转写空档不等于停顿、漏字或字尾被剪掉。不能据此自动移动剪点或通过听审。'


def level(value):return round(20*math.log10(max(float(value),1e-9)),2)


def measure(pcm,sr,start):
    """10 ms all-channel energy, including a final partial block.

    Never downmix: opposite-phase stereo must not cancel into fake silence.
    """
    if not len(pcm) or not np.isfinite(pcm).all():raise ValueError('实际音频采样为空或包含无效值')
    step=max(1,round(sr*.01));power=np.mean(pcm.astype(np.float64)**2,axis=1)
    offsets=np.arange(0,len(pcm),step);ends=np.minimum(offsets+step,len(pcm))
    rms=np.sqrt(np.add.reduceat(power,offsets)/(ends-offsets))
    quiet=rms<10**(THRESHOLD_DB/20);spans=[];lo=None
    for i,flag in enumerate([*quiet,False]):
        if flag and lo is None:lo=i
        if not flag and lo is not None:
            a=int(offsets[lo]);b=int(ends[i-1])
            if b-a>=math.ceil(sr*MIN_QUIET-1e-9):
                spans.append({'start':round(start+a/sr,6),'end':round(start+b/sr,6),
                              'seconds':round((b-a)/sr,6),'rms_dbfs':level(np.sqrt(np.mean(power[a:b])))})
            lo=None
    return {'rms_dbfs':level(np.sqrt(np.mean(power))),'peak_dbfs':level(np.max(np.abs(pcm))),
            'all_rms_blocks_below_threshold':bool(quiet.all()),
            'rms_below_threshold_seconds':round(float(np.sum((ends-offsets)[quiet]))/sr,6),
            'rms_above_threshold_seconds':round(float(np.sum((ends-offsets)[~quiet]))/sr,6),
            'quiet_seconds':round(sum(x['seconds'] for x in spans),6),
            'longest_quiet_seconds':max((x['seconds'] for x in spans),default=0),
            'quiet_spans':spans}


def gaps(transcript,start,end):
    """Complement of timed ASR tokens, not of actual speech."""
    intervals=[];cue_only=False
    for c in transcript:
        if c['end']<=start or c['start']>=end:continue
        if not c.get('words'):cue_only=True
        for w in c.get('words') or [c]:
            a,b=w['start'],w['end']
            if any(type(x) not in (int,float) or not math.isfinite(x) for x in (a,b)) or b<a:
                raise ValueError('识别字音时间无效，请重新复核')
            if b>start and a<end and b>a:intervals.append((max(start,a),min(end,b)))
    result=[];cursor=start
    for a,b in sorted(intervals):
        if a-cursor>=MIN_QUIET-1e-9:result.append((cursor,a))
        cursor=max(cursor,b)
    if end-cursor>=MIN_QUIET-1e-9:result.append((cursor,end))
    return result,('cue' if cue_only else 'word') if intervals else 'none'


def read(p,r,args):
    from .narration_repair import take
    t=take(p,args.get('take_id'))
    start=narration.number(args.get('start',t['start']),0,t['end'],'测量起点（精剪时间线）')
    seconds=narration.number(args.get('seconds',min(30,t['end']-start)),.2 if 'seconds' in args else .000001,30,'测量时长')
    end=start+seconds
    if start<t['start']-1e-7 or end>t['end']+1e-7:raise ValueError('测量范围必须完整位于指定选段内；start 使用精剪时间线秒数')
    before=verify.binding(p)
    if r.get('binding')!=before:raise ValueError('实际口播复核已过期，请重新核对')
    path=narration.audio_path(p)
    with sf.SoundFile(path) as stream:
        sr=stream.samplerate;channels=stream.channels
        if not 8000<=sr<=192000 or not 1<=channels<=8:raise ValueError('实际口播采样规格超出测量范围')
        a=round(start*sr);b=round(end*sr)
        if b<=a or b>len(stream):raise ValueError('实际精剪录音不足测量范围')
        stream.seek(a);pcm=stream.read(b-a,dtype='float32',always_2d=True)
        if len(pcm)!=b-a:raise ValueError('实际音频读取不完整')
    start=a/sr;end=b/sr
    source_base=round(t['source_start']*sr)/sr;target_base=round(t['start']*sr)/sr
    def located(row):
        return {**row,'source_start':round(source_base+row['start']-target_base,6),
                      'source_end':round(source_base+row['end']-target_base,6)}
    total=measure(pcm,sr,start);quiet=total.pop('quiet_spans')
    empty,precision=gaps(r['transcript'],start,end);rows=[]
    for lo,hi in empty:
        x=max(0,round(lo*sr)-a);y=min(len(pcm),round(hi*sr)-a)
        if y<=x:continue
        stats=measure(pcm[x:y],sr,(a+x)/sr);stats.pop('quiet_spans')
        rows.append(located({'start':round((a+x)/sr,6),'end':round((a+y)/sr,6),
                            'seconds':round((y-x)/sr,6),**stats,
                            'assessment':{'level_result':'all_rms_blocks_below_threshold' if stats['all_rms_blocks_below_threshold'] else 'contains_rms_blocks_at_or_above_threshold',
                                          'speech_presence':'not_determined','word_identity':'not_determined',
                                          'cut_integrity':'not_determined','safe_to_delete':'not_determined'}}))
    # Catch replacement or edits made during the read. Never publish stale facts.
    if verify.binding(core.get_project(p['id']))!=before:raise ValueError('测量期间音轨或核对依据变化，结果未返回')
    offset=args.get('offset',0);limit=args.get('limit',30)
    if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=100:raise ValueError('测量分页范围无效')
    binding={'version':VERSION,'verification':before,'take':t,'first_sample':a,'last_sample':b,
             'sample_rate':sr,'channels':channels,'pcm_sha256':hashlib.sha256(pcm.tobytes()).hexdigest()}
    remaining=t['end']-end
    next_window=({'section':'verification_signal','take_id':t['take_id'],'start':end}
                 |({'seconds':min(30,remaining)} if remaining>=.2 else {})) if remaining>1/sr else None
    return {'project_id':p['id'],'revision':p['revision'],'available':True,'current':True,
        'take_id':t['take_id'],'measurement_id':narration.digest(binding),'basis':'actual_compiled_pcm',
        'window':located({'start':round(start,6),'end':round(end,6)}),'sample_rate':sr,'channels':channels,
        'take_window':{'start':t['start'],'end':t['end']},
        'covers_whole_take':abs(start-t['start'])<=1/sr and abs(end-t['end'])<=1/sr,'next_window':next_window,
        'measured_samples':len(pcm),'block_seconds':round(sr*.01)/sr,'quiet_threshold_dbfs':THRESHOLD_DB,
        'minimum_quiet_seconds':MIN_QUIET,'levels':total,
        'quiet_spans':[located(x) for x in quiet[:40]],'quiet_span_count':len(quiet),'quiet_spans_truncated':len(quiet)>40,
        'untranscribed_basis':precision,'total':len(rows),'items':rows[offset:offset+limit],
        'next_offset':offset+limit if offset+limit<len(rows) else None,
        'items_meaning':'items 是至少40毫秒未被ASR字音覆盖的区间及其真实电平；不是检测到的停顿或漏字。all_rms_blocks_below_threshold=false 时不能称全程低电平；高电平不能称为字尾延续，低电平不能称为无语音。assessment 中的未知语义结论不能改写为已确认。quiet_seconds 只累计至少40毫秒的低电平连续区间，与所有低电平测量块的总和有区别。',
        'scope':SCOPE,'next':'需要听辨时用 narration_audition(source=compiled,start,seconds)提取实际片段。无听觉能力只能报告电平和识别差异，不能宣称排除错读、重录或截断。'}
