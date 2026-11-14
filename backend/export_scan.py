"""Full-duration low-resolution diagnostics, never a semantic viewing claim."""
from __future__ import annotations
import json, subprocess
from collections import deque
import numpy as np
from . import core, media, production as pr, delivery

VERSION=1
SCOPE='逐帧解码后缩至 96×54 检测闪帧、异常突变、长静止和近黑段；候选不是错误定论，不检查内容正确性或声音，不代替目视审片。'

def detect(frames,fps,expected_cuts=()):
    history=deque(maxlen=3);issues=[];count=0;still_start=None;dark_start=None;anchor=None;last_jump=-1000
    def add(kind,a,b,detail):
        issues.append({'kind':kind,'start':round(a/fps,4),'end':round(b/fps,4),'detail':detail,'status':'candidate'})
    for fi,gray in enumerate(frames):
        count=fi+1;g=gray.astype(np.float32)
        dark=float(np.mean(g<20))>=.995
        if dark and dark_start is None:dark_start=fi
        if not dark and dark_start is not None:
            if fi-dark_start>=fps*.4 and dark_start>=fps*.5:add('dark',dark_start,fi,'画面接近全黑，请核对是否为有意留黑')
            dark_start=None
        if history:
            delta=float(np.mean(abs(g-history[-1])))
            if delta<.45 and (anchor is None or float(np.mean(abs(g-anchor)))<2):
                if still_start is None:still_start=fi-1;anchor=history[-1]
            else:
                if still_start is not None and fi-still_start>=6*fps:add('still',still_start,fi,'连续静止超过 6 秒，静态示意和试听画面可能正常')
                still_start=None;anchor=None
            if delta>28 and fi-last_jump>fps*.3 and not any(abs(fi-c)<=2 for c in expected_cuts):
                add('jump',fi,fi+1,'非已知镜头边界的大幅画面突变，需查看前后帧');last_jump=fi
        if len(history)>=2:
            a,b=history[-2],history[-1]
            ab=float(np.mean(abs(a-b)));bc=float(np.mean(abs(b-g)));ac=float(np.mean(abs(a-g)))
            if min(ab,bc)>18 and ac<min(ab,bc)*.3:
                add('flash',fi-1,fi,'单帧突变后恢复，可能是闪帧或闪光效果')
        history.append(g)
    if still_start is not None and count-still_start>=6*fps:add('still',still_start,count,'连续静止超过 6 秒，需按镜头用途复核')
    # Edge fades/black tails are intentionally not considered failed shots.
    return {'frames_scanned':count,'candidates':sorted(issues,key=lambda r:(r['start'],r['kind']))}

def path(pid,eid):
    if not isinstance(eid,str) or not eid.isalnum() or len(eid)>64:raise ValueError('导出编号无效')
    return core.project_dir(pid)/'export_scans'/(eid+'.json')

def scan(pid,eid,task):
    p=core.get_project(pid);e=delivery.entry(p,eid);before=pr.stamp(e['path']);digest=pr.sha(e['path'])
    if e.get('sha256') and digest!=e['sha256']:raise ValueError('实际导出已变化，请重新导出后检查')
    info=media.probe(e['path']);fps=info['fps']
    if not 1<=fps<=120:raise ValueError('导出帧率不适合此检查')
    cuts=[]
    if e['revision']==p['revision']:
        pos=0
        for s in p['scenes']:
            pos+=s['frames']/p['fps'];cuts.append(round((pos-e.get('start',0))*fps))
    log=path(pid,eid).with_suffix('.log');log.parent.mkdir(parents=True,exist_ok=True)
    with log.open('wb') as err:
        proc=subprocess.Popen(['ffmpeg','-v','error','-xerror','-threads','2','-i',e['path'],'-map','0:v:0','-an','-vf','scale=96:54','-pix_fmt','gray','-fps_mode','passthrough','-f','rawvideo','-'],stdout=subprocess.PIPE,stderr=err,creationflags=media.FLAGS)
        task.process=proc
        def frames():
            fi=0
            while True:
                task.check();raw=proc.stdout.read(96*54)
                if not raw:break
                if len(raw)!=96*54:raise ValueError('导出检查遇到不完整帧')
                if fi%120==0:task.update(min(95,fi/(info['duration']*fps)*95),'扫描实际导出画面')
                fi+=1;yield np.frombuffer(raw,np.uint8).reshape(54,96)
        try:
            result=detect(frames(),fps,cuts);code=proc.wait();task.check()
            if code:raise ValueError('实际导出不能完整解码')
        finally:
            if proc.poll() is None:proc.kill();proc.wait()
            proc.stdout.close()
            if task.process is proc:task.process=None
    expected=round(info['duration']*fps)
    if abs(result['frames_scanned']-expected)>1:raise ValueError('扫描帧数与实际导出时长不符')
    if pr.stamp(e['path'])!=before or pr.sha(e['path'])!=digest:raise ValueError('扫描期间导出文件变化，结果未保存')
    result.update(version=VERSION,export_id=eid,export_revision=e['revision'],stamp=before,sha256=digest,fps=fps,scope=SCOPE,created=core.now())
    core.write_json(path(pid,eid),result)
    return {'export_id':eid,'frames_scanned':result['frames_scanned'],'candidates':len(result['candidates']),'scope':SCOPE,'next':'export_scan_read 分页查看；inspect_frame 提取相应时刻，确认问题后 review_update 登记。'}

def read(args):
    p=core.get_project(args['project_id']);e=delivery.entry(p,args['export_id']);file=path(p['id'],e['id'])
    if not file.is_file():return {'available':False,'scope':SCOPE}
    r=json.loads(file.read_text('utf8'));valid=r.get('version')==VERSION and pr.stamp(e['path'])==r['stamp'] and pr.sha(e['path'])==r['sha256']
    rows=r.pop('candidates');offset=args.get('offset',0);end=offset+args.get('limit',30)
    return {**r,'available':True,'file_current':valid,'project_current':p['revision']==e['revision'],'total':len(rows),'items':rows[offset:end] if valid else [],'next_offset':end if valid and end<len(rows) else None}
