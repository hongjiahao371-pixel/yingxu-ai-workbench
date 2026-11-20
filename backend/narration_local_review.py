"""Bounded local ASR evidence for suspect original word clocks.

Never overwrites the original transcript or changes selected audio. A take can
explicitly reference a current review; compilation binds the exact review digest.
"""
from __future__ import annotations
import copy,json,math,re
from pathlib import Path
from . import core,media,narration

VERSION='source-region-asr-1'
SCOPE='从原始录音提取最多30秒重新做本地语音识别；不修改原始识别、剪辑或音频。新字音仍是识别证据，不代表听审。'


def folder(pid):return core.project_dir(pid)/'source_reviews'


def binding(p):
    path,fp,caps=narration.source_state(p)
    if not caps:raise ValueError('先识别原始口播，再复查局部')
    return {'version':VERSION,'source_fingerprint':fp,'transcript_signature':narration.digest(caps),
            'model':media.SPEECH_MODEL}


def validate_caps(caps,start,end):
    if not caps:raise ValueError('局部未识别出字音；没有生成可用的剪点凭据')
    for c in caps:
        for row in [c,*c.get('words',[])]:
            a,b=row.get('start'),row.get('end')
            if any(type(v) not in (int,float) or not math.isfinite(v) for v in (a,b)):
                raise ValueError('局部识别时间无效')
            if a<start-.002 or b>end+.002 or b<a or not isinstance(row.get('text'),str):
                raise ValueError('局部识别超出提取范围')
        if not c.get('words'):raise ValueError('局部识别没有逐字时间，不能作为精确剪点凭据')
        if any(w['start']<c['start']-.002 or w['end']>c['end']+.002 for w in c['words']):
            raise ValueError('局部字音超出句段范围')


def load(p,review_id):
    if not isinstance(review_id,str) or not re.fullmatch(r'[a-f0-9]{16}',review_id):raise ValueError('局部复核编号无效')
    path=folder(p['id'])/(review_id+'.json')
    if not path.is_file():raise ValueError('局部复核记录不存在')
    report=json.loads(path.read_text('utf8'))
    if report.get('id')!=review_id or report.get('project_id')!=p['id'] or report.get('binding')!=binding(p):
        raise ValueError('局部复核来源已变化，请重新核对原音')
    audio=folder(p['id'])/(review_id+'.wav')
    if not audio.is_file() or core.fingerprint(audio)!=report.get('audio_fingerprint'):
        raise ValueError('局部复核录音文件已变化')
    validate_caps(report['captions'],report['start'],report['end'])
    return report


def for_take(p,take,default):
    rid=take.get('source_review_id')
    if rid is None:return default,None
    if not isinstance(take.get('reason'),str) or not take['reason'].strip():
        raise ValueError('使用局部复核剪点必须说明 reason')
    report=load(p,rid)
    if take['source_start']<report['start']-.002 or take['source_end']>report['end']+.002:
        raise ValueError(f"{take.get('take_id','未命名选段')} 选段超出局部复核覆盖范围："
                         f"提交 [{take['source_start']:.6f}, {take['source_end']:.6f}] 秒；"
                         f"复核 {rid} 仅覆盖 [{report['start']:.6f}, {report['end']:.6f}] 秒。"
                         '请扩大原音复核范围，或拆为分别引用各自证据的选段；本批修改未保存。')
    return report['captions'],{'review_id':rid,'digest':narration.digest(report),'binding':report['binding']}


def timing_candidates(caps,start=None,end=None):
    rows=[]
    for cap in caps:
        collapsed=[]
        for w in cap.get('words',[]):
            if (start is not None and w['end']<=start) or (end is not None and w['start']>=end):continue
            text=re.sub(r'[^\w\u4e00-\u9fff]','',w['text'])
            duration=w['end']-w['start']
            if text and duration<=.002:
                collapsed.append(w)
            else:
                if len(collapsed)>=3:
                    rows.append({'start':collapsed[0]['start'],'end':collapsed[-1]['end'],'text':''.join(x['text'] for x in collapsed),'duration':round(collapsed[-1]['end']-collapsed[0]['start'],4),'kind':'collapsed_word_timing_candidate'})
                collapsed=[]
            if text and duration>max(1.2,.35*len(text)):
                rows.append({'start':w['start'],'end':w['end'],'text':w['text'],'duration':round(duration,4),
                             'kind':'local_word_timing_candidate'})
        if len(collapsed)>=3:
            rows.append({'start':collapsed[0]['start'],'end':collapsed[-1]['end'],'text':''.join(x['text'] for x in collapsed),'duration':round(collapsed[-1]['end']-collapsed[0]['start'],4),'kind':'collapsed_word_timing_candidate'})
    return rows


def summary(report):
    return {k:report[k] for k in ('id','project_id','start','end','binding','created','scope')}|{
        'segment_count':len(report['captions']),'text':''.join(c['text'] for c in report['captions']),
        'word_timing_candidates':timing_candidates(report['captions']),
        'timing_note':'候选只是异常字音时长，不自动证明重录。ASR可能把两遍重录合成一句并拉长单字时间；不能仅凭局部文字只有一遍否定实际剪后音轨的重复候选。有冲突时取更短、互不重叠窗口分别复核，再选完整一遍，不凭估计剪点。'}


def signal_summary(audio,start):
    """Measured quiet spans supplement ASR clocks; never speech segmentation."""
    import numpy as np
    import soundfile as sf
    x,sr=sf.read(str(audio),dtype='float32',always_2d=True)
    step=max(1,round(sr*.01));n=len(x)//step
    if not n:return {'quiet_spans':[],'scope':'录音太短，没有完整测量窗'}
    # Measure all channels without cancellation from a stereo downmix.
    blocks=x[:n*step].reshape(n,step,x.shape[1]);rms=np.sqrt(np.mean(blocks**2,axis=(1,2)))
    quiet=rms<10**(-50/20);spans=[];lo=None
    for i,value in enumerate([*quiet,False]):
        if value and lo is None:lo=i
        if not value and lo is not None:
            if (i-lo)*step/sr>=.04:
                spans.append({'start':round(start+lo*step/sr,6),'end':round(start+i*step/sr,6),
                              'rms_dbfs':round(float(20*np.log10(max(float(np.sqrt(np.mean(rms[lo:i]**2))),1e-9))),1)})
            lo=None
    return {'window_seconds':step/sr,'quiet_threshold_dbfs':-50,'quiet_spans':spans,
            'scope':'真实录音每10毫秒RMS、至少40毫秒低电平区间。弱辅音也可能低电平；这些不是自动安全剪点，须与前后字音、局部识别和实际导出一起核对。'}


def review(pid,task,start,seconds,revision):
    p=core.get_project(pid)
    if type(revision) is not int or p['revision']!=revision:raise ValueError('局部复核需要最新 expected_revision')
    a=narration.number(start,0,3*3600,'局部复核起点');length=narration.number(seconds,.2,30,'局部复核时长')
    before=binding(p);source=narration.source_state(p)[0];duration=media.probe(source)['duration']
    if a+length>duration+.001:raise ValueError('局部复核范围超出原始录音')
    destination=folder(pid);destination.mkdir(exist_ok=True)
    for path in destination.glob('*.json'):
        old=json.loads(path.read_text('utf8'))
        if old.get('binding')==before and abs(old['start']-a)<.000001 and abs(old['end']-a-length)<.000001:
            try:return summary(load(p,old['id']))|{'cached':True}
            except (ValueError,OSError):pass
    rid=core.uid();wav=destination/(rid+'.wav')
    media.run(['ffmpeg','-v','error','-n','-ss',a,'-i',source,'-t',length,'-vn','-ac','1','-ar','16000','-c:a','pcm_s16le',wav],task,180)
    caps,info=media.recognize_file(str(wav),task)
    caps=copy.deepcopy(caps)
    for c in caps:
        for row in [c,*c.get('words',[])]:
            row['start']=round(float(row['start'])+a,6);row['end']=round(float(row['end'])+a,6)
    validate_caps(caps,a,a+length)
    task.check();current=core.get_project(pid)
    if current['revision']!=revision or binding(current)!=before:raise ValueError('复查期间工程或原音变化，未保存过期凭据')
    report={'id':rid,'project_id':pid,'start':a,'end':a+length,'binding':before,
            'captions':caps,'engine':dict(media.WHISPER_ENGINE),'audio_fingerprint':core.fingerprint(wav),
            'created':core.now(),'scope':SCOPE}
    core.write_json(destination/(rid+'.json'),report)
    task.update(99,'局部原音重新识别完成；原稿与选段未改变')
    return summary(report)|{'cached':False}


def read(args):
    p=core.get_project(args['project_id']);rid=args.get('review_id');offset=args.get('offset',0);limit=args.get('limit',30)
    if rid:
        report=load(p,rid);rows=report['captions'];base=summary(report)
        base['signal']=signal_summary(folder(p['id'])/(rid+'.wav'),report['start'])
    else:
        rows=[];base={'project_id':p['id'],'scope':SCOPE}
        for path in sorted(folder(p['id']).glob('*.json'),key=lambda x:x.stat().st_mtime,reverse=True):
            try:rows.append(summary(load(p,path.stem)))
            except (ValueError,OSError):continue
    end=offset+limit
    return {**base,'revision':p['revision'],'total':len(rows),'items':rows[offset:end],'next_offset':end if end<len(rows) else None}
