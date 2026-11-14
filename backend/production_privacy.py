"""Post-stabilization redactions bound to a verified rendered scene.

Explicit rectangles/keyframes, no claimed automatic tracking. Source-coordinate
legacy mosaics cannot be silently reused in processed output coordinates.
"""
from __future__ import annotations
import copy,json,math
from pathlib import Path
import cv2
from . import production as pr

def binding(m,s):
    from .production_render import sources
    b=sources(m)[s.get('base_group',s['index'])];a=m['assets'][s['asset']];lut=a.get('lut') or m.get('lut')
    return pr.digest({'asset':a,'source':pr.stamp(a['path']),'lut_sha':pr.sha(lut) if lut else None,
        'source_in':b['source_in'],'base_frames':b['end_frame']-b['start_frame'],'offset':s.get('base_start_frame',0),
        'frames':s['end_frame']-s['start_frame'],'crop':s.get('crop'),'fit':s.get('fit','stretch'),
        'renderer':pr.sha(Path(__file__).with_name('production_render.py'))})

def rect(v):
    if not isinstance(v,list) or len(v)!=4:raise ValueError('遮挡 rect 需要 [x,y,w,h] 四个画幅比例')
    for n in v:pr.number(n,0,1,'遮挡坐标')
    if v[2]<.005 or v[3]<.005 or v[0]+v[2]>1.000001 or v[1]+v[3]>1.000001:raise ValueError('遮挡矩形过小或超出画面')

def regions(rows,n):
    if not isinstance(rows,list) or len(rows)>8:raise ValueError('每个镜头最多 8 组遮挡')
    for r in rows:
        if not isinstance(r,dict) or set(r)-{'rect','keyframes','mode','margin','block'}:raise ValueError('遮挡字段无效')
        if r.get('mode','solid') not in ('solid','pixelate'):raise ValueError('遮挡方式应为 solid 或 pixelate')
        pr.integer(r.get('margin',12),0,100,'遮挡余量像素');pr.integer(r.get('block',32),24,128,'马赛克块尺寸')
        if ('rect' in r)==('keyframes' in r):raise ValueError('请选择固定 rect 或 keyframes')
        if 'rect' in r:rect(r['rect'])
        else:
            keys=r['keyframes']
            if not isinstance(keys,list) or not 2<=len(keys)<=500:raise ValueError('关键帧需要 2–500 项')
            previous=-1
            for k in keys:
                if not isinstance(k,dict) or set(k)!={'frame','rect'}:raise ValueError('关键帧只接受 frame 和 rect')
                pr.integer(k['frame'],0,n-1,'遮挡关键帧');rect(k['rect'])
                if k['frame']<=previous:raise ValueError('遮挡关键帧需要严格递增')
                previous=k['frame']
            if keys[0]['frame']!=0 or keys[-1]['frame']!=n-1:raise ValueError('遮挡关键帧必须覆盖镜头首帧和末帧')
    return rows

def validate(m,s):
    data=s.get('redactions')
    if not data:return
    if not isinstance(data,dict) or set(data)!={'regions','binding','reference_export_id'}:raise ValueError('遮挡缺少实际预览依据')
    regions(data['regions'],s['end_frame']-s['start_frame'])
    if data['binding']!=binding(m,s):raise ValueError('遮挡参考画面已变化：请先移除遮挡、生成新预览，再重新框选；不能沿用旧坐标')

def from_reference(p,m,s,value):
    if value==[]:return None
    if not isinstance(value,dict) or set(value)!={'reference_export_id','regions'}:raise ValueError('遮挡须提供 reference_export_id 和 regions；[] 删除')
    rows=regions(value['regions'],s['end_frame']-s['start_frame'])
    if not rows:return None
    e=next((e for e in p['exports'] if e['id']==value['reference_export_id']),None)
    if not e or e.get('engine')!=pr.ENGINE:raise ValueError('请使用本工程实际精剪预览作为遮挡依据')
    file=Path(e['path']);snapshot=file.parent/'production.json'
    if not file.is_file() or not snapshot.is_file() or pr.sha(file)!=e.get('sha256'):raise ValueError('参考预览缺失或已变化')
    if e.get('start',0)>s['start']+.0001 or e.get('start',0)+e['duration']<s['end']-.0001:raise ValueError('参考预览必须覆盖整个遮挡镜头')
    ref=json.loads(snapshot.read_text('utf8'))
    if pr.dependency_check(ref):raise ValueError('参考预览来源已变化，请重新生成预览')
    old=next((x for x in ref['scenes'] if x.get('scene_id')==s['scene_id']),None)
    quality=json.loads(Path(e['quality']).read_text('utf8'))
    record=next((r for r in quality['records'] if old and r['scene']==old['index']),{})
    if not old or record.get('privacy_binding')!=binding(m,s):raise ValueError('参考预览的素材、选段、调色或增稳与当前镜头不一致，请重新预览')
    return {'regions':copy.deepcopy(rows),'binding':binding(m,s),'reference_export_id':e['id']}

def at(r,fi):
    if 'rect' in r:return r['rect']
    keys=r['keyframes']
    if fi<=keys[0]['frame']:return keys[0]['rect']
    for left,right in zip(keys,keys[1:]):
        if fi<=right['frame']:
            t=(fi-left['frame'])/(right['frame']-left['frame'])
            return [a+(b-a)*t for a,b in zip(left['rect'],right['rect'])]
    return keys[-1]['rect']

def apply(im,data,fi):
    if not data:return im
    h,w=im.shape[:2]
    for r in data['regions']:
        x,y,rw,rh=at(r,fi);pad=r.get('margin',12)
        x0=max(0,math.floor(x*w)-pad);y0=max(0,math.floor(y*h)-pad)
        x1=min(w,math.ceil((x+rw)*w)+pad);y1=min(h,math.ceil((y+rh)*h)+pad)
        if r.get('mode','solid')=='solid':im[y0:y1,x0:x1]=[18,25,35]
        else:
            roi=im[y0:y1,x0:x1];block=r.get('block',32)
            small=cv2.resize(roi,(max(1,roi.shape[1]//block),max(1,roi.shape[0]//block)),interpolation=cv2.INTER_AREA)
            im[y0:y1,x0:x1]=cv2.resize(small,(roi.shape[1],roi.shape[0]),interpolation=cv2.INTER_NEAREST)
    return im
