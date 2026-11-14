"""Local same-phrase candidates. Correlation is evidence, not hearing or certainty.
"""
from __future__ import annotations
import hashlib,json,math
from pathlib import Path
import numpy as np
from scipy.signal import stft,correlate
from backend import core,media

VERSION='band-ncc-1';SR=8000;HOP=80;WINDOW=256

def features(samples):
    x=np.asarray(samples,dtype=np.float32)
    if x.ndim!=1 or len(x)<WINDOW or not np.isfinite(x).all():raise ValueError('音频样本无效或过短')
    f,_,z=stft(x,SR,nperseg=WINDOW,noverlap=WINDOW-HOP,boundary=None,padded=False)
    power=np.abs(z)**2;edges=np.geomspace(120,3600,15)
    return np.array([np.log(np.maximum(power[(f>=lo)&(f<hi)].mean(axis=0),1e-12)) for lo,hi in zip(edges[:-1],edges[1:])],np.float32)

def phrase_candidates(reference,target,seconds,search_start=0):
    """Independently centered per-band NCC tolerates constant gain / EQ changes."""
    if target.shape[1]<reference.shape[1]:raise ValueError('目标搜索区间短于参考片段')
    n=reference.shape[1];ones=np.ones(n);scores=[]
    for x,y in zip(reference.astype(float),target.astype(float)):
        x=x-x.mean();energy=np.sum(x*x)
        if energy/n<1e-5:continue
        sums=correlate(y,ones,mode='valid',method='fft')
        variance=np.maximum(correlate(y*y,ones,mode='valid',method='fft')-sums*sums/n,0)
        denom=np.sqrt(variance*energy)
        scores.append(np.divide(correlate(y,x,mode='valid',method='fft'),denom,out=np.zeros_like(denom),where=denom>1e-8))
    if len(scores)<5:return {'candidates':[],'reason':'参考片段缺乏足够的随时间变化特征，无法可靠匹配','used_bands':len(scores)}
    values=np.clip(np.mean(scores,axis=0),-1,1);working=values.copy();rows=[]
    radius=max(100,round(seconds*SR/HOP/2))
    for _ in range(5):
        i=int(np.argmax(working));score=float(working[i])
        if not np.isfinite(score):break
        rows.append({'source_in':round(search_start+i*HOP/SR,4),'correlation':round(score,5)})
        working[max(0,i-radius):min(len(working),i+radius+1)]=-np.inf
    margin=rows[0]['correlation']-rows[1]['correlation'] if len(rows)>1 else None
    # A constrained one-position search cannot establish a unique best match.
    strong=rows[0]['correlation']>=.65 and margin is not None and margin>=.04
    return {'candidates':rows,'used_bands':len(scores),'peak_margin':None if margin is None else round(margin,5),
            'strong_unique_candidate':strong,'reason':'存在较强且独立的匹配峰，仍需核对试听内容与画面。' if strong else '匹配较弱或存在多个近似位置，不能直接认定同一乐句。'}

def level(x):return round(20*math.log10(max(float(np.sqrt(np.mean(x.astype(float)**2))),1e-12)),2)

def analyse_samples(reference,target,seconds,search_start=0):
    result=phrase_candidates(features(reference),features(target),seconds,search_start)
    result.update(reference_rms_dbfs=level(reference),search_rms_dbfs=level(target))
    for row in result['candidates']:
        start=round((row['source_in']-search_start)*SR);clip=target[start:start+round(seconds*SR)]
        row['rms_dbfs']=level(clip)
        row['has_full_duration']=len(clip)>=round(seconds*SR)
    best=result['candidates'][0] if result['candidates'] else None
    usable=bool(best and best['has_full_duration'] and result.get('strong_unique_candidate')
                and min(result['reference_rms_dbfs'],best['rms_dbfs'])>=-65)
    result['suggested_source_in']=best['source_in'] if usable else None
    if best and min(result['reference_rms_dbfs'],best['rms_dbfs'])<-65:
        result['reason']='实录电平极低；保留候选供核对，不将底噪相关性当作乐句对齐。'
    result['status']='candidate' if usable else 'unconfirmed'
    result['scope']='仅分析单声道频带相关性，不修改素材、增益或时间线；RMS不是LUFS或主观响度。不代表实际听审，不校正录音时钟漂移。'
    return result

def bounded(value,lo,hi,name):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not lo<=value<=hi:raise ValueError(name+' 超出范围')
    return float(value)

def decode(path,start,length,allow_short=False):
    raw=media.run(['ffmpeg','-v','error','-ss',start,'-i',path,'-t',length,'-vn','-ar',SR,'-ac',1,'-f','f32le','-'],timeout=120)
    x=np.frombuffer(raw,np.float32).copy()
    if not allow_short and len(x)<round(length*SR)-1:raise ValueError('实际解码音轨不足所选时长')
    return x

def align(args):
    p=core.get_project(args['project_id']);by_id={a['id']:a for a in p['assets']}
    ref=by_id.get(args['reference_asset_id']);tar=by_id.get(args['target_asset_id'])
    if not ref or not tar or any(a.get('kind') not in ('audio','video') for a in (ref,tar)):raise ValueError('需要本工程两份真实音频/视频素材编号')
    if ref['id']==tar['id']:raise ValueError('请选择另一份录音；同一文件不能证明跨设备对齐')
    if any(not Path(a['path']).is_file() for a in (ref,tar)):raise ValueError('来源文件当前不可访问，请检查素材路径')
    initial={a['id']:core.fingerprint(a['path']) for a in (ref,tar)}
    ri,ti=media.probe(ref['path']),media.probe(tar['path'])
    if not ri['has_audio'] or not ti['has_audio']:raise ValueError('参考和目标都需要实际音轨')
    seconds=bounded(args.get('seconds',10),5,30,'参考长度')
    start=bounded(args['reference_start'],0,max(0,ri['duration']-seconds),'参考入点')
    lo=bounded(args.get('search_start',0),0,ti['duration'],'搜索起点')
    hi=bounded(args.get('search_end',min(ti['duration'],lo+600)),lo,ti['duration'],'搜索终点')
    if hi-lo<seconds or hi-lo>600:raise ValueError('搜索范围须容纳参考片段且不超过600秒')
    binding={'version':VERSION,'reference_asset_id':ref['id'],'target_asset_id':tar['id'],'source_fingerprints':initial,
             'reference_start':start,'seconds':seconds,'search_start':lo,'search_end':hi}
    key=hashlib.sha256(core.dump(binding).encode()).hexdigest()[:24]
    folder=core.project_dir(p['id'])/'listening_alignment';folder.mkdir(exist_ok=True);dest=folder/(key+'.json')
    if dest.is_file():return json.loads(dest.read_text('utf8'))|{'cached':True,'revision':p['revision']}
    rx=decode(ref['path'],start,seconds);tx=decode(tar['path'],lo,hi-lo,allow_short=True)
    if len(tx)<round(seconds*SR):raise ValueError('目标实际音轨不足参考片段时长')
    result=analyse_samples(rx,tx,seconds,lo)
    if any(core.fingerprint(a['path'])!=initial[a['id']] for a in (ref,tar)):raise ValueError('分析期间来源改变，请重新核对')
    result.update(project_id=p['id'],revision=p['revision'],id=key,binding=binding,cached=False,
                  actual_search_end=round(lo+len(tx)/SR,6),search_truncated=lo>0 or hi<ti['duration'],created=core.now(),
                  next_step='如接受该候选，使用 narration_patch 的 set_inserts 明确填写 source_in；不自动写入，不自动调增益。')
    temporary=folder/(key+'.'+core.uid()+'.tmp');core.write_json(temporary,result);temporary.replace(dest)
    return result
