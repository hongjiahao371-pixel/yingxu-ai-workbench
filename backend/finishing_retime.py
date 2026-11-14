"""Restore finishing after one evidenced, whole-frame narration prefix trim.

This is deliberately narrower than a general ripple editor. New audio must have
already been compiled by the native narration workflow. The original recording,
take order, other speech, gaps and listening recordings must be identical. The
actual old timeline is authoritative, never stale storyboard assignments.
"""
from __future__ import annotations
import copy
import math
from pathlib import Path
from . import core, narration, production, production_build, storyboard_retime
from . import sound_design


def close(a,b):
    return math.isclose(a,b,abs_tol=1/narration.SR+1e-8)


def prepare(current, old):
    if current.get('production') or current.get('scenes'):
        raise ValueError('仅在重新编译口播后且新时间线为空时恢复；不覆盖已有画面')
    if not old.get('scenes') or old.get('audio_mode')!='narration':
        raise ValueError('历史版本必须有独立口播和实际画面时间线')
    for key in ('audio_mode','music','music_db','sfx_db','auto_sfx','caption_size','editing_profile','width','height'):
        if current.get(key)!=old.get(key):raise ValueError('声音或显示设置另有修改，不能混同为句首缩短')
    if any(s.get('locked') or s.get('mosaic') or s.get('redactions') for s in old['scenes']):
        raise ValueError('历史时间线包含锁定或隐私遮挡，不能自动迁移')
    a=old.get('voice_compilation') or {};b=current.get('voice_compilation') or {}
    if (not a.get('mapping') or not b.get('mapping') or a.get('id')==b.get('id')
            or current.get('timing_estimated') or old.get('timing_estimated')
            or a.get('source_fingerprint')!=b.get('source_fingerprint')
            or current['fps']!=old['fps'] or current['fps']!=30):
        raise ValueError('两版需要同一原音、30fps和不同的真实口播编译')
    if narration.compilation_issues(current) or narration.compilation_issues(old):
        raise ValueError('新旧口播编译或录音来源已过期')
    left=a['mapping'];right=b['mapping']
    if ([t['take_id'] for t in left]!=[t['take_id'] for t in right]
            or len({t['take_id'] for t in left})!=len(left)):
        raise ValueError('选段新增、删除或顺序改变，不能按单个句首缩短恢复')
    changed=[]
    for before,after in zip(left,right):
        if not close(before['source_end'],after['source_end']):
            raise ValueError('仅支持缩短一个句首；句尾不能改变')
        if not close(before['source_start'],after['source_start']):
            changed.append((before,after))
    if len(changed)!=1:
        raise ValueError('仅支持一个句首缩短，其他选段必须保持原样')
    before,after=changed[0];delta=after['source_start']-before['source_start']
    frames=round(delta*30)
    if frames<1 or not close(delta,frames/30) or delta>=before['end']-before['start']:
        raise ValueError('句首缩短必须是整视频帧且保留实际口播')
    delta=frames/30;cut=before['start'];end=cut+delta
    if not close(cut*30,round(cut*30)):
        raise ValueError('旧口播入点不在视频帧边界，不能无损沿用画面时钟')
    def clock(t):
        return t if t<=cut else t-delta if t>=end else cut
    for x,y in zip(left,right):
        for key in ('take_id','sentence_id','speed','gap_after','intentional_repeat'):
            if x.get(key)!=y.get(key):raise ValueError('口播身份、语速、停顿或重复标记已改变')
        if not close(clock(x['start']),y['start']) or not close(clock(x['end']),y['end']):
            raise ValueError('编译时钟不是单个句首删除产生的顺延')
    if not close(old['voice_duration']-delta,current['voice_duration']):
        raise ValueError('整片长度不符合句首缩短的实际时长')
    if len(old.get('listening',[]))!=len(current.get('listening',[])):
        raise ValueError('试听数量已变化')
    for x,y in zip(old.get('listening',[]),current.get('listening',[])):
        if ({k:v for k,v in x.items() if k not in ('start','end')}
                !={k:v for k,v in y.items() if k not in ('start','end')}
                or not close(clock(x['start']),y['start']) or not close(clock(x['end']),y['end'])
                or not close(x['end']-x['start'],y['end']-y['start'])):
            raise ValueError('试听来源、增益、长度或顺序发生变化')
    old_assets={x['id']:x for x in old['assets']};assets={x['id']:x for x in current['assets']}
    for s in old['scenes']:
        aid=s['asset_id'];x=old_assets.get(aid);y=assets.get(aid)
        if (not x or not y or y.get('excluded') or x.get('path')!=y.get('path')
                or x.get('lut')!=y.get('lut') or x.get('log_profile')!=y.get('log_profile')
                or x.get('fingerprint')!=y.get('fingerprint')):
            raise ValueError('原画面来源、LUT或排除状态已变化')
        if y.get('fingerprint') and core.fingerprint(y['path'])!=y['fingerprint']:
            raise ValueError('原画面素材文件已变化')
    q=copy.deepcopy(current);q['scenes']=copy.deepcopy(old['scenes'])
    state=old.get('production')
    if state:
        if state.get('origin')!='workbench' or not production.status(old,True).get('ready'):
            raise ValueError('历史精剪必须是工作台生成的当前有效计划')
        plan=state['plan'];lookup={s['scene_id']:s for s in plan['scenes']}
        for s in q['scenes']:
            prior=lookup[s['id']]
            if prior.get('redactions'):raise ValueError('隐私遮挡不能自动迁移')
            grade=copy.deepcopy(plan['assets'][prior['asset']]['grade'])
            s.update(finishing_grade=grade,exposure=grade.get('brightness',0)/.2,
                     saturation=grade['saturation'],denoise=grade.get('denoise',False),
                     stabilize=grade['stabilization']!='none')
        q['finishing_test_titles']={s['scene_id']:s['title'] for s in plan['scenes'] if s['kind']=='listening'}
    else:
        q['finishing_test_titles']=copy.deepcopy(old.get('finishing_test_titles',{}))
    starts={};pos=0;targets=[]
    for s in q['scenes']:
        lo=pos/30;hi=(pos+s['frames'])/30;starts[s['id']]=lo;pos+=s['frames']
        if cut<hi-1e-7 and end>lo+1e-7:
            if cut<lo-1e-7 or end>hi+1e-7 or s['frames']<=frames:
                raise ValueError('删除区间跨镜头或会删除整个镜头，需重新编排')
            targets.append(s)
            # Keep a continuous source shot, shorten its tail to fit the new line.
            # We do not introduce an internal visual jump at the audio edit.
            s['frames']-=frames
            for label in s.get('labels',[]):
                la=lo+label.get('start',0);lb=lo+label.get('end',hi-lo)
                if clock(lb)-clock(la)<1/30-1e-7:
                    raise ValueError('句首缩短会删除标识，需人工重新安排')
                label.update(start=clock(la)-lo,end=clock(lb)-lo)
    if len(targets)!=1 or pos!=a['total_frames']:
        raise ValueError('旧时间线没有唯一覆盖口播删点或长度不符')
    q['captions']=copy.deepcopy(old['captions'])
    for cap in q['captions']:
        lo,hi=clock(cap['start']),clock(cap['end'])
        if hi-lo<1/30-1e-7:raise ValueError('句首缩短会丢失整条显示字幕，需先复核字幕内容')
        cap.update(start=lo,end=hi)
        # Existing word timing inside the removed region no longer describes
        # this deliberately retained text. Drop it, never manufacture alignment.
        if any(w['start']<end and w['end']>cut for w in cap.get('words',[])):
            cap.pop('words',None)
        else:
            for w in cap.get('words',[]):w.update(start=clock(w['start']),end=clock(w['end']))
    q['caption_suppression']=[]
    for lo,hi in old.get('caption_suppression',[]):
        if clock(hi)<=clock(lo):raise ValueError('字幕隐藏范围会丢失，需重新核对')
        q['caption_suppression'].append([clock(lo),clock(hi)])
    if old.get('suspended_sound_design'):raise ValueError('旧声音方案尚未恢复')
    design=copy.deepcopy(old.get('sound_design'))
    if design:
        if sound_design.current_design(old) is None:raise ValueError('旧声音方案已过期')
        for cue in design.get('cues',[]):
            absolute=starts[cue['scene_id']]+cue['offset']
            if cut<=absolute<end:raise ValueError('删除区间包含音效触发点，需重新安排')
            cue['offset']=clock(absolute)-clock(starts[cue['scene_id']])
        for m in design.get('music',{}).get('segments',[]):
            if clock(m['end'])<=clock(m['start']):raise ValueError('删除区间会清空配乐段')
            m.update(start=clock(m['start']),end=clock(m['end']))
        q['sound_design']=design
        # The music continues at its existing speed/source offset; only its
        # out-point/placement follows the shorter narrative, not its waveform.
        q.pop('audio_scene_basis',None)
        design['timeline_signature']=sound_design.timeline_signature(q)
        design['listening_signature']=sound_design._h(q.get('listening',[]))
        sound_design.validate_cues(design.get('cues',[]),q)
        if sound_design.current_design(q) is None:raise ValueError('声音来源无法重新核验')
    for k in ('sound_design_draft','storyboard'):
        q.pop(k,None)
    report={'source_revision':old['revision'],'take_id':before['take_id'],
            'removed_original':[before['source_start'],after['source_start']],
            'removed_output':[cut,end],'removed_frames':frames,
            'shortened_scene_id':targets[0]['id'],'scenes':len(q['scenes']),
            'captions':len(q['captions']),'listening':len(q.get('listening',[])),
            'labels':sum(len(s.get('labels',[])) for s in q['scenes']),
            'sound_cues':len((design or {}).get('cues',[])),
            'music_segments':len((design or {}).get('music',{}).get('segments',[])),
            'scope':'保留真实镜头、调色、标识与修订字幕，仅随已编译的句首缩短顺延；未替代回听或画面复核。'}
    q['finishing_retime']=report
    check=production_build.preflight(q)
    if not check['can_prepare']:
        raise ValueError('恢复后预检不通过：'+'；'.join(x['text'] for x in check['issues'] if x['severity']=='error'))
    return q,report


def retime(args):
    with core.TASK_LOCK,core.LOCK:
        core.ensure_idle(args['project_id']);p=core.get_project(args['project_id'])
        if p['revision']!=args['expected_revision']:raise ValueError('工程版本冲突，请重新读取')
        old,vid=storyboard_retime.source_version(p,args['source_revision'])
        q,report=prepare(p,old);dry=args.get('dry_run',True)
        if not dry:
            q['status']='口播局部缩短后已恢复精剪层，待重新混音与导出'
            core.commit_change(p,q,'按同一原音的句首缩短恢复全部精剪层')
        return {**report,'dry_run':dry,'can_apply':True,'revision':p['revision'] if dry else q['revision'],
                'source_version_id':vid,'next':'重新 production_prepare，再预览剪点和完整导出。'}
