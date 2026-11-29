"""Measure rendered stems, not planned volume sliders. No perception claims."""
import math
from pathlib import Path
import numpy as np
import soundfile as sf

VERSION='rendered-stem-levels-v1'
ROLES=('voice','music','sfx','listening')
SCOPE='测量实际母带处理前分轨和最终PCM；电平差仅是压声风险线索，不代表语音可懂度、选曲或耳听验收。试听不统一增益、不作EQ。'

def db(value):return round(20*math.log10(max(float(value),1e-6)),2)

def bins(path,step=.2):
    """All channels contribute energy; no phase-cancelling mono downmix."""
    rows=[]
    with sf.SoundFile(path) as f:
        if not 8000<=f.samplerate<=192000 or not 1<=f.channels<=8:raise ValueError('音轨格式不支持')
        sr=f.samplerate;size=round(sr*step);index=0;power=0.;peak=0.
        for x in f.blocks(blocksize=size,dtype='float64',always_2d=True):
            if not np.isfinite(x).all():raise ValueError('实际音轨含无效采样')
            energy=float(np.sum(x*x));n=x.size;maximum=float(np.max(np.abs(x),initial=0))
            rows.append({'start':index/sr,'end':(index+len(x))/sr,'rms_dbfs':db(math.sqrt(energy/max(1,n))),
                         'peak_dbfs':db(maximum),'peak_linear':maximum})
            power+=energy;peak=max(peak,maximum);index+=len(x)
        if not index:raise ValueError('实际音轨为空')
        return rows,{'sample_rate':sr,'channels':f.channels,'frames':index,'duration':index/sr,
                     'rms_dbfs':db(math.sqrt(power/(index*f.channels))),'sample_peak_dbfs':db(peak),'peak_linear':peak}

def merged(rows,minimum):
    out=[]
    for row in rows:
        if out and abs(out[-1]['end']-row['start'])<1e-6:
            out[-1]['end']=row['end'];out[-1]['worst_margin_db']=min(out[-1]['worst_margin_db'],row.get('margin_db',120))
        else:out.append({'start':row['start'],'end':row['end'],'worst_margin_db':row.get('margin_db',120)})
    return [r for r in out if r['end']-r['start']>=minimum-1e-6]

def measure(p,folder,task):
    folder=Path(folder);tracks={};metadata={}
    for role in ROLES:
        task.check();path=folder/f'stem_{role}.wav'
        if path.is_file():tracks[role],metadata[role]=bins(path)
    if not {'voice','music','sfx'}<=set(tracks):raise ValueError('缺少实际口播/BGM/音效分轨，不能由混音推测压声情况')
    final,metadata['mix']=bins(folder/'mix.wav')
    fmt={(r['sample_rate'],r['channels'],r['frames']) for r in metadata.values()}
    if len(fmt)!=1:raise ValueError('实际分轨采样率、声道或长度不一致')
    duration=sum(s['frames'] for s in p['scenes'])/p['fps']
    if abs(metadata['mix']['duration']-duration)>1/metadata['mix']['sample_rate']+1e-6:raise ValueError('音轨长度不匹配当前工程')
    from . import sound_coverage
    coverage=sound_coverage.report(p)
    intervals=p.get('listening',[]);risks={'music_masking_candidate':[],'sfx_masking_candidate':[],'silent_music_candidate':[]}
    active=0;voice=tracks['voice'];music=tracks['music'];fx=tracks['sfx']
    for v,m,s in zip(voice,music,fx):
        task.check()
        if any(v['start']<w['end'] and v['end']>w['start'] for w in intervals):continue
        if v['rms_dbfs']<=-42:continue
        active+=v['end']-v['start']
        for kind,row,margin in [('music_masking_candidate',m,12),('sfx_masking_candidate',s,6)]:
            d=v['rms_dbfs']-row['rms_dbfs']
            if d<margin:risks[kind].append({'start':v['start'],'end':v['end'],'margin_db':d})
        # Planned source may be silent; distinguish this from absent arrangement.
        if m['rms_dbfs']<-65 and coverage['state']=='planned' and coverage['mode']!='none':
            if not any(v['start']<g['end'] and v['end']>g['start'] for g in coverage['gaps']):
                risks['silent_music_candidate'].append({'start':v['start'],'end':v['end']})
    issues=[]
    for kind,rows in risks.items():
        for row in merged(rows,1. if kind=='silent_music_candidate' else .4):
            a,b=row['start'],row['end'];pos=0;scenes=[]
            for scene in p['scenes']:
                end=pos+scene['frames']/p['fps']
                if pos<b and end>a:scenes.append(scene['id'])
                pos=end
            issues.append({'kind':kind,**row,'scene_ids':scenes,'captions':[c['text'] for c in p['captions'] if c['start']<b and c['end']>a],
                           'severity':'review','note':'实际分轨电平测量候选，不是已经确认压住口播；先核对相应片段，再决定增益。'})
    # Exact sample reads at listening boundaries, independent of block alignment.
    listening=[]
    for w in intervals:
        item={k:w.get(k) for k in ('product','group','start','end','gain_db')};peaks={}
        for role in ROLES:
            path=folder/f'stem_{role}.wav'
            if not path.is_file():raise ValueError('试听区间缺少实际试听分轨')
            with sf.SoundFile(path) as f:
                a,b=round(w['start']*f.samplerate),round(w['end']*f.samplerate)
                f.seek(a);x=f.read(b-a,dtype='float64',always_2d=True)
                if len(x)!=b-a:raise ValueError('试听分轨短于指定窗口')
                peaks[role]=float(np.max(np.abs(x),initial=0))
                if role=='listening':item['rms_dbfs']=db(np.sqrt(np.mean(x*x)))
        item['other_stems_silent']=all(peaks[k]==0 for k in ('voice','music','sfx'))
        item['sample_peak_dbfs']=db(peaks['listening']);listening.append(item)
        if not item['other_stems_silent']:issues.append({'kind':'listening_contamination','severity':'error','start':w['start'],'end':w['end'],'note':'实测试听区间混入非试听声音'})
    if metadata['mix']['peak_linear']>=1:issues.append({'kind':'sample_clipping','severity':'error','note':'最终PCM采样达到或超过满刻度；需检查增益。不是true-peak测量。'})
    return {'version':VERSION,'scope':SCOPE,'duration':duration,'voice_active_seconds':round(active,3),'tracks':metadata,
            'thresholds':{'window_seconds':.2,'voice_active_rms_dbfs':-42,'music_margin_db':12,'sfx_margin_db':6,'silent_music_dbfs':-65},
            'issues':issues,'listening':listening,'full_audio_review':False,'quality_accepted':False}

def destination(p):
    from . import core
    return core.project_dir(p['id'])/'mix_verification.json'

def binding(p):
    from . import production as pr
    state=p.get('production') or {}
    if state.get('origin')!='workbench' or p.get('audio_mode')=='mixed':raise ValueError('需要工作台准备的独立口播/BGM/音效分轨，外部混音不能拆分核验')
    ready=pr.status(p,True)
    if not ready.get('ready'):raise ValueError('当前精剪已失效，请重新 production_prepare：'+'；'.join(ready.get('issues',[])))
    folder=Path(state['source']);paths=[folder/f'stem_{r}.wav' for r in ROLES[:3]]+[folder/'mix.wav',Path(state['plan']['audio'])]
    if p.get('listening'):paths.append(folder/'stem_listening.wav')
    return {'version':VERSION,'revision':p['revision'],'plan_digest':state['plan_digest'],'files':[pr.stamp(v) for v in paths]}

def verify(pid,task):
    from . import core,production as pr
    p=core.get_project(pid);before=binding(p);dest=destination(p)
    if dest.exists():
        import json
        old=json.loads(dest.read_text('utf8'))
        if old.get('binding')==before:return brief(old)|{'cached':True}
    task.update(5,'测量实际口播、BGM、音效和试听分轨')
    r=measure(p,p['production']['source'],task)
    task.update(85,'校验实际混音和分轨文件')
    r['sha256']={row['path']:pr.sha(row['path']) for row in before['files']}
    task.check()
    if binding(core.get_project(pid))!=before:raise ValueError('混音或工程在检查期间改变，未保存过期检查')
    r.update(binding=before,created=core.now(),project_id=pid,revision=p['revision']);core.write_json(dest,r)
    task.update(99,'分轨测量完成；风险候选须结合实际片段判断')
    return brief(r)|{'cached':False}

def brief(r):
    from collections import Counter
    return {k:r[k] for k in ('version','scope','created','project_id','revision','duration','tracks','thresholds','listening','full_audio_review','quality_accepted')}|{
        'available':True,'current':True,'binding':r['binding'],'counts':dict(Counter(x['kind'] for x in r['issues'])),
        'total':len(r['issues']),'technical_errors':sum(x['severity']=='error' for x in r['issues'])}

def read(args):
    import json
    from . import core
    p=core.get_project(args['project_id']);base={'project_id':p['id'],'revision':p['revision'],'available':False,'current':False,'scope':SCOPE,'total':0,'items':[],'next_offset':None}
    try:b=binding(p)
    except (ValueError,OSError,KeyError) as exc:return base|{'reason':str(exc)}
    dest=destination(p)
    if not dest.exists():return base|{'reason':'运行 run_job(kind=mix_check) 测量实际混音'}
    r=json.loads(dest.read_text('utf8'))
    if r.get('binding')!=b:return base|{'reason':'声音或工程已经改变，请重新运行 mix_check'}
    a=args.get('offset',0);end=a+args.get('limit',30)
    return brief(r)|{'items':r['issues'][a:end],'next_offset':end if end<len(r['issues']) else None}

