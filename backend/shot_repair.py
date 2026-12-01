"""Replace a bounded picture interval without moving narration or music."""
import copy
from pathlib import Path
from . import core,media,editorial,production,sound_design as sound

def prepare(p,args):
    if p.get('production'):raise ValueError('先 production_release 返回编辑，再更换原片画面')
    index=next((i for i,s in enumerate(p['scenes']) if s['id']==args['scene_id']),None)
    if index is None:raise ValueError('镜头不存在')
    original=p['scenes'][index]
    if original.get('locked') or original.get('mosaic') or original.get('redactions') or original['id'] in p.get('visual_protection',{}):raise ValueError('不能更换受保护或带隐私遮挡的镜头')
    start,end=args['start_frame'],args['end_frame'];total=original['frames'];fps=p['fps']
    if not 0<=start<end<=total:raise ValueError('替换范围超出镜头')
    spans=[(0,start,False),(start,end,True),(end,total,False)];spans=[x for x in spans if x[1]>x[0]]
    if any(b-a<6 for a,b,_ in spans):raise ValueError('替换会产生不足 0.2 秒的碎镜头，请调整范围')
    assets={a['id']:a for a in p['assets']};source=assets.get(args['asset_id']);old_asset=assets[original['asset_id']]
    if not source or source.get('excluded') or source['kind'] not in ('video','image','graphic'):raise ValueError('替换需要本工程可用实拍、图片或已保存的示意组件')
    if source['kind']=='graphic':
        from . import generated_graphics
        if source.get('generated_by')!='workbench':raise ValueError('示意替换须使用工作台创建的组件')
        spec=generated_graphics.load(source['path'])
        if spec!=source.get('graphic_spec'):raise ValueError('示意规格与素材记录不一致')
        if args['source_in'] or end-start>spec['frames']:raise ValueError('示意需从零开始且覆盖替换区间')
        if args.get('grade',{}).get('stabilization')!='none':raise ValueError('示意组件须明确关闭增稳')
    if source['kind']=='video':
        from . import shot_candidate
        shot_candidate.require(p,args)
    if source.get('fingerprint') and core.fingerprint(source['path'])!=source['fingerprint']:raise ValueError('替换素材文件已改变')
    grade=args.get('grade')
    if source.get('log_profile') in ('dlog','dlog2','dlog_m') and not Path(source.get('lut') or '').is_file():
        raise ValueError('替换的 Log 素材尚未选择可用的还原 LUT')
    if grade is not None:
        production.grade(grade)
        if grade['profile']!='neutral':raise ValueError('替换画面需要 neutral 与目标素材已选 LUT，不能盲套旧还原方式')
    if source.get('log_profile')!=old_asset.get('log_profile') and grade is None:raise ValueError('替换素材色彩模式不同，不能直接继承旧调色；请明确提供目标 grade 并检查目标 LUT')
    q=copy.deepcopy(p);pieces=[];replacement_id=None
    for a,b,replacing in spans:
        s=copy.deepcopy(original);s['frames']=b-a;s.pop('storyboard_unit',None)
        s['id']=original['id'] if len(spans)==1 else original['id']+'_'+production.digest([a,b,args['asset_id'] if replacing else 'retained'])[:8]
        if replacing:
            s.update(asset_id=source['id'],source_in=args['source_in'],labels=copy.deepcopy(args['labels']),note=args['reason'])
            if grade is not None:
                s.update(finishing_grade=copy.deepcopy(grade),exposure=grade.get('brightness',0)/.2,
                    saturation=grade['saturation'],denoise=grade.get('denoise',False),stabilize=grade['stabilization']!='none')
            s['title']='';replacement_id=s['id']
        else:
            if old_asset['kind']!='image':s['source_in']+=a/fps
            labels=[]
            for label in s.get('labels',[]):
                lo,hi=max(a/fps,label.get('start',0)),min(b/fps,label.get('end',total/fps))
                if hi<=lo:continue
                label.update(start=lo-a/fps,end=hi-a/fps);labels.append(label)
            s['labels']=labels
        pieces.append(s)
    q['scenes'][index:index+1]=pieces;q.pop('audio_scene_basis',None);q.pop('storyboard',None)
    if original['id'] in p.get('finishing_test_titles',{}):raise ValueError('试听镜头须按完整录音单独安排，不能在试听中途替换')
    absolute=sum(s['frames'] for s in p['scenes'][:index])/fps
    if any(absolute<test['end'] and absolute+total/fps>test['start'] for test in p.get('listening',[])):raise ValueError('替换范围涉及试听画面，需保持完整试听单元')
    if p.get('sound_design'):
        if sound.current_design(p) is None:raise ValueError('声音方案已过期，请先恢复已有配乐/音效')
        design=q['sound_design'];position=0
        for s in pieces:
            for cue,old_cue in zip(design.get('cues',[]),p['sound_design'].get('cues',[])):
                if old_cue['scene_id']==original['id'] and position/fps<=old_cue['offset']<(position+s['frames'])/fps:
                    cue.update(scene_id=s['id'],offset=old_cue['offset']-position/fps)
            position+=s['frames']
        design['timeline_signature']=sound.timeline_signature(q);sound.validate_cues(design.get('cues',[]),q)
        if sound.current_design(q) is None:raise ValueError('更换画面后声音设计不能沿用')
    elif p.get('auto_sfx'):raise ValueError('先明确保存声音方案或关闭自动音效，避免切分画面改变声音')
    errors=[x for x in media.validate_plan(q)+editorial.label_issues(q) if x['severity']=='error']
    if errors:raise ValueError('替换后检查失败：'+errors[0]['text'])
    report={'scene_id':original['id'],'replacement_scene_id':replacement_id,'result_scene_ids':[s['id'] for s in pieces],
            'timeline_start':absolute+start/fps,'timeline_end':absolute+end/fps,'frames':end-start,
            'audio_changed':False,'color_handling':'explicit_target_grade' if grade is not None else 'same_profile_inherited',
            'scope':'仅替换所选画面区间与明确提交的标识；口播、字幕、试听与配乐时钟不变，音效保留绝对触发时间。需实际预览确认型号和调色。'}
    return q,report

def replace(args):
    with core.TASK_LOCK,core.LOCK:
        core.ensure_idle(args['project_id']);p=core.get_project(args['project_id'])
        if p['revision']!=args['expected_revision']:raise ValueError('工程版本冲突，请重新读取')
        q,report=prepare(p,args);dry=args.get('dry_run',True)
        if not dry:core.commit_change(p,q,'按明确区间替换对应产品画面')
        return report|{'dry_run':dry,'can_apply':True,'revision':p['revision'] if dry else q['revision']}
