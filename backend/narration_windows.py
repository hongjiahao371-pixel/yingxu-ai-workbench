"""Stable ASR windows from the actual compiled waveform, cached by PCM content.

Moving a take on the timeline must not change how an unrelated take is decoded.
This is recognition evidence only: joining transcripts is not an audible seam check.
"""
from __future__ import annotations
import copy,hashlib,json,math
from numbers import Real
import soundfile as sf
from . import core,media,narration

VERSION='compiled-take-pcm-v1'
MAX_SECONDS=60


def windows(p,sample_rate,total_frames):
    rows=[];previous=0
    for take in p['voice_compilation']['mapping']:
        a=round(take['start']*sample_rate);b=round(take['end']*sample_rate)
        if a<previous or b<=a or b>total_frames:
            raise ValueError('口播复核窗口超出实际编译音轨或互相重叠')
        previous=b
        for start in range(a,b,MAX_SECONDS*sample_rate):
            rows.append({'take_id':take['take_id'],'first_sample':start,
                         'last_sample':min(b,start+MAX_SECONDS*sample_rate),
                         'split_take':b-a>MAX_SECONDS*sample_rate})
    if not rows:raise ValueError('精剪口播没有可复核的选段')
    return rows


def valid_captions(captions,duration):
    if not isinstance(captions,list):return False
    for cap in captions:
        if not isinstance(cap,dict) or not isinstance(cap.get('words',[]),list):return False
        for row in [cap,*cap.get('words',[])]:
            if not isinstance(row,dict) or not isinstance(row.get('text'),str):return False
            a,b=row.get('start'),row.get('end')
            if any(isinstance(x,bool) or not isinstance(x,Real) or not math.isfinite(x) for x in (a,b)):return False
            if a<-.002 or b>duration+.002 or b<a:return False
        if any(w['start']<cap['start']-.002 or w['end']>cap['end']+.002 for w in cap.get('words',[])):return False
    return True


class WindowTask:
    def __init__(self,parent,index,total):self.parent=parent;self.index=index;self.total=total
    def check(self):self.parent.check()
    def update(self,percent,message):
        self.parent.update(5+90*(self.index+max(0,min(100,percent))/100)/self.total,
                           f'复核实际口播 {self.index+1}/{self.total} · {message}')


def recognize(p,task):
    # The source is the *compiled* file. Original narration/caption text is never
    # passed to recognition or used as a replacement for waveform evidence.
    path=narration.audio_path(p);folder=core.project_dir(p['id'])/'verification_windows'
    folder.mkdir(exist_ok=True)
    engine=media.speech_backend()
    captions=[];evidence=[];reused=0
    with sf.SoundFile(path) as source:
        sample_rate=source.samplerate;duration=len(source)/sample_rate
        plan=windows(p,sample_rate,len(source))
        for index,window in enumerate(plan):
            task.check();a,b=window['first_sample'],window['last_sample']
            source.seek(a);pcm=source.read(b-a,dtype='float32',always_2d=True)
            if len(pcm)!=b-a:raise ValueError('实际编译音轨不足复核窗口长度')
            signature={'version':VERSION,'engine':engine,'sample_rate':sample_rate,
                       'channels':source.channels,'samples':len(pcm),
                       'pcm_sha256':hashlib.sha256(pcm.tobytes()).hexdigest()}
            key=narration.digest(signature);record=folder/(key+'.json');wav=folder/(key+'.wav')
            cached=None
            if record.is_file():
                try:
                    old=json.loads(record.read_text('utf8'))
                    if old.get('binding')==signature and valid_captions(old.get('captions'),len(pcm)/sample_rate):cached=old
                except (OSError,ValueError,TypeError):pass
            if cached is None:
                # Float PCM preserves the selected compiled samples, including
                # quiet-edge fades. No gain, denoising, or transcript prompts.
                sf.write(wav,pcm,sample_rate,subtype='FLOAT')
                local,info=media.recognize_file(str(wav),WindowTask(task,index,len(plan)))
                if not valid_captions(local,len(pcm)/sample_rate):raise ValueError('分段复核识别时间超出实际音频窗口')
                local=copy.deepcopy(local)
                for cap in local:
                    for row in [cap,*cap.get('words',[])]:
                        row['start']=float(row['start']);row['end']=float(row['end'])
                task.check()
                cached={'binding':signature,'captions':local,'engine':dict(media.WHISPER_ENGINE),'created':core.now()}
                core.write_json(record,cached)
            else:reused+=1
            offset=a/sample_rate
            for cap in copy.deepcopy(cached['captions']):
                for row in [cap,*cap.get('words',[])]:
                    row['start']=round(row['start']+offset,6);row['end']=round(row['end']+offset,6)
                captions.append(cap)
            evidence.append({**window,'start':offset,'end':b/sample_rate,'pcm_sha256':signature['pcm_sha256'],
                             'cache_key':key,'recognition_created':cached['created']})
            task.update(5+90*(index+1)/len(plan),f'实际口播窗口 {index+1}/{len(plan)}；已复用 {reused} 段未变音频')
    return captions,duration,engine,{'mode':'take_windows','version':VERSION,'window_count':len(evidence),
        'reused_window_count':reused,'windows':evidence,
        'scope':'按实际编译音轨选段独立识别，使用解码PCM内容校验复用，时钟映射回当前时间线。仅核对口播选段，不验证试听、句间静音及剪点听感；超过60秒的选段拆窗，窗口边界仍需回听。'}
