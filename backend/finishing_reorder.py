"""Carry finished shots with unchanged speech after an explicit take reorder.

Audio must already have been recompiled by narration_compile. This operation
does not choose a sentence order, alter audio, or assert editorial correctness.
"""
import copy
from . import core,narration,production,production_build,sound_design as sound
from .storyboard_retime import source_version

EPS=1/narration.SR+1e-8

def same(a,b):return abs(a-b)<=EPS

def blocks(p):
    """Speech plus its quiet gap, and individual recordings, partition the clock."""
    mapping=p['voice_compilation']['mapping'];duration=p['voice_duration'];rows=[]
    if not mapping or not same(mapping[0]['start'],0):raise ValueError('口播必须从零开始')
    tests=p.get('listening',[]);used=set()
    for index,take in enumerate(mapping):
        end=mapping[index+1]['start'] if index+1<len(mapping) else duration
        if take['end']>end+EPS or take['end']<=take['start']:raise ValueError('口播时间映射重叠或无效')
        owned=[(i,t) for i,t in enumerate(tests) if take['start']<=t['start']<end-EPS]
        owned.sort(key=lambda x:x[1]['start']);cursor=take['start']
        for number,(i,test) in enumerate(owned):
            if test['start']<take['end']-EPS or test['start']<cursor-EPS or test['end']>end+EPS:
                raise ValueError('试听与口播或相邻选段重叠')
            if test['start']>cursor+EPS:rows.append({'key':(take['take_id'],'gap',number),'start':cursor,'end':test['start']})
            rows.append({'key':(take['take_id'],'test',number),'start':test['start'],'end':test['end'],
                         'test':{k:v for k,v in test.items() if k not in ('start','end')}})
            cursor=test['end'];used.add(i)
        if end>cursor+EPS:rows.append({'key':(take['take_id'],'tail',0),'start':cursor,'end':end})
    if len(used)!=len(tests):raise ValueError('存在无法归属选段的试听')
    return rows

def partitions(old,new):
    a,b=blocks(old),blocks(new);left={x['key']:x for x in a}
    if len(left)!=len(a) or set(left)!={x['key'] for x in b}:raise ValueError('试听插入关系或静音区间改变，不能按纯改序恢复')
    fps=old['fps'];result=[]
    for item in b:
        previous=left[item['key']]
        if item.get('test')!=previous.get('test'):raise ValueError('试听音源、增益、产品或时长发生变化')
        lo,hi=round(previous['start']*fps),round(previous['end']*fps)
        start,end=round(item['start']*fps),round(item['end']*fps)
        if min(hi-lo,end-start)<1 or abs((hi-lo)-(end-start))>1:raise ValueError('改序之外存在时长变化，不能沿用画面')
        if item.get('test') and (hi-lo!=end-start or hi-lo!=300):raise ValueError('试听必须完整保持 10 秒')
        row={'old_start':lo,'old_end':hi,'new_start':start,'new_end':end,'take_id':item['key'][0]}
        # Coalesce only exactly contiguous source/output blocks. This avoids
        # manufacturing cuts or restarting labels at every spoken sentence.
        if result and result[-1]['old_end']==lo and result[-1]['new_end']==start and result[-1]['new_start']-result[-1]['old_start']==start-lo and hi-lo==end-start:
            result[-1].update(old_end=hi,new_end=end)
        else:result.append(row)
    return result

def prepare(current,old):
    if current.get('scenes') or current.get('production'):raise ValueError('重新编译口播后且新时间线为空时使用；不覆盖已有画面')
    if not old.get('scenes') or old.get('audio_mode')!='narration':raise ValueError('历史版本需要实际画面与独立口播')
    for key in ('audio_mode','music','music_db','sfx_db','auto_sfx','caption_size','editing_profile','width','height','fps'):
        if current.get(key)!=old.get(key):raise ValueError('声音、显示或帧率设置改变，不能按纯改序恢复')
    if old['fps']!=30:raise ValueError('当前精剪恢复仅支持 30fps')
    if old.get('visual_protection') or any(s.get('locked') or s.get('mosaic') or s.get('redactions') for s in old['scenes']):
        raise ValueError('包含人工保护、锁定或隐私遮挡；需单独安排，不能自动迁移')
    a,b=old.get('voice_compilation') or {},current.get('voice_compilation') or {}
    if not a.get('mapping') or not b.get('mapping') or a.get('id')==b.get('id') or a.get('source_fingerprint')!=b.get('source_fingerprint'):
        raise ValueError('需要同一原音的两次真实口播编译')
    if old.get('timing_estimated') or current.get('timing_estimated') or narration.compilation_issues(old) or narration.compilation_issues(current):
        raise ValueError('新旧口播或来源过期，不能使用估算时钟')
    left={t['take_id']:t for t in a['mapping']};right={t['take_id']:t for t in b['mapping']}
    if set(left)!=set(right) or len(left)!=len(a['mapping']) or len(right)!=len(b['mapping']):raise ValueError('选段新增、删除或编号重复')
    if list(left)==list(right):raise ValueError('选段顺序没有改变')
    for tid,x in left.items():
        y=right[tid]
        if any(not same(x[k],y[k]) for k in ('source_start','source_end','gap_after')) or any(x.get(k)!=y.get(k) for k in ('sentence_id','speed','text','source_review_id','intentional_repeat')):
            raise ValueError('仅支持改序；剪点、字幕覆盖或选段身份同时变化：'+tid)
    ranges=partitions(old,current);fps=old['fps']
    if sum(s['frames'] for s in old['scenes'])!=a['total_frames'] or ranges[-1]['new_end']!=b['total_frames']:raise ValueError('画面与口播总帧数不一致')
    assets={x['id']:x for x in current['assets']};previous_assets={x['id']:x for x in old['assets']}
    for scene in old['scenes']:
        aid=scene['asset_id'];x=previous_assets.get(aid);y=assets.get(aid)
        if not x or not y or y.get('excluded') or any(x.get(k)!=y.get(k) for k in ('path','lut','log_profile','fingerprint')):raise ValueError('素材身份、LUT或排除状态改变')
        if y.get('fingerprint') and core.fingerprint(y['path'])!=y['fingerprint']:raise ValueError('原画面文件已改变')
    original=copy.deepcopy(old['scenes']);titles=copy.deepcopy(old.get('finishing_test_titles',{}));state=old.get('production')
    if state:
        if state.get('origin')!='workbench' or not production.status(old,True).get('ready'):raise ValueError('历史精剪不是有效的工作台计划')
        targets={s['scene_id']:s for s in state['plan']['scenes']}
        for scene in original:
            target=targets[scene['id']]
            if target.get('redactions'):raise ValueError('精剪隐私遮挡不能自动迁移')
            g=copy.deepcopy(state['plan']['assets'][target['asset']]['grade'])
            scene.update(finishing_grade=g,exposure=g.get('brightness',0)/.2,saturation=g['saturation'],denoise=g.get('denoise',False),stabilize=g['stabilization']!='none')
            scene['labels']=copy.deepcopy(target.get('editorial_labels',scene.get('labels',[])))
            if target['kind']=='listening':titles[scene['id']]=target['title']
    indexed=[];cursor=0
    for scene in original:
        indexed.append((cursor,cursor+scene['frames'],scene));cursor+=scene['frames']
    q=copy.deepcopy(current);q['scenes']=[];q['finishing_test_titles']={};pieces=[];adjustments=[]
    for block in ranges:
        lo,hi=block['old_start'],block['old_end'];position=block['new_start'];batch=[]
        for start,end,scene in indexed:
            x,y=max(start,lo),min(end,hi)
            if y<=x:continue
            s=copy.deepcopy(scene);s['frames']=y-x;s.pop('storyboard_unit',None)
            if (x,y)!=(start,end) and s['frames']<6 and scene['frames']>=6:raise ValueError('改序将产生不足 0.2 秒的新碎镜头，需先调整该镜头：'+scene['id'])
            if (x,y)!=(start,end):s['id']=scene['id']+'_'+production.digest([x,y])[:8]
            if assets[s['asset_id']]['kind']!='image':s['source_in']+=(x-start)/fps
            labels=[]
            for label in s.get('labels',[]):
                la,lb=label.get('start',0),label.get('end',(end-start)/fps)
                if lb<=(x-start)/fps+EPS or la>=(y-start)/fps-EPS:continue
                if la<(x-start)/fps-1/fps or lb>(y-start)/fps+1/fps:
                    raise ValueError('改序切口会截断标识：'+scene['id']+'；先独立调整标识，不静默丢弃')
                label.update(start=max(0,la-(x-start)/fps),end=min(s['frames']/fps,lb-(x-start)/fps))
                if label['end']<=label['start']:raise ValueError('改序会丢失标识')
                labels.append(label)
            s['labels']=labels
            piece={'old_scene_id':scene['id'],'scene_id':s['id'],'old_start':x,'old_end':y,'new_start':position,'new_end':position+s['frames']}
            if scene['id'] in titles:q['finishing_test_titles'][s['id']]=titles[scene['id']]
            pieces.append(piece);batch.append(s);position+=s['frames']
        delta=block['new_end']-position
        if delta:
            if abs(delta)>1 or not batch or batch[-1]['frames']+delta<1:raise ValueError('无法在静音尾隙吸收帧取整差异')
            boundary=block['new_end']/fps;prior=next((t for t in right.values() if t['end']<=boundary+EPS and boundary-t['end']<.2),None)
            if not prior or boundary-prior['end']<abs(delta)/fps-EPS:raise ValueError('帧取整差异会影响讲话或试听边界')
            tail=batch[-1];tail['frames']+=delta;pieces[-1]['new_end']+=delta
            for label in tail.get('labels',[]):
                if label['end']>tail['frames']/fps:raise ValueError('静音尾隙调整会截断标识')
            adjustments.append({'scene_id':tail['id'],'frames':delta,'scope':'仅画面尾帧取整，原生音轨不变'})
        q['scenes'].extend(batch)
    if len({s['id'] for s in q['scenes']})!=len(q['scenes']):raise ValueError('恢复镜头编号不唯一')
    if sum(len(s.get('labels',[])) for s in q['scenes'])!=sum(len(s.get('labels',[])) for s in original):raise ValueError('标识未能完整且唯一地随镜头恢复')
    # Preserve already corrected captions using the exact audio clock. Do not
    # regenerate display text from old ASR or round words to video frames.
    q['captions']=[]
    for cap in old['captions']:
        owner=[t for t in left.values() if cap['start']>=t['start']-EPS and cap['end']<=t['end']+EPS]
        if len(owner)!=1:raise ValueError('字幕跨选段或归属不明，先分开字幕再改序')
        t=owner[0];shift=right[t['take_id']]['start']-t['start'];c=copy.deepcopy(cap)
        for row in [c,*c.get('words',[])]:row.update(start=row['start']+shift,end=row['end']+shift)
        q['captions'].append(c)
    q['captions'].sort(key=lambda c:c['start'])
    if old.get('caption_suppression'):raise ValueError('存在手动字幕隐藏区间，需另行迁移')
    q['caption_suppression']=[]
    for s,piece in zip(q['scenes'],pieces):
        s['subtitle']=''.join(c['text'] for c in q['captions'] if c['start']<piece['new_end']/fps and c['end']>piece['new_start']/fps)
    if old.get('suspended_sound_design'):raise ValueError('旧声音方案尚未恢复')
    design=copy.deepcopy(old.get('sound_design'))
    if design:
        if sound.current_design(old) is None:raise ValueError('旧声音方案已过期')
        starts={s['id']:start/fps for start,_,s in indexed}
        for cue in design.get('cues',[]):
            at=starts[cue['scene_id']]+cue['offset'];match=[p for p in pieces if p['old_scene_id']==cue['scene_id'] and p['old_start']/fps-EPS<=at<p['old_end']/fps-EPS]
            if len(match)!=1:raise ValueError('音效触发点无法唯一迁移')
            piece=match[0];length=cue['seconds'] if cue['type']=='asset' else len(sound.synth_effect(cue['type']))/sound.SR
            block=next(r for r in ranges if r['old_start']<=piece['old_start']<r['old_end'])
            if at+length>block['old_end']/fps+EPS:raise ValueError('音效尾音跨改序切口，需单独安排')
            cue.update(scene_id=piece['scene_id'],offset=at-piece['old_start']/fps)
        # BGM stays continuous on the output clock; never shuffle the music
        # waveform by narration order. Existing silence/ducking is remixed.
        for m in design.get('music',{}).get('segments',[]):
            if m['end']>current['voice_duration']:
                if not same(m['end'],old['voice_duration']):raise ValueError('配乐超出新时间线，需重新安排')
                m['end']=current['voice_duration']
                if m['start']>=m['end']:raise ValueError('末段配乐将消失')
        q.pop('audio_scene_basis',None);q['sound_design']=design
        design['timeline_signature']=sound.timeline_signature(q);design['listening_signature']=sound._h(q.get('listening',[]))
        sound.validate_cues(design.get('cues',[]),q)
        if sound.current_design(q) is None:raise ValueError('声音来源不能重新核验')
    for key in ('storyboard','sound_design_draft','suspended_sound_design'):q.pop(key,None)
    check=production_build.preflight(q)
    if not check['can_prepare']:raise ValueError('恢复后预检失败：'+'；'.join(x['text'] for x in check['issues'] if x['severity']=='error'))
    report={'source_revision':old['revision'],'ranges':ranges,'pieces':pieces,'frame_adjustments':adjustments,
            'scenes':len(q['scenes']),'captions':len(q['captions']),'listening':len(q.get('listening',[])),
            'labels':sum(len(s.get('labels',[])) for s in q['scenes']),'sound_cues':len((design or {}).get('cues',[])),
            'scope':'仅沿用同一原音的实际精剪层；BGM保持连续原时钟，音效随镜头，试听重新避让。迁移不证明原镜头、标识语义或听感正确。'}
    q['finishing_reorder']=report
    return q,report

def reorder(args):
    with core.TASK_LOCK,core.LOCK:
        core.ensure_idle(args['project_id']);p=core.get_project(args['project_id'])
        if p['revision']!=args['expected_revision']:raise ValueError('工程版本冲突，请重新读取')
        old,vid=source_version(p,args['source_revision']);q,report=prepare(p,old);dry=args.get('dry_run',True)
        if not dry:
            q['status']='已随口播改序恢复精剪层，待复查并重新混音导出'
            core.commit_change(p,q,'同一原音改序后恢复实际精剪层')
        return {k:v for k,v in report.items() if k not in ('pieces','ranges')}|{'dry_run':dry,'can_apply':True,
            'revision':p['revision'] if dry else q['revision'],'source_version_id':vid,'range_count':len(report['ranges']),
            'next':'检查改序处字幕和镜头语义，用 captions_refine 修正显示文字，再 production_prepare/preview/render。'}
