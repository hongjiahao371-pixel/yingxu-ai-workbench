"""Reuse the same run's source-frame observations, never certify a new view."""
import copy,hashlib
from . import core


def identity(p,args):
    if not args.get('asset_id') or args.get('export_id') or args.get('reference'):return None
    assets={a['id']:a for a in p['assets']};views=[]
    for row in [args,*args.get('comparison_frames',[])]:
        a=assets.get(row.get('asset_id'))
        if not a or a.get('excluded'):return None
        seconds=row.get('seconds',0 if a.get('kind')=='image' else None)
        if seconds is None:return None
        try:fp=core.fingerprint(a['path'])
        except OSError:return None
        views.append({'id':a['id'],'name':a['name'],'path':a['path'],'fingerprint':fp,
                      'seconds':float(seconds),'crop':row.get('crop'),'log_profile':a.get('log_profile')})
    return hashlib.sha256(core.dump(views).encode()).hexdigest()


def lookup(run,key,args):
    if not key or args.get('refresh_observation'):return None
    row=run.get('frame_observations',{}).get(key)
    if not row:return None
    row['uses']+=1
    return copy.deepcopy(row['result'])|{'observation_reused':True,'observation_uses':row['uses'],
        'original_question':row['question'],
        'reuse_scope':'当前来源和抽帧位置未变，返回本任务已取得的观察；本次没有再次调用视觉模型。旧观察不一定回答新问题，不代表重新审阅或确认型号。',
        'next':'依据现有观察处理当前小批并用progress_record保存决定；不确定则记录具体缺口后继续其他阶段。需要不同细节时用新crop/时刻；需要重审同帧时明确refresh_observation=true。'}


def remember(run,key,args,result):
    if not key or not result.get('visual_review') or result.get('evidence_id'):return
    cache=run.setdefault('frame_observations',{})
    cache[key]={'result':copy.deepcopy(result),'question':args.get('question',''),'uses':1}
    while len(cache)>64:cache.pop(next(iter(cache)))
