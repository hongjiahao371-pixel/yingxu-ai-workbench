"""Local CLAP candidates. Cosine similarity is not a probability; no source separation."""
from __future__ import annotations
import functools,hashlib,json,math,importlib.util,uuid
from pathlib import Path
import numpy as np
import soundfile as sf
from .core import DATA,fingerprint,get_project,project_dir,write_json,save_project,now,dump
from .media import probe,run
VERSION='clap-semantics-2';SR=48000;CLIP=480000;MODEL_DIR=DATA/'models'/'clap'
ASSETS=('audio_model_quantized.onnx','text_model_quantized.onnx','tokenizer.json')
LABELS=[
 {'id':'jazz','label':'爵士','prompt':'jazz music with swing rhythm and saxophone','group':'genre'},
 {'id':'funk','label':'放克','prompt':'funk music with slap bass and rhythmic groove','group':'genre'},
 {'id':'lofi','label':'Lo-Fi','prompt':'lo-fi chill beats music','group':'genre'},
 {'id':'hiphop','label':'嘻哈','prompt':'hip hop music with beat and rap','group':'genre'},
 {'id':'electronic-pulse','label':'电子脉冲','prompt':'electronic music with pulsing synth arpeggio','group':'genre'},
 {'id':'ambient','label':'氛围','prompt':'ambient music with soft evolving pads','group':'genre'},
 {'id':'rock','label':'摇滚','prompt':'rock music with electric guitar and drums','group':'genre'},
 {'id':'orchestral','label':'管弦','prompt':'orchestral classical music with strings and brass','group':'genre'},
 {'id':'chiptune','label':'芯片音乐','prompt':'chiptune 8-bit video game music','group':'genre'},
 {'id':'acoustic','label':'原声','prompt':'acoustic music with guitar and soft instruments','group':'genre'},
 {'id':'playful-percussion','label':'俏皮打击','prompt':'playful percussion with marimba and pizzicato','group':'genre'},
 {'id':'pop-music','label':'流行','prompt':'pop music with catchy melody','group':'genre'},
 {'id':'typing','label':'键盘敲击','prompt':'keyboard typing clicks','group':'event'},
 {'id':'click','label':'鼠标点击','prompt':'mouse click sound','group':'event'},
 {'id':'whoosh','label':'呼啸','prompt':'whoosh transition sound','group':'event'},
 {'id':'pop','label':'砰','prompt':'pop bubble sound','group':'event'},
 {'id':'chime','label':'风铃','prompt':'chime bell ding sound','group':'event'},
 {'id':'impact','label':'撞击','prompt':'impact hit boom sound','group':'event'},
 {'id':'beep','label':'提示音','prompt':'electronic beep tone','group':'event'},
 {'id':'speech-only','label':'仅人声','prompt':'a person speaking','group':'event'},
 {'id':'speech-over-music','label':'人声配乐','prompt':'person speaking over background music','group':'event'},
 {'id':'music-only','label':'仅音乐','prompt':'music without vocals','group':'event'},
 {'id':'ambient-noise','label':'环境噪声','prompt':'background ambient room noise','group':'event'},
 {'id':'silence','label':'静音','prompt':'silence','group':'event'},
]

def engine_status():
    missing=[n for n in ASSETS if not (MODEL_DIR/n).is_file()]
    missing += [n for n in ['onnxruntime','tokenizers'] if importlib.util.find_spec(n) is None]
    return {'ready':not missing,'missing':missing,'model':'CLAP HTSAT · 本地相似度候选'}

@functools.lru_cache(maxsize=8)
def _hash_assets(manifest,labels):
    h=hashlib.sha256((VERSION+labels).encode())
    for path,size,mtime in manifest:
        h.update(Path(path).read_bytes())
    return h.hexdigest()[:24]

def engine_signature():
    try:manifest=tuple((str(MODEL_DIR/n),(MODEL_DIR/n).stat().st_size,(MODEL_DIR/n).stat().st_mtime_ns) for n in ASSETS)
    except OSError:return 'missing'
    return _hash_assets(manifest,dump(LABELS))

def _mel_filter():
    def mel(f):return f/(200/3) if f<1000 else 15+np.log(f/1000)/(np.log(6.4)/27)
    def hz(m):return m*(200/3) if m<15 else 1000*np.exp((m-15)*np.log(6.4)/27)
    edges=np.array([hz(m) for m in np.linspace(mel(50),mel(14000),66)])
    fft=np.linspace(0,SR/2,513);ramps=edges[:,None]-fft[None,:];diff=np.diff(edges)
    filters=np.maximum(0,np.minimum(-ramps[:-2]/diff[:-1,None],ramps[2:]/diff[1:,None]))
    return filters*(2/(edges[2:]-edges[:-2]))[:,None]
MEL=_mel_filter()

def features(samples):
    x=np.asarray(samples,dtype=np.float64)
    if x.ndim!=1 or not np.isfinite(x).all():raise ValueError('音频样本需要有限值单声道数组')
    x=x[:CLIP]
    if 0<len(x)<CLIP:x=np.tile(x,CLIP//len(x))
    x=np.pad(x,(0,CLIP-len(x)))
    frames=np.lib.stride_tricks.sliding_window_view(np.pad(x,(512,512),mode='reflect'),1024)[::480]
    spec=np.abs(np.fft.rfft(frames*np.hanning(1025)[:-1]))**2
    return (10*np.log10(np.maximum(spec@MEL.T,1e-10)))[None,None].astype(np.float32)

@functools.lru_cache(maxsize=4)
def _session(sig,name,folder):
    import onnxruntime as ort
    options=ort.SessionOptions();options.intra_op_num_threads=4;options.inter_op_num_threads=1
    return ort.InferenceSession(str(Path(folder)/name),sess_options=options,providers=['CPUExecutionProvider'])

def _unit(x):
    x=np.asarray(x,np.float32);return x/np.maximum(np.linalg.norm(x,axis=-1,keepdims=True),1e-8)

class ClapEngine:
    features=staticmethod(features)
    def __init__(self):
        status=engine_status()
        if not status['ready']:raise ValueError('声音引擎未准备好，请运行「安装声音引擎.cmd」：'+', '.join(status['missing']))
        self.signature=engine_signature();cache=MODEL_DIR/f'labels_{self.signature}.npz';vectors=None
        if cache.is_file():
            try:
                with np.load(cache,allow_pickle=False) as z:
                    value=z['vectors']
                    if value.shape==(len(LABELS),512) and np.isfinite(value).all():vectors=value
            except (ValueError,OSError,KeyError):pass
        if vectors is None:
            from tokenizers import Tokenizer
            tok=Tokenizer.from_file(str(MODEL_DIR/'tokenizer.json'));tok.enable_padding(pad_id=1,pad_token='<pad>');tok.enable_truncation(max_length=512)
            encoded=tok.encode_batch(['The sound of '+l['prompt']+'.' for l in LABELS])
            ids=np.asarray([e.ids for e in encoded],np.int64)
            vectors=_unit(_session(self.signature,ASSETS[1],str(MODEL_DIR)).run(None,{'input_ids':ids})[0])
            temp=cache.with_suffix('.'+uuid.uuid4().hex+'.tmp')
            with temp.open('wb') as f:np.savez(f,vectors=vectors)
            temp.replace(cache)
        self.vectors=vectors;self.session=_session(self.signature,ASSETS[0],str(MODEL_DIR))
    def classify(self,x):
        emb=_unit(self.session.run(None,{'input_features':features(x)})[0])[0];scores=self.vectors@emb
        return {key:[{'id':LABELS[i]['id'],'label':LABELS[i]['label'],'score':round(float(scores[i]),4)} for i in sorted([i for i,l in enumerate(LABELS) if l['group']==group],key=lambda i:-scores[i])[:n]] for key,group,n in [('genres','genre',3),('events','event',4)]}

def current_semantics(p):
    r=p.get('reference_sound')
    if not r or r.get('version')!=VERSION or not p.get('reference'):return None
    try:
        if r.get('fingerprint')!=fingerprint(p['reference']):return None
        if r.get('status')=='no_audio':return r
        if r.get('engine_signature')!=engine_signature():return None
        if r.get('preview_path') and Path(r['preview_path']).is_file():return r
    except OSError:pass
    return None

def _valid_segment(s,index,total):
    if not isinstance(s,dict) or s.get('id')!=index or s.get('start')!=index*10 or abs(s.get('end',-1)-min((index+1)*10,total))>.002:return False
    for channel in ['mix','side']:
        if channel not in s:continue
        for group in ['genres','events']:
            rows=s[channel].get(group)
            if not isinstance(rows,list):return False
            for row in rows:
                if not isinstance(row,dict) or row.get('id') not in {l['id'] for l in LABELS} or not isinstance(row.get('score'),(int,float)) or not math.isfinite(row['score']):return False
    return 'mix' in s

def analyse_semantics(pid,task,max_segments=12):
    if not isinstance(max_segments,int) or isinstance(max_segments,bool) or not 1<=max_segments<=120:raise ValueError('每次处理段数需为 1 至 120')
    p=get_project(pid);source=Path(p.get('reference') or '')
    if not source.is_file():raise ValueError('请先选择本地参考片')
    fp=fingerprint(source);sig=engine_signature();folder=project_dir(pid)/'reference_semantics'/fp;folder.mkdir(parents=True,exist_ok=True)
    cache=folder/f'{VERSION}_{sig}.json';wav=folder/'stereo_mix.wav'
    base={'version':VERSION,'fingerprint':fp,'engine_signature':sig,'created':now(),'preview_path':str(wav),'segments':[],'note':'混合音轨和立体声差值的相似度候选，未做人声/配乐分离；分数不是概率，需回听确认。10 秒窗口不能定位短促音效的准确发生点。'}
    def persist(result):
        task.check();q=get_project(pid)
        if Path(q.get('reference') or '').resolve()!=source.resolve() or fingerprint(source)!=fp or engine_signature()!=sig:raise ValueError('参考片或音频引擎已变化，请重新分析')
        write_json(cache,result);q['reference_sound']=result;save_project(q)
    info=probe(source);task.check()
    if not info.get('has_audio'):
        result={**base,'status':'no_audio','complete':True,'preview_path':None,'total_segments':0,'analysed_segments':0};persist(result);return {'cached':False,'analysed':0}
    if not engine_status()['ready']:raise ValueError('请先运行「安装声音引擎.cmd」，准备本地 CLAP 模型')
    if not wav.is_file():
        task.update(2,'提取立体声混合音轨');pending=folder/'pending.wav'
        run(['ffmpeg','-v','error','-y','-i',str(source),'-vn','-ac','2','-ar',str(SR),'-c:a','pcm_f32le',str(pending)],task,600);task.check();pending.replace(wav)
    stored={}
    if cache.is_file():
        try:stored=json.loads(cache.read_text(encoding='utf8'))
        except (ValueError,OSError):pass
    with sf.SoundFile(wav) as stream:
        duration=len(stream)/SR;total=math.ceil(duration/10)
        rows={s['id']:s for s in stored.get('segments',[]) if isinstance(s,dict) and type(s.get('id')) is int and 0<=s['id']<total and _valid_segment(s,s['id'],duration)}
        base.update(total_segments=total,duration=round(duration,4));engine=None;new=0
        for idx in range(total):
            if idx in rows:continue
            if new>=max_segments:break
            task.check()
            if engine is None:engine=ClapEngine()
            stream.seek(idx*CLIP);data=stream.read(CLIP,dtype='float32',always_2d=True)
            mid=data.mean(axis=1);side=(data[:,0]-data[:,1])*.5
            rms=float(np.sqrt(np.mean(mid.astype(float)**2)));side_rms=float(np.sqrt(np.mean(side.astype(float)**2)))
            row={'id':idx,'start':idx*10,'end':round(min((idx+1)*10,duration),3),'rms_db':round(20*math.log10(max(rms,1e-10)),2),'side_rms_db':round(20*math.log10(max(side_rms,1e-10)),2)}
            row['mix']=engine.classify(mid) if rms>1e-3 else {'genres':[],'events':[],'silent':True}
            if side_rms>10**(-50/20) and side_rms/max(rms,1e-10)>.04:row['side']=engine.classify(side)
            task.check();rows[idx]=row;new+=1
            result={**base,'status':'partial','complete':False,'analysed_segments':len(rows),'segments':[rows[i] for i in sorted(rows)]};persist(result)
            task.update(5+90*len(rows)/total,f'声音候选 {len(rows)}/{total} 段 · 本次 {new}/{max_segments}')
    result={**base,'status':'ready' if len(rows)==total else 'partial','complete':len(rows)==total,'analysed_segments':len(rows),'segments':[rows[i] for i in sorted(rows)]};persist(result)
    return {'cached':new==0,'analysed':new,'complete':result['complete']}
