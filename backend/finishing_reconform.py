"""Carry actual finishing across explicit, source-evidenced speech replacements.

Speech always uses the native compiler's sample clock. Only visual boundaries
are rounded to frames; no audio is stretched or rounded to fit video frames.
"""
import bisect,copy
from . import core,media,narration,production,production_build,sound_design as sound,sound_tools
from .storyboard_retime import source_version

EPS=1/narration.SR+1e-8
def same(a,b):return abs(a-b)<=EPS


def retime_music(project, segments, clock):
    """Respect actual source length and retain intentional gaps between tracks."""
    if not segments:
        return [], []
    assets = {asset['id']: asset for asset in project['assets']}
    durations = {}
    retimed, adjustments = [], []
    previous_end = None
    for segment in sorted(segments, key=lambda row: row['start']):
        asset_id = segment['asset_id']
        if asset_id not in durations:
            durations[asset_id] = media.probe(assets[asset_id]['path'])['duration']
        desired_start, desired_end = clock(segment['start']), clock(segment['end'])
        start = desired_start
        if previous_end is not None and same(segment['start'], previous_end):
            start = retimed[-1]['end']
        available = durations[asset_id] - segment['source_in']
        if available <= 0:
            raise ValueError('配乐素材已没有可解码的剩余时长：'+asset_id)
        # Floor at the audio sample boundary so rounding cannot overrun EOF.
        end = min(desired_end, start + int(available*narration.SR)/narration.SR)
        if end <= start:
            raise ValueError('口播修订压缩了整段配乐，请重新安排该片段：'+asset_id)
        row = dict(segment, start=start, end=end)
        total_fade = row['fade_in'] + row['fade_out']
        if total_fade > end-start:
            row['fade_in'] *= (end-start)/total_fade
            row['fade_out'] = end-start-row['fade_in']
        if not same(start,desired_start) or not same(end,desired_end) or row['fade_in']!=segment['fade_in']:
            adjustments.append({'asset_id':asset_id,'intended':[desired_start,desired_end],
                                'applied':[start,end],'reason':'按素材可用时长保留原配乐，不循环补齐。'})
        retimed.append(row)
        previous_end = segment['end']
    validated, _ = sound_tools.music_segments(project,retimed)
    return validated, adjustments


def clock_map(old,new,changes,listening_gains=None):
    listening_gains=listening_gains or []
    left=old['voice_compilation']['mapping'];right=new['voice_compilation']['mapping']
    changed={r['old_take_id']:r['new_take_ids'] for r in changes}
    if (not changes and not listening_gains) or len(changed)!=len(changes):raise ValueError('明确列出唯一的修订选段组或试听增益')
    if set(changed)-{t['take_id'] for t in left}:raise ValueError('修订前选段不存在')
    lookup={t['take_id']:t for t in right}
    if len(lookup)!=len(right):raise ValueError('新选段编号重复')
    groups=[];sequence=[];anchors=[]
    for before in left:
        ids=changed.get(before['take_id'],[before['take_id']])
        if not ids or any(i not in lookup for i in ids):raise ValueError('修订后选段不存在')
        after=[lookup[i] for i in ids];sequence.extend(ids)
        explicit=before['take_id'] in changed
        if not explicit:
            if any(not same(before[k],after[0][k]) for k in ('source_start','source_end','gap_after')) or any(before.get(k)!=after[0].get(k) for k in ('sentence_id','speed','text','source_review_id','intentional_repeat')):
                raise ValueError('存在未明确列入的口播修订：'+before['take_id'])
        else:
            def original_selection(t):
                return t['take_id']==before['take_id'] and all(same(t[k],before[k]) for k in ('source_start','source_end')) and t.get('source_review_id')==before.get('source_review_id')
            if any(not original_selection(t) and (not t.get('source_review_id') or not t.get('reason')) for t in after):
                raise ValueError('修订组选段必须绑定局部原音复查和理由')
            if any(t.get('speed',1)!=1 for t in after):raise ValueError('口播修订不支持变速')
        groups.append({'old':before,'new':after,'changed':explicit})
        if any(t['start']<after[-1]['end']-EPS and t['end']>after[0]['start']+EPS for t in new.get('listening',[])):
            raise ValueError('试听插在修订口播组中间：'+before['take_id']+'。拆成多选段后，先用 narration_patch(set_inserts) 将原句后的试听移到组末 '+after[-1]['take_id']+'，再重新编译；不要删除修订组或修改字音剪点绕过检查。')
        anchors.extend([(before['start'],after[0]['start']),(before['end'],after[-1]['end'])])
    if sequence!=[t['take_id'] for t in right] or len(set(sequence))!=len(sequence):raise ValueError('选段组必须完整覆盖新顺序一次；不支持顺便改序或删除整句')
    a=old.get('listening',[]);b=new.get('listening',[])
    if len(a)!=len(b):raise ValueError('试听数量改变')
    gains={}
    for row in listening_gains:
        i=row['index']
        if isinstance(i,bool) or not isinstance(i,int) or not 0<=i<len(a) or i in gains:raise ValueError('试听增益编号无效或重复')
        before=narration.number(row['before_db'],-30,12,'原试听增益');after=narration.number(row['after_db'],-30,12,'新试听增益')
        if before!=a[i].get('gain_db',0) or after!=b[i].get('gain_db',0) or before==after or not isinstance(row.get('reason'),str) or not row['reason'].strip():raise ValueError('试听增益必须与新旧真实编译完全对应并说明依据')
        gains[i]=row
    for i,(x,y) in enumerate(zip(a,b)):
        ignored=('start','end','gain_db') if i in gains else ('start','end')
        if {k:v for k,v in x.items() if k not in ignored}!={k:v for k,v in y.items() if k not in ignored} or not same(x['end']-x['start'],y['end']-y['start']):raise ValueError('试听来源、增益、顺序或长度改变')
        anchors.extend([(x['start'],y['start']),(x['end'],y['end'])])
    anchors.extend([(0,0),(old['voice_duration'],new['voice_duration'])]);anchors.sort()
    unique=[]
    for a,b in anchors:
        if unique and same(a,unique[-1][0]):
            if not same(b,unique[-1][1]):
                lo,hi=sorted((b,unique[-1][1]))
                # A formerly on-frame speech end can gain less than a frame
                # of compiler-created silence before a test or file end.
                if hi-lo>1/new['fps']+EPS or any(t['start']<hi-EPS and t['end']>lo+EPS for t in [*right,*new.get('listening',[])]):
                    raise ValueError('同一旧边界出现冲突的新时钟')
                unique[-1]=(a,hi)
        else:unique.append((a,b))
    if any(y[1]<=x[1] for x,y in zip(unique,unique[1:])):raise ValueError('修订映射不单调或删除了全部间隔')
    xs=[a for a,b in unique]
    def clock(t):
        if t<-EPS or t>xs[-1]+EPS:raise ValueError('精剪层时间超出旧音轨')
        if t<=0:return 0.
        if t>=xs[-1]:return unique[-1][1]
        i=bisect.bisect_right(xs,t)-1;a,b=unique[i];c,d=unique[i+1]
        return b+(t-a)*(d-b)/(c-a)
    return clock,groups,unique

def prepare(current,old,changes,listening_gains=None):
    if current.get('scenes') or current.get('production'):raise ValueError('重新编译口播后且新时间线为空时使用')
    if not old.get('scenes') or old.get('audio_mode')!='narration':raise ValueError('历史版本需要实际画面和独立口播')
    for k in ('audio_mode','music','music_db','sfx_db','auto_sfx','caption_size','editing_profile','width','height','fps'):
        if current.get(k)!=old.get(k):raise ValueError('声音或显示设置发生其他改变')
    if old.get('visual_protection') or old.get('caption_suppression') or any(s.get('locked') or s.get('mosaic') or s.get('redactions') for s in old['scenes']):raise ValueError('人工保护、字幕隐藏或隐私遮挡需要单独安排')
    a=old.get('voice_compilation') or {};b=current.get('voice_compilation') or {}
    if not a.get('mapping') or not b.get('mapping') or a.get('id')==b.get('id') or a.get('source_fingerprint')!=b.get('source_fingerprint'):raise ValueError('需要同一原音的两次真实编译')
    if current.get('timing_estimated') or old.get('timing_estimated') or narration.compilation_issues(old) or narration.compilation_issues(current):raise ValueError('新旧实际口播凭据已过期')
    clock,groups,anchors=clock_map(old,current,changes,listening_gains);fps=old['fps']
    assets={x['id']:x for x in current['assets']};prior={x['id']:x for x in old['assets']}
    for s in old['scenes']:
        aid=s['asset_id'];x=prior.get(aid);y=assets.get(aid)
        if not x or not y or y.get('excluded') or any(x.get(k)!=y.get(k) for k in ('path','lut','log_profile','fingerprint')):raise ValueError('画面来源、LUT或排除状态改变')
        if y.get('fingerprint') and core.fingerprint(y['path'])!=y['fingerprint']:raise ValueError('实际素材文件改变')
    q=copy.deepcopy(current);q['scenes']=copy.deepcopy(old['scenes']);titles=copy.deepcopy(old.get('finishing_test_titles',{}))
    state=old.get('production')
    if state:
        if state.get('origin')!='workbench' or not production.status(old,True).get('ready'):raise ValueError('旧精剪计划无效')
        targets={s['scene_id']:s for s in state['plan']['scenes']}
        for s in q['scenes']:
            target=targets[s['id']]
            if target.get('redactions'):raise ValueError('精剪隐私遮挡不能迁移')
            g=copy.deepcopy(state['plan']['assets'][target['asset']]['grade'])
            s.update(finishing_grade=g,exposure=g.get('brightness',0)/.2,saturation=g['saturation'],denoise=g.get('denoise',False),stabilize=g['stabilization']!='none')
            s['labels']=copy.deepcopy(target.get('editorial_labels',s.get('labels',[])))
            if target['kind']=='listening':titles[s['id']]=target['title']
    q['finishing_test_titles']=titles;positions={};changes_out=[];cursor=0
    for s in q['scenes']:
        lo=cursor/fps;cursor+=s['frames'];hi=cursor/fps
        start=round(clock(lo)*fps);end=round(clock(hi)*fps);frames=end-start
        if frames<min(s['frames'],6):raise ValueError('修订将产生碎镜头：'+s['id'])
        if assets[s['asset_id']]['kind']!='image' and s['source_in']+frames/fps>assets[s['asset_id']]['duration']+.001:raise ValueError('镜头延长超出原素材；需先安排足够长的镜头：'+s['id'])
        positions[s['id']]={'old':lo,'new':start/fps,'end':end/fps}
        for label in s.get('labels',[]):
            la=clock(lo+label.get('start',0))-start/fps;lb=clock(lo+label.get('end',hi-lo))-start/fps
            label.update(start=max(0,la),end=min(frames/fps,lb))
            if label['end']-label['start']<min(.2,hi-lo):raise ValueError('修订会截短标识到不可读：'+s['id'])
        if frames!=s['frames']:changes_out.append({'scene_id':s['id'],'before_frames':s['frames'],'after_frames':frames})
        s['frames']=frames;s.pop('storyboard_unit',None)
    if cursor!=a['total_frames'] or sum(s['frames'] for s in q['scenes'])!=b['total_frames']:raise ValueError('新旧画面总帧数与实际音轨不符')
    # Never stretch subtitle word clocks. Corrected text survives only for
    # unchanged source selections; repaired groups use the newly compiled text.
    q['captions']=[]
    for cap in old['captions']:
        owners=[g for g in groups if cap['start']>=g['old']['start']-EPS and cap['end']<=g['old']['end']+EPS]
        if len(owners)!=1:raise ValueError('字幕跨口播组选段边界，先拆开字幕')
        g=owners[0]
        if g['changed']:continue
        c=copy.deepcopy(cap);delta=g['new'][0]['start']-g['old']['start']
        for row in [c,*c.get('words',[])]:row.update(start=row['start']+delta,end=row['end']+delta)
        q['captions'].append(c)
    for cap in current['captions']:
        owners=[g for g in groups if g['changed'] and cap['start']>=g['new'][0]['start']-EPS and cap['end']<=g['new'][-1]['end']+EPS]
        if owners:q['captions'].append(copy.deepcopy(cap))
    q['captions'].sort(key=lambda c:c['start']);q['caption_suppression']=[]
    for g in groups:
        if g['changed'] and not any(c['start']<g['new'][-1]['end'] and c['end']>g['new'][0]['start'] for c in q['captions']):raise ValueError('修订组没有新字幕，不能沿用旧字幕掩盖漏句')
    for s in q['scenes']:
        pos=positions[s['id']];s['subtitle']=''.join(c['text'] for c in q['captions'] if c['start']<pos['end'] and c['end']>pos['new'])
    if old.get('suspended_sound_design'):raise ValueError('旧声音方案尚未恢复')
    design=copy.deepcopy(old.get('sound_design'));music_adjustments=[]
    if design:
        if sound.current_design(old) is None:raise ValueError('旧声音方案过期')
        for cue in design.get('cues',[]):
            pos=positions[cue['scene_id']];at=pos['old']+cue['offset'];mapped=clock(at)
            for g in groups:
                if not g['changed'] and g['old']['start']<=at<g['old']['end']:
                    mapped=at+g['new'][0]['start']-g['old']['start'];break
            cue['offset']=max(0,mapped-pos['new'])
        music=design.get('music',{})
        if music.get('mode')=='segments':
            music['segments'],music_adjustments=retime_music(q,music['segments'],clock)
        q.pop('audio_scene_basis',None);q['sound_design']=design
        design['timeline_signature']=sound.timeline_signature(q);design['listening_signature']=sound._h(q.get('listening',[]))
        sound.validate_cues(design.get('cues',[]),q)
        if sound.current_design(q) is None:raise ValueError('声音来源不能重新核验')
    for k in ('storyboard','sound_design_draft','suspended_sound_design'):q.pop(k,None)
    check=production_build.preflight(q)
    if not check['can_prepare']:raise ValueError('恢复后预检失败：'+'；'.join(x['text'] for x in check['issues'] if x['severity']=='error'))
    report={'source_revision':old['revision'],'groups':copy.deepcopy(changes),'listening_gains':copy.deepcopy(listening_gains or []),'scene_changes':changes_out,'clock_anchors':anchors,'music_adjustments':music_adjustments,'scenes':len(q['scenes']),'captions':len(q['captions']),'listening':len(q.get('listening',[])),
            'scope':'原生口播采样时钟保持不变，只有画面边界取整到帧；镜头以原速延长/缩短尾部，保留来源、调色、标识位置及声音配置。修订组采用新字幕，其他字幕精确平移。仍需重新识别、检查镜头语义并完整导出复核。'}
    q['finishing_reconform']=report
    return q,report

def reconform(args):
    with core.TASK_LOCK,core.LOCK:
        core.ensure_idle(args['project_id']);p=core.get_project(args['project_id'])
        if p['revision']!=args['expected_revision']:raise ValueError('工程版本冲突，请重新读取')
        old,vid=source_version(p,args['source_revision']);q,report=prepare(p,old,args['groups'],args.get('listening_gains'));dry=args.get('dry_run',True)
        if not dry:
            q['status']='已随原音修订恢复精剪层，待重新核对与完整导出';core.commit_change(p,q,'按采样级口播修订恢复精剪层')
        return {k:v for k,v in report.items() if k!='clock_anchors'}|{'can_apply':True,'dry_run':dry,'revision':p['revision'] if dry else q['revision'],'source_version_id':vid}
