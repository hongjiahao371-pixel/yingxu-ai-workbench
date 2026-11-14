"""Reference mixed sound measurements. RMS is not LUFS."""
from __future__ import annotations
import math,json
from pathlib import Path
import numpy as np
import soundfile as sf
from scipy.signal import find_peaks,fftconvolve
from .core import fingerprint,get_project,project_dir,write_json,save_project,now
from .media import probe,run

VERSION='audio-2';SR=24000;FFT=1024;HOP=240;BIN=.5
def db(value):return 20*math.log10(max(float(value),1e-10))

def _tempo(flux):
    note='混合音轨的周期性候选；人声、半拍和倍拍会影响结果，不等于配乐 BPM。'
    result={'bpm':None,'periodicity':0.,'note':note}
    if len(flux)<800 or max(flux,default=0)<.01:return result
    x=np.maximum(np.asarray(flux)-np.median(flux),0);x-=x.mean()
    ac=fftconvolve(x,x[::-1],mode='full')[len(x)-1:]
    if ac[0]<1e-10:return result
    ac/=ac[0];lo=math.ceil(60/180*SR/HOP);hi=math.floor(60/60*SR/HOP)
    candidates=find_peaks(ac[lo-1:hi+2])[0]+lo-1
    candidates=[i for i in candidates if lo<=i<=hi]
    if not candidates:return result
    lag=max(candidates,key=lambda i:ac[i]);score=float(ac[lag])
    result['periodicity']=round(max(0,score),3)
    if score>=.25:result['bpm']=round(60/(lag*HOP/SR),1)
    return result

def _analyse_blocks(blocks,task=None,total_hint=0):
    buffer=np.empty(0,np.float64);offset=0;previous=None;window=np.hanning(FFT)
    frequencies=np.fft.rfftfreq(FFT,1/SR)
    bins=[];flux=[];times=[];levels=[];total=0;sum_sq=0.;peak=0.;clipped=0
    spectral_sum=centroid_sum=bass_sum=high_sum=0.
    for samples in blocks:
        if task:task.check()
        samples=np.asarray(samples,dtype=np.float64)
        if not len(samples):continue
        count=len(samples);energy=float(np.dot(samples,samples));absval=np.abs(samples)
        start=total/SR;total+=count;sum_sq+=energy;peak=max(peak,float(absval.max()))
        clipped+=int(np.count_nonzero(absval>=.999))
        record={'time':round(start,3),'end':round(total/SR,3),'rms_db':round(db(math.sqrt(energy/count)),2),'peak_db':round(db(absval.max()),2)}
        buffer=np.concatenate((buffer,samples));n=max(0,(len(buffer)-FFT)//HOP+1);local=[]
        for j in range(n):
            frame=buffer[j*HOP:j*HOP+FFT];spectrum=np.abs(np.fft.rfft(frame*window))
            value=0. if previous is None else min(10.,float(np.maximum(spectrum-previous,0).sum()/(spectrum.sum()+1e-12)))
            previous=spectrum;flux.append(value);local.append(value)
            times.append((offset+j*HOP+FFT/2)/SR);levels.append(db(np.sqrt(np.mean(frame*frame))))
            power=spectrum*spectrum;weight=float(power.sum());spectral_sum+=weight
            centroid_sum+=float(np.dot(power,frequencies));bass_sum+=float(power[frequencies<200].sum());high_sum+=float(power[frequencies>5000].sum())
        used=n*HOP;buffer=buffer[used:];offset+=used
        record['flux']=round(float(np.mean(local)) if local else 0.,4);bins.append(record)
        if task and len(bins)%20==0:task.update(min(90,20+70*total/max(total_hint,total)),f'分析声音 {total/SR:.0f} 秒')
    accents=[]
    if flux:
        arr=np.asarray(flux);median=float(np.median(arr));mad=max(.01,float(np.median(np.abs(arr-median))))
        peaks=find_peaks(arr,height=median+3*mad,distance=round(.3*SR/HOP))[0]
        peaks=[int(i) for i in peaks if levels[i]>-45]
        peaks=sorted(sorted(peaks,key=lambda i:arr[i],reverse=True)[:80])
        accents=[{'time':round(times[i],3),'strength':round(min(999.,(float(arr[i])-median)/mad),2)} for i in peaks]
    metrics={'duration':round(total/SR,4),'rms_db':round(db(math.sqrt(sum_sq/max(1,total))),2),'peak_db':round(db(peak),2),
        'clipped_fraction':round(clipped/max(1,total),6),'silent_fraction':round(sum(b['end']-b['time'] for b in bins if b['rms_db']<-60)/max(total/SR,1e-10),6),
        'centroid_hz':round(centroid_sum/max(spectral_sum,1e-12),1),'bass_ratio':round(bass_sum/max(spectral_sum,1e-12),4),'high_ratio':round(high_sum/max(spectral_sum,1e-12),4)}
    return {'metrics':metrics,'bins':bins,'accents':accents,'tempo':_tempo(flux)}

def audio_features(samples,sr=SR,task=None):
    samples=np.asarray(samples)
    if sr!=SR or samples.ndim!=1:raise ValueError('需要 24000 Hz 单声道样本')
    return _analyse_blocks((samples[i:i+int(SR*BIN)] for i in range(0,len(samples),int(SR*BIN))),task,len(samples))

def current_audio(p):
    result=p.get('reference_audio')
    if not result or result.get('version')!=VERSION or not p.get('reference'):return None
    try:
        if result.get('fingerprint')!=fingerprint(p['reference']):return None
        if result.get('status')=='no_audio':return result
        if result.get('status')=='ready' and result.get('preview_path') and Path(result['preview_path']).is_file():return result
    except OSError:pass
    return None

def analyse_audio(pid,task):
    p=get_project(pid);source=Path(p.get('reference') or '')
    if not source.is_file():raise ValueError('请先选择本地参考视频')
    fp=fingerprint(source);folder=project_dir(pid)/'reference_audio'/fp;folder.mkdir(parents=True,exist_ok=True)
    profile_path=folder/f'{VERSION}.json';wav=folder/'mixed_preview.wav'
    if profile_path.is_file():
        try:cached=json.loads(profile_path.read_text(encoding='utf8'))
        except (ValueError,OSError):cached={}
        if current_audio({'reference':str(source),'reference_audio':cached}):
            task.check();p=get_project(pid)
            if fingerprint(p['reference'])!=fp:raise ValueError('参考片已变化，请重新分析')
            p['reference_audio']=cached;save_project(p);return {'cached':True,'profile':cached}
    info=probe(source);task.check()
    result={'version':VERSION,'fingerprint':fp,'source':source.name,'created':now(),'profile_path':str(profile_path)}
    if not info.get('has_audio'):
        result.update(status='no_audio',preview_path=None,metrics={},bins=[],accents=[],tempo={'bpm':None,'periodicity':0},note='参考视频没有音轨。')
    else:
        pending=folder/'mixed_pending.wav';task.update(5,'提取参考混合音轨')
        run(['ffmpeg','-v','error','-y','-i',str(source),'-vn','-ac','1','-ar',str(SR),'-c:a','pcm_s16le',str(pending)],task,600)
        task.check();pending.replace(wav)
        with sf.SoundFile(wav) as stream:result.update(_analyse_blocks(stream.blocks(blocksize=int(SR*BIN),dtype='float64'),task,len(stream)))
        result.update(status='ready',preview_path=str(wav),note='完整混合音轨的数值分析，RMS 是 dBFS，不是 LUFS。突发声音候选可能来自口播、配乐或音效，不能直接视作音效。未分离人声，也未识别乐器或歌曲。')
    task.check();p=get_project(pid)
    if not p.get('reference') or fingerprint(p['reference'])!=fp:raise ValueError('参考片已变化，请重新分析')
    write_json(profile_path,result);p['reference_audio']=result;save_project(p)
    return {'cached':False,'profile':result}
