"""Measured frame evidence for picture review. Decodes once, retains no video."""
from __future__ import annotations

from array import array
import re
import subprocess
import threading

import cv2
import numpy as np

from . import media


def _shift(a, b):
    """Robust global translation. Require distributed points, not a moving hand."""
    h,w=a.shape
    pts=cv2.goodFeaturesToTrack(a,64,.018,max(5,int(min(h,w)*.08)),blockSize=5)
    if pts is None or len(pts)<10:
        return 0.,0.,0.
    moved,ok,err=cv2.calcOpticalFlowPyrLK(a,b,pts,None,winSize=(15,15),maxLevel=2,
                                          criteria=(cv2.TERM_CRITERIA_COUNT|cv2.TERM_CRITERIA_EPS,10,.04))
    valid=(ok.ravel()!=0)&(err.ravel()<13)
    if valid.sum()<9:
        return 0.,0.,0.
    src=pts.reshape(-1,2)[valid]
    delta=moved.reshape(-1,2)[valid]-src
    center=np.median(delta,axis=0)
    close=np.sum((delta-center)**2,axis=1)<.85**2
    ratio=float(close.sum())/len(pts)
    if ratio<.45 or close.sum()<8:
        return 0.,0.,0.
    span=np.ptp(src[close],axis=0)
    if span[0]<w*.35 or span[1]<h*.28:
        return 0.,0.,0.
    dx,dy=np.median(delta[close],axis=0)
    return float(dx),float(dy),ratio


def _scale_jump(a,b,diff):
    """Validate an abrupt punch-in against the *same* viewpoint after alignment."""
    pts=cv2.goodFeaturesToTrack(a,120,.01,6)
    if pts is None or len(pts)<14:
        return 0.
    moved,ok,err=cv2.calcOpticalFlowPyrLK(a,b,pts,None)
    valid=(ok[:,0]!=0)&(err[:,0]<28)
    if valid.sum()<12:
        return 0.
    matrix,mask=cv2.estimateAffinePartial2D(pts[valid],moved[valid],ransacReprojThreshold=2.)
    if matrix is None or mask.sum()<.57*len(pts):
        return 0.
    change=float(np.hypot(*matrix[0,:2]))-1
    if abs(change)<.035:
        return 0.
    warped=cv2.warpAffine(a,matrix,(a.shape[1],a.shape[0]),borderMode=cv2.BORDER_REPLICATE)
    if cv2.mean(cv2.absdiff(warped,b))[0]>.5*diff:
        return 0.
    return change


def _clarity(gray):
    # Use the most textured tiles, so a blank background is not a focus loss.
    # Ratio of high frequencies to mid-band edge contrast is exposure tolerant.
    near=cv2.absdiff(gray,cv2.GaussianBlur(gray,(3,3),.85))
    far=cv2.absdiff(gray,cv2.GaussianBlur(gray,(9,9),1.8))
    fine=cv2.resize(near.astype('f'),(6,4),interpolation=cv2.INTER_AREA).ravel()
    coarse=cv2.resize(far.astype('f'),(6,4),interpolation=cv2.INTER_AREA).ravel()
    idx=np.argpartition(coarse,-6)[-6:]
    return float(np.median(fine[idx]/np.maximum(coarse[idx],.2))),float(coarse[idx].mean())


def describe(frames,task=None,estimate=0):
    """ROI excludes most burned-in subtitles, edge mattes and channel bugs."""
    prev=older=None
    values=array('f')
    last_percent=-1
    for i,frame in enumerate(frames):
        if task is not None:
            task.check()
            percent=min(91,int(90*i/max(1,estimate)))
            if percent>=last_percent+3:
                task.update(percent,'正在检查运动与清晰度 · 已解码 '+str(i)+' 帧')
                last_percent=percent
        h,w=frame.shape
        cur=frame[round(h*.055):round(h*.806),round(w*.045):round(w*.955)]
        clarity,energy=_clarity(cur)
        if prev is None:
            diff=active=back=dx=dy=conf=0.
        else:
            change=cv2.absdiff(cur,prev)
            diff=cv2.mean(change)[0]
            cells=cv2.resize(change.astype('f'),(8,6),interpolation=cv2.INTER_AREA).ravel()
            active=float(np.partition(cells,-4)[-4:].mean())
            back=cv2.mean(cv2.absdiff(older,cur))[0] if older is not None else 0.
            dx,dy,conf=_shift(prev,cur) if .18<diff<34 and energy>.65 else (0.,0.,0.)
        scale=_scale_jump(prev,cur,diff) if diff>=12 else 0.
        values.extend((diff,active,back,clarity,energy,dx,dy,conf,scale))
        older,prev=prev,cur
    return np.frombuffer(values,dtype=np.float32).reshape((-1,9))


def decode(filename,info,task):
    fps=float(info['fps'])
    if not (1<=fps<=240 and 0<info.get('duration',0) and info.get('width') and info.get('height')):
        raise ValueError('视频缺少可用的时长、帧率或尺寸')
    # A fixed proxy bounds CPU cost. FFmpeg autorotation precedes the filter.
    w,h=(384,216) if info['width']>=info['height'] else (216,384)
    vf=f'scale={w}:{h}:flags=area,format=gray,showinfo=checksum=0'
    command=['ffmpeg','-nostdin','-hide_banner','-nostats','-v','info','-xerror','-threads','4',
             '-filter_threads','2','-i',str(filename),'-map','0:v:0','-an','-sn','-vf',vf,
             '-fps_mode','passthrough','-f','rawvideo','-']
    stamps=array('d')
    stamp_re=re.compile(rb'\bn:\s*(\d+)\s+pts:\s*[-\d]+\s+pts_time:\s*([\deE+.\-]+)')
    task.check()
    proc=subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=media.FLAGS)
    task.process=proc
    def read_pts():
        for line in proc.stderr:
            if b'showinfo' not in line or b'pts_time' not in line:
                continue
            m=stamp_re.search(line)
            if m and int(m.group(1))==len(stamps):
                stamps.append(float(m.group(2)))
    thread=threading.Thread(target=read_pts,daemon=True)
    thread.start()
    def source():
        while True:
            raw=proc.stdout.read(w*h)
            task.check()
            if not raw:
                break
            if len(raw)!=w*h:
                raise ValueError('视频解码中断，未写入不完整报告')
            yield np.frombuffer(raw,np.uint8).reshape(h,w)
    try:
        rows=describe(source(),task,round(info['duration']*fps))
        rc=proc.wait()
        thread.join()
        task.check()
        if rc or not len(rows):
            raise ValueError('视频无法完整解码，请检查素材或先转码预览文件')
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        thread.join()
        proc.stdout.close()
        proc.stderr.close()
        if task.process is proc:
            task.process=None
    if len(stamps)!=len(rows):
        raise ValueError('无法核对每帧的显示时间，请更新本地 FFmpeg 或转码后再试')
    pts=np.frombuffer(stamps,dtype=np.float64)
    if not np.isfinite(pts).all() or (np.diff(pts)<0).any():
        raise ValueError('视频显示时间异常，未生成定位结果')
    pts=pts-pts[0]
    if abs(float(pts[-1])+1/fps-info['duration'])>max(1.,4/fps):
        raise ValueError('视频时间戳与标称时长不符，无法可靠定位')
    return rows,pts
