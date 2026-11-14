"""Paginated, source-bound reference evidence for Agents; scanning is local."""
from pathlib import Path
from . import core,media
from .analysis import scan_video,ALGORITHM_VERSION
from .reference import current_profile
from .reference_deep import valid_review

def scan(pid,task):
    p=core.get_project(pid);path=p.get('reference')
    if not path or not Path(path).is_file():raise ValueError('请先选择本地参考视频')
    fp=core.fingerprint(path);result=scan_video(path,core.project_dir(pid)/'reference',task,0,95)
    task.check()
    with core.LOCK:
        q=core.get_project(pid)
        if q.get('reference')!=path or core.fingerprint(path)!=fp:raise ValueError('参考片已变化，本次分析未登记')
        q['reference_scan']=result;core.save_project(q)
    return {'candidate_shots':len(result.get('shots',[])),'decoded_frames':result.get('decoded_frames'),'fingerprint':fp,'model_requests':0,'scope':'逐帧数值扫描；镜头边界是候选，不等于逐帧语义理解'}

def record_observation(pid,time,description,model,run_id,fingerprint):
    with core.LOCK:
        p=core.get_project(pid)
        if not p.get('reference') or core.fingerprint(p['reference'])!=fingerprint:raise ValueError('参考片已变化，未记录旧画面的观察')
        rows=p.setdefault('reference_observations',[])
        rows.append({'id':core.uid(),'seconds':time,'description':str(description)[:2000],'model':model,'run_id':run_id,'fingerprint':fingerprint,'created':core.now(),'scope':'单个实际抽帧的视觉模型观察，不代表全片审阅或声音判断'})
        p['reference_observations']=rows[-2000:];core.save_project(p)

def read(args):
    p=core.get_project(args['project_id']);path=p.get('reference');exists=bool(path and Path(path).is_file());fp=core.fingerprint(path) if exists else None
    profile=current_profile(p) if exists else None;review=p.get('reference_review') if exists and valid_review(p) else None
    scan=p.get('reference_scan') or {}
    if scan.get('fingerprint')!=fp or scan.get('algorithm_version')!=ALGORITHM_VERSION:scan={}
    measured=scan or (profile or {}).get('measured',{})
    base={'project_id':p['id'],'revision':p['revision'],'reference_available':exists,'fingerprint':fp}
    observations=[x for x in p.get('reference_observations',[]) if x.get('fingerprint')==fp] if exists else []
    section=args.get('section','summary')
    if section=='summary':return {**base,'duration':measured.get('duration'),'candidate_shots':len(measured.get('shots',[])),
        'decoded_frames':measured.get('decoded_frames'),'shot_median_seconds':measured.get('shot_median_seconds'),
        'profile':{k:(profile or {}).get(k) for k in ('summary','recommendations','limitations','model','created')},
        'deep_review':{k:review.get(k) for k in ('complete','total_shots','reviewed_shots','visual_frames')} if review else None,
        'single_frame_observations':len(observations),'next_step':'run_job(reference_scan) 进行本地候选镜头扫描；reference_read(shots) 分页，inspect_frame(reference=true,seconds=...) 看实际画面；声音用 sound_read/sound_audition。',
        'scope':'扫描是数值证据；抽帧观察是局部语义证据。没有全片逐帧语义或实际听觉依据时不能声称完成。'}
    if section=='shots':rows=[{'shot_id':i+1,**{k:v for k,v in x.items() if k not in ('path','sheet','frames')}} for i,x in enumerate(measured.get('shots',[]))]
    elif section=='review':rows=(review or {}).get('entries',[])
    elif section=='profile_observations':rows=(profile or {}).get('observations',[])
    else:rows=observations
    offset=args.get('offset',0);end=offset+args.get('limit',10)
    return {**base,'total':len(rows),'items':rows[offset:end],'next_offset':end if end<len(rows) else None}
