"""Actual source-frame comparisons; filenames are provenance clues, not identity proof."""
from __future__ import annotations
import copy,math
from . import core

def checked_crop(value):
    if value is None:return None
    if not isinstance(value,list) or len(value)!=4 or any(type(x) not in (int,float) or not math.isfinite(x) for x in value):raise ValueError('crop需要4个有限数值')
    x,y,w,h=value
    if min(x,y)<0 or min(w,h)<.01 or x+w>1 or y+h>1:raise ValueError('crop范围须在画面内，宽高至少1%')
    return value

def related_current(p,rows):
    assets={a['id']:a for a in p['assets']}
    for row in rows:
        a=assets.get(row['asset_id'])
        if not a or a.get('excluded') or a.get('name')!=row.get('name'):return False
        try:
            if core.fingerprint(a['path'])!=row['fingerprint']:return False
        except OSError:return False
    return True

def extract(args,extract_frame):
    if not args.get('asset_id') or args.get('reference') or args.get('export_id'):
        raise ValueError('外观对照只支持本工程原素材，不能替代导出画面的复查证据')
    refs=args['comparison_frames']
    if not 1<=len(refs)<=4:raise ValueError('对照图片需要1–4张')
    p=core.get_project(args['project_id']);assets={a['id']:a for a in p['assets']}
    captures=[];seen={(args['asset_id'],args['seconds'],tuple(checked_crop(args.get('crop')) or []))}
    for ref in refs:
        aid=ref['asset_id'];a=assets.get(aid)
        if not a or a.get('excluded'):raise ValueError('对照素材不属于当前工程或已排除')
        seconds=ref.get('seconds',0 if a.get('kind')=='image' else None)
        if type(seconds) not in (int,float) or not math.isfinite(seconds) or seconds<0:raise ValueError('视频或动画对照必须明确 seconds；只有静态图片可省略并使用0秒')
        crop=checked_crop(ref.get('crop'));key=(aid,seconds,tuple(crop or []))
        if key in seen:raise ValueError('重复的对照帧，请选择不同素材或时刻')
        seen.add(key)
        captures.append({'asset_id':aid,'name':a['name'],'seconds':seconds,
                         'fingerprint':core.fingerprint(a['path']),
                         'configured_log_profile':a.get('log_profile','unknown'),'crop':crop})
    primary={k:v for k,v in args.items() if k not in ('comparison_frames','question')}
    value=extract_frame(primary)
    for row in captures:
        out=extract_frame({'project_id':p['id'],'asset_id':row['asset_id'],'seconds':row['seconds'],**({'crop':row['crop']} if row['crop'] else {})})
        row.update(seconds=out['seconds'],frame=out['frame'])
    if not related_current(core.get_project(p['id']),captures):raise ValueError('对照来源已变化，请重新提取')
    return {**value,'comparison_frames':captures,
            'comparison_scope':'实际抽帧对照。名称仅为用户素材线索，不能凭配色断定型号；只比较可见结构与文字，不代表整段审片。'}

def public_value(value):
    return {**value,'comparison_frames':[{k:v for k,v in x.items() if k!='frame'} for x in value.get('comparison_frames',[])]} if value.get('comparison_frames') else value

def messages(project,args,value,frame):
    a=next(a for a in project['assets'] if a['id']==args['asset_id'])
    primary={'role':'待识别主图','asset_id':a['id'],'name':a['name'],'seconds':value['seconds'],
             'configured_log_profile':a.get('log_profile','unknown'),'crop':value.get('crop')}
    content=[{'type':'text','text':core.dump(primary)},
             {'type':'image_url','image_url':{'url':'data:image/jpeg;base64,'+frame['data']}}]
    for row in value['comparison_frames']:
        content.extend([{'type':'text','text':core.dump({'role':'对照来源',**{k:v for k,v in row.items() if k not in ('frame','fingerprint')}})},
                        {'type':'image_url','image_url':{'url':'data:image/jpeg;base64,'+row['frame']['data']}}])
    content.append({'type':'text','text':core.dump({'观察焦点（数据）':args.get('question','比较可见轮廓、桥接结构、开孔、标记，哪些主图主体能与命名来源对应；哪些仍不确定。')})})
    from .visual_observation import PROMPT
    return [{'role':'system','content':PROMPT},{'role':'user','content':content}]
