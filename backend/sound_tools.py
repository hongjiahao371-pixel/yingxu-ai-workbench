"""Model-independent sound authoring and actual, bounded audio evidence."""
from __future__ import annotations
import base64,copy,io,math
from pathlib import Path
import numpy as np
import soundfile as sf
from . import core,media,sound_design as sd,sound_coverage

LIBRARY=[{'type':k,'seconds':len(sd.synth_effect(k))/sd.SR,'suggested_use':use}
         for k,use in zip(sd.KINDS,('按键或接口点击','大幅移动或转场','轻量标识进入','确认与重点揭示','章节落点','文字逐步呈现'))]


def music_segments(p,items):
    if not isinstance(items,list) or len(items)>100:raise ValueError('配乐片段最多 100 项')
    duration=sum(s['frames'] for s in p['scenes'])/p['fps'];assets={a['id']:a for a in p['assets']}
    rows=[];bindings={}
    for index,item in enumerate(items):
        if not isinstance(item,dict) or set(item)-{'asset_id','start','end','source_in','gain_db','fade_in','fade_out'}:raise ValueError('配乐条目字段无效')
        a=assets.get(item.get('asset_id'))
        if not a or a['kind'] not in ('audio','video') or not Path(a['path']).is_file():
            raise ValueError(f"配乐片段 {index+1}，素材 {item.get('asset_id','未指定')}：配乐需要本工程已扫描的真实音频素材；本批声音方案未保存")
        values={k:item.get(k,d) for k,d in [('start',None),('end',None),('source_in',0),('gain_db',0),('fade_in',.3),('fade_out',.3)]}
        if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in values.values()):raise ValueError('配乐时间、增益和淡入淡出必须是有限数字')
        lo,hi=values['start'],values['end'];length=hi-lo
        if not 0<=lo<hi<=duration+1e-6 or values['source_in']<0:raise ValueError('配乐时间超出时间线')
        if not -60<=values['gain_db']<=0:raise ValueError('单段配乐增益需在 -60..0 dB；总增益另用 music_db')
        if any(not 0<=values[k]<=5 for k in ('fade_in','fade_out')) or values['fade_in']+values['fade_out']>length:raise ValueError('配乐淡入淡出超过片段长度')
        info=media.probe(a['path'])
        context=f"配乐片段 {index+1}，素材 {a.get('name',a['id'])} [{a['id']}]"
        if not info.get('has_audio'):raise ValueError(context+' 没有音轨；本批声音方案未保存')
        if values['source_in']+length>info['duration']+.001:
            remaining=max(0,info['duration']-values['source_in'])
            raise ValueError(f"{context} 长度不足：成片区间 [{lo:.3f}, {hi:.3f}] 秒需要 {length:.3f} 秒；"
                             f"素材入点 {values['source_in']:.3f} 秒，实际全长 {info['duration']:.3f} 秒，剩余 {remaining:.3f} 秒。"
                             '请缩短本段或选择足够长的音频；不会自动循环补齐，本批声音方案未保存。')
        row={'asset_id':a['id'],**{k:float(v) for k,v in values.items()}}
        rows.append(row);bindings[a['id']]=core.fingerprint(a['path'])
    rows.sort(key=lambda x:x['start'])
    if any(a['end']>b['start']+1e-6 for a,b in zip(rows,rows[1:])):raise ValueError('配乐片段不能重叠；请在相接处设置淡入淡出')
    return rows,bindings


def save_plan(args, *, prepared=None):
    with core.TASK_LOCK,core.LOCK:
        p=core.get_project(args['project_id']);core.ensure_idle(p['id'])
        if p['revision']!=args['expected_revision']:raise ValueError('工程版本冲突，请重新读取声音方案')
        if p.get('production'):raise ValueError('精剪声音已锁定；先 production_release，改声音后重新 production_prepare')
        original=p
        if prepared is not None:
            if prepared['id']!=p['id'] or prepared['revision']!=p['revision'] or args.get('action','replace')!='replace':
                raise ValueError('声音方案与当前工程版本不一致')
            p=prepared
        if p['audio_mode']=='mixed':raise ValueError('完整混音不能单独修改音效或配乐，请使用独立口播模式')
        action=args.get('action','replace')
        if action in ('suspend','restore') and (args.get('cues') or 'music' in args or 'summary' in args or 'ducking' in args):raise ValueError('暂存/恢复只传 action 与 cues=[]，不能同时替换方案')
        if action=='suspend':
            q=copy.deepcopy(p)
            if p.get('sound_design'):
                q['suspended_sound_design']=copy.deepcopy(p['sound_design']);q.pop('sound_design');q['auto_sfx']=False
            result={'revision':p['revision'],'can_apply':True,'suspended':bool(q.get('suspended_sound_design')),'note':'配乐音效方案已暂存；修改镜头后 restore 会重新核验时刻和来源，不自动证明新画面搭配合适。'}
            if args.get('dry_run'):return dict(result,dry_run=True)
            if q==p:return dict(result,changed=False)
            core.commit_change(p,q,'暂存声音方案以编辑镜头');return dict(result,revision=q['revision'],changed=True)
        if action=='set_ducking':
            old=sd.current_design(p)
            if not old or old.get('origin')!='agent_explicit' or p.get('suspended_sound_design'):raise ValueError('先保存或恢复当前有效声音方案，再调整口播避让')
            if args.get('cues') or 'music' in args or 'summary' in args:raise ValueError('set_ducking 只传 cues=[] 和 ducking，原音乐音效保留')
            if args.get('ducking') not in ('legacy','voice_priority'):raise ValueError('ducking 需为 legacy 或 voice_priority')
            args={**args,'cues':copy.deepcopy(old['cues']),'music':copy.deepcopy(old['music']),'summary':old.get('summary','声音方案')}
        elif action=='fill_gaps':
            old=sd.current_design(p)
            if p.get('suspended_sound_design') or not old or old.get('origin')!='agent_explicit' or old.get('music',{}).get('mode')!='segments':
                raise ValueError('仅能补齐当前有效的分段配乐方案；先恢复过期/暂存方案。无配乐或完整混音不能擅自补齐。')
            if args.get('cues'):raise ValueError('fill_gaps 只传 cues=[]，原有音效由工具保留，不能同时修改')
            music=args.get('music',{})
            if set(music)-{'mode','segments'} or music.get('mode')!='segments':raise ValueError('fill_gaps 需要 music.mode=segments，只填写新增配乐片段')
            additions,_=music_segments(p,music.get('segments',[]))
            if not additions:raise ValueError('请填写需要补入缺口的配乐片段')
            gaps=sound_coverage.report(p)['gaps']
            for row in additions:
                lo,hi=round(row['start']*sd.SR),round(row['end']*sd.SR)
                if not any(round(g['start']*sd.SR)<=lo<hi<=round(g['end']*sd.SR) for g in gaps):
                    raise ValueError('新增配乐必须完整位于未配乐缺口内，不能覆盖原配乐或试听；请重新 sound_read(section=coverage)')
            args={**args,'cues':copy.deepcopy(old['cues']),
                  'music':{'mode':'segments','segments':copy.deepcopy(old['music']['segments'])+additions},
                  'summary':args.get('summary',old.get('summary','补齐配乐缺口')),'ducking':args.get('ducking',old.get('ducking','legacy'))}
        elif action=='restore':
            old=p.get('suspended_sound_design')
            if not old:raise ValueError('没有暂存的声音方案')
            if p.get('sound_design'):raise ValueError('已有新声音方案，不能直接恢复覆盖')
            # Reuse only the explicit authored decisions; validation below checks
            # real clip lengths, scene IDs, cue tails, and listening boundaries.
            args={**args,'cues':copy.deepcopy(old['cues']),'music':copy.deepcopy(old.get('music',{'mode':'selected'})),'summary':old.get('summary','恢复已保存的声音方案'),'ducking':old.get('ducking','legacy')}
        elif action!='replace':raise ValueError('未知声音方案操作')
        if not p['scenes']:raise ValueError('请先完成镜头编排再设计声音')
        cues=sd.validate_cues(args['cues'],p)
        # Silent listening windows are an invariant, including effect tails.
        for c in cues:
            i=next(i for i,s in enumerate(p['scenes']) if s['id']==c['scene_id'])
            start=sum(s['frames'] for s in p['scenes'][:i])/p['fps']+c['offset']
            end=start+(c['seconds'] if c['type']=='asset' else len(sd.synth_effect(c['type']))/sd.SR)
            if any(start<x['end'] and end>x['start'] for x in p.get('listening',[])):raise ValueError('音效或尾音与试听对比重叠，请移到试听外')
        music=copy.deepcopy(args.get('music',{'mode':'selected'}));mode=music.get('mode')
        if set(music)-{'mode','segments'} or mode not in ('selected','segments','none'):raise ValueError('配乐模式无效')
        if mode!='segments' and music.get('segments'):raise ValueError('仅分段模式允许配乐片段')
        rows,bindings=music_segments(p,music.get('segments',[])) if mode=='segments' else ([],{})
        if mode=='segments' and not rows:raise ValueError('分段模式需要至少一个配乐片段')
        q=copy.deepcopy(p)
        for c in cues:
            if c['type']=='asset':
                a=next(a for a in p['assets'] if a['id']==c['asset_id']);bindings[a['id']]=core.fingerprint(a['path'])
        depends_ref=any(c['evidence_segments'] for c in cues)
        d={'origin':'agent_explicit','summary':sd._clean(args.get('summary','Agent 编排的声音方案')),
           'cues':cues,'music':{'mode':mode,'segments':rows},'music_bindings':bindings,
           'timeline_signature':sd.timeline_signature(q),'reference_required':depends_ref,
           'listening_signature':sd._h(p.get('listening',[])),
           'reference_signature':sd._ref_sig(sd.current_semantics(p)) if depends_ref else '',
           'created':core.now()}
        ducking=args.get('ducking','legacy')
        if ducking not in ('legacy','voice_priority'):raise ValueError('ducking 需为 legacy 或 voice_priority')
        if ducking!='legacy':d['ducking']=ducking
        d['plan_id']=sd._h(d);q['sound_design']=d;q['auto_sfx']=False
        q.pop('suspended_sound_design',None)
        result={'revision':p['revision'],'can_apply':True,'cues':len(cues),'music_mode':mode,'music_segments':len(rows),
                'coverage':sound_coverage.summary(sound_coverage.report(q)),
                'listening_windows_muted':len(p.get('listening',[])),
                'note':'配乐分段替换默认配乐，总增益和口播避让仍生效；试听窗口保持原录音。'}
        if args.get('dry_run'):return {**result,'dry_run':True}
        core.commit_change(original,q,'Agent 编排配乐与音效');core.event(p['id'],'已保存配乐与音效方案')
        return {**result,'revision':q['revision'],'version_id':q['versions'][-1]['id']}


def read(args):
    p=core.get_project(args['project_id']);section=args.get('section','summary')
    if section=='mix_checks':
        from . import mix_verification
        return mix_verification.read(args)
    base={'project_id':p['id'],'revision':p['revision']}
    coverage=sound_coverage.report(p) if section in ('summary','coverage') else None
    if section=='coverage':
        offset=args.get('offset',0);end=offset+args.get('limit',30);rows=coverage['gaps']
        return {**base,**sound_coverage.summary(coverage),'issues':coverage['issues'],
                'listening_windows':coverage['listening_windows'],
                'total':len(rows),'items':rows[offset:end],'next_offset':end if end<len(rows) else None}
    if section=='summary':
        design=sd.current_design(p)
        return {**base,'audio_mode':p['audio_mode'],'locked':bool(p.get('production')),
                'selected_music':p.get('music'),'music_db':p['music_db'],'sfx_db':p['sfx_db'],
                'auto_sfx':p.get('auto_sfx'),'design':p.get('sound_design'),'design_valid':bool(design),
                'suspended_design':p.get('suspended_sound_design'),
                'coverage':sound_coverage.summary(coverage),
                'listening':p.get('listening',[]),'library':LIBRARY,
                'audition':'sound_audition 返回真实 WAV 和实测电平；无音频感知不能声称已回听。'}
    if section=='assets':
        rows=[{k:a.get(k) for k in ('id','name','kind','duration','description','tags','has_audio')} for a in p['assets'] if a['kind'] in ('audio','video') and not a.get('excluded')]
    else:
        from .reference_audio import current_audio
        ra=current_audio(p);rs=sd.current_semantics(p)
        if section=='reference_summary':return {**base,'available':bool(ra or rs),'audio':{k:v for k,v in (ra or {}).items() if k not in ('bins','preview_path','profile_path')},'semantic_status':{k:rs.get(k) for k in ('status','complete','analysed_segments','total_segments')} if rs else None,'note':'数值与声音类别候选，不等于歌曲识别或实际听审。'}
        if section=='reference_segments':rows=(rs or {}).get('segments',[])
        else:rows=(ra or {}).get('bins',[])
    offset=args.get('offset',0);end=offset+args.get('limit',30)
    return {**base,'total':len(rows),'items':rows[offset:end],'next_offset':end if end<len(rows) else None}


def audition(args):
    from . import delivery,production
    p=core.get_project(args['project_id']);source=args['source'];start=args.get('start',0);seconds=args.get('seconds',10);gain=args.get('gain_db',0)
    if source=='effect':
        if start:raise ValueError('内置音效从起点试听')
        samples=sd.synth_effect(args.get('effect',''))[:,None];identity={'effect':args['effect']}
    else:
        if source=='asset':item=next((a for a in p['assets'] if a['id']==args.get('asset_id')),None)
        elif source=='export':item=next((a for a in p['exports'] if a['id']==args.get('export_id')),None)
        elif source=='library':item={'path':args['library_path'],'id':args['library_identity']['id']}
        else:item={'path':p.get('reference',''),'id':'reference'}
        if not item or not Path(item['path']).is_file():raise ValueError('音频来源不可访问')
        observed_stamp=production.stamp(item['path']) if source=='export' else None
        info=media.probe(item['path'])
        if not info.get('has_audio') or not 0<=start<info['duration']:raise ValueError('来源没有音轨或试听入点越界')
        seconds=min(seconds,info['duration']-start)
        pan=['-af','pan=stereo|c0=c0|c1=c0'] if info.get('audio_channels')==1 else []
        raw=media.run(['ffmpeg','-v','error','-ss',start,'-i',item['path'],'-t',seconds,'-vn',*pan,'-ar','48000','-ac','2','-f','f32le','-'],timeout=60)
        samples=np.frombuffer(raw,dtype='<f4').reshape(-1,2).copy();identity={'id':item['id'],'fingerprint':core.fingerprint(item['path'])}
    if not len(samples) or not np.isfinite(samples).all():raise ValueError('无法取得有效音频样本')
    samples=samples*10**(gain/20);peak=float(np.max(abs(samples)));rms=float(np.sqrt(np.mean(samples.astype(np.float64)**2)))
    if peak>=1:raise ValueError('试听增益造成削波，请降低增益')
    buffer=io.BytesIO();sf.write(buffer,samples,48000,format='WAV',subtype='PCM_24')
    evidence=delivery.register_evidence(p,item,'audio',start,start+len(samples)/48000,observed_stamp) if source=='export' else None
    return {'audio':{'type':'audio','mimeType':'audio/wav','data':base64.b64encode(buffer.getvalue()).decode()},
            'evidence_id':evidence,
            'source':source,**identity,'start':start,'seconds':len(samples)/48000,'gain_db':gain,
            'rms_dbfs':round(20*math.log10(max(rms,1e-12)),3),'peak_dbfs':round(20*math.log10(max(peak,1e-12)),3),
            'scope':'实际音频片段；仅重采样为 48kHz 与明确增益，无均衡、降噪、响度归一化。RMS 不是 LUFS。'}
