"""Build a local proof from rendered media. No networking. The caller must inspect any sheet before sharing it."""
from pathlib import Path
from threading import BoundedSemaphore
import cv2,numpy as np,subprocess as sp,hashlib,json
from .revision_review import need,digest,finite

_probe_slots = BoundedSemaphore(1)


def _probe_target(p, body):
    """Resolve a scene or export from the current project. Never accept a file path."""
    from . import picture_check
    need(type(body['expected_revision']) is int and body['expected_revision'] == p['revision'],
         '工程版本已变化，请刷新后重新抽样')
    ident, source = body['id'], body['source']
    need(isinstance(ident, str) and ident and source in ('scene', 'export'), '请选择时间线镜头或导出视频')
    fps = p['fps']
    need(finite(fps) and fps > 0, '工程帧率无效')
    if source == 'scene':
        frame = 0
        for scene in p['scenes']:
            if scene['id'] == ident:
                break
            frame += scene['frames']
        else:
            raise ValueError('镜头已变化，请刷新后重试')
        need(not scene.get('mosaic'), '遮挡镜头请在成片上复核')
        item = picture_check.target(p, 'asset', scene['asset_id'])
        start, speed = scene.get('source_in', 0), scene.get('speed', 1)
        need(finite(start) and start >= 0 and finite(speed) and speed > 0, '镜头的入点或速度无效')
        end = start + scene['frames'] * speed / fps
        if finite(item.get('duration')) and item['duration'] > 0:
            end = min(end, item['duration'])
        need(end > start, '镜头超出原片范围')
        return item['path'], dict(start=start, end=end, timeline=frame / fps, speed=speed), []

    item = picture_check.target(p, 'export', ident)
    need(item.get('revision') == p['revision'], '请选择当前版本的导出记录')
    start, duration = item.get('start', 0), item.get('duration')
    need(finite(start) and start >= 0 and finite(duration) and duration > 0, '导出视频缺少有效时码')
    frame, cuts = 0, []
    for scene in p['scenes'][:-1]:
        frame += scene['frames']
        offset = frame / fps - start
        if 0 < offset < duration:
            cuts.append(offset)
    return item['path'], dict(start=0, end=duration, timeline=start, speed=1), cuts


def probe_project(pid, body):
    """Read-only, on demand. Keep the analysis out of the render and review queues."""
    from . import core, visual_probe
    need(isinstance(body, dict) and set(body) == {'expected_revision', 'source', 'id'},
         '抽样只接受工程版本、来源和镜头或导出编号')
    need(_probe_slots.acquire(blocking=False), '本机正在抽样，请稍后重试')
    try:
        path, timing, cuts = _probe_target(core.get_project(pid), body)
        stamp = core.fingerprint(path)
        if body['source'] == 'scene':
            result = visual_probe.scan(path, start=timing['start'], end=timing['end'], hz=6, limit=120)
        else:
            result = visual_probe.inspect_render(path, cuts)
        other, now, boundaries = _probe_target(core.get_project(pid), body)
        need(timing == now and cuts == boundaries and core.fingerprint(other) == stamp,
             '抽样期间视频或剪点已变化，请刷新后重新抽样')
        return dict(revision=body['expected_revision'], source=body['source'], id=body['id'],
                    timing=timing, cuts=len(cuts), samples=result['samples'], notes=result.get('notes', []),
                    windows=result.get('windows', []), flags=result.get('flags', []))
    except (OSError, sp.SubprocessError, cv2.error, RuntimeError) as e:
        raise ValueError('视频抽样未完成，请检查文件和解码器后重试') from e
    finally:
        _probe_slots.release()


def fingerprint(file):
    with open(file,'rb')as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def scan(file,schema,plan,report,sheet=None,voice=None,per_section=4):
    need(digest(plan)==report['result'] and digest(schema)==report['schema'],'复核计划与渲染输入不一致')
    path=Path(file)
    fps=schema['fps']
    need(1<=per_section<=16,'取样数超出范围')
    cap=cv2.VideoCapture(str(path))
    need(cap.isOpened() and abs(cap.get(cv2.CAP_PROP_FPS)-fps)<.003,'需要与方案帧率一致的成片')
    units=schema['units']
    n=sum(x['frames']for x in units)
    board=np.full((len(units)*164,per_section*250,3),22,np.uint8) if sheet else None
    stats=[];cursor=0
    try:
        for row,(u,seg,score) in enumerate(zip(units,plan['segments'],report['sections'])):
            f=u['frames'];samples=[int(f*(j+.5)/per_section) for j in range(per_section)]
            counter=0;private=[];cuts=[];levels=[];empty=[];flat=0;prior=None;run=0
            for key,_,length,_,_,cut in seg['shots']:
                cuts.append(counter)
                if not schema['assets'][key].get('preview_ok',False):private.append((max(0,counter-1),counter+length+12))
                if cut!='cut':private.append((counter,counter+8))
                counter+=length
            need(f==counter,'成片时长与分镜有出入')
            for j in range(f):
                ok,frame=cap.read()
                need(ok,'预览存在缺帧')
                y=cv2.cvtColor(cv2.resize(frame,(140,78),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY)
                levels.append(y.mean())
                if y.mean()<5:empty.append(j)
                if prior is not None and np.abs(np.subtract(y,prior,dtype=np.int16)).mean()<.08:run+=1
                else:run=0
                flat=max(flat,run);prior=y
                if board is not None and j in samples:
                    top=row*164;l=samples.index(j)*250
                    if not any(a<=j<b for a,b in private):
                        board[top:top+138,l:l+248]=cv2.resize(frame,(248,138),interpolation=cv2.INTER_AREA)
                    else:
                        cv2.putText(board,'LOCAL ONLY',(l+49,top+74),0,.58,(128,145,151),1,cv2.LINE_AA)
                    cv2.putText(board,f'{row+1}   f{j}   {j/fps:.2f}s',(l+8,top+156),0,.47,(199,227,234),1,cv2.LINE_AA)
            stats.append(dict(offset=cursor,cuts=cuts,frames=f,sampled=samples,black=len(empty),
                              longest_still=flat,mean_luma=round(float(np.mean(levels)),1)))
            cursor+=f
        need(not cap.grab(),'预览尾部有多余帧')
    finally:cap.release()
    raw=sp.check_output(['ffmpeg','-v','error','-xerror','-nostdin','-i',str(path),'-map','0:a:0','-ac','1','-ar','16000','-f','f32le','-'])
    audio=np.frombuffer(raw,dtype='<f4')
    need(abs(len(audio)/16000-n/fps)<.085,'声音和画面时长不一致')
    for i,(r,stat) in enumerate(zip(report['sections'],stats)):
        start=round(stat['offset']/fps*16000)
        samples=audio[start:round((stat['offset']+stat['frames'])/fps*16000)]
        stat['peak_db']=round(20*np.log10(max(float(np.max(abs(samples))),1e-7)),1).item()
        if voice:
            target=np.frombuffer(sp.check_output(['ffmpeg','-v','error','-i',str(voice[i]),'-ac','1','-ar','16000','-f','f32le','-']),dtype='<f4')
            count=min(len(target),len(samples))
            corr=float(np.corrcoef(samples[:count],target[:count])[0,1]) if np.std(target)>1e-7 and np.std(samples)>1e-7 else 0
            stat['voice_correlation']=round(corr,3)
    if sheet:Path(sheet).write_bytes(cv2.imencode('.jpg',board,[cv2.IMWRITE_JPEG_QUALITY,92])[1].tobytes())
    return dict(sha256=fingerprint(file),plan=report['result'],frames=n,sections=stats)

def attach(report,proof):
    need(proof['plan']==report['result'] and len(report['sections'])==len(proof['sections']),'旧预览不能替本稿复核')
    for row,stat in zip(report['sections'],proof['sections']):
        if 'media' in row:raise ValueError('同一份报告不可重复挂接')
        need(row['frames']==stat['frames'],'段长已变化')
        row['media']=stat
        for flag,msg in ((stat['black']>0,'发现近黑帧，请检查淡入和剪点'),(stat['peak_db']>=0,'音频峰值需复听'),(stat.get('voice_correlation',1)<.8,'成片音轨与锁定人声相关度偏低，需复听')):
            if flag:
                row['issues'].append(dict(level='review',code='media',text=msg,frame=0))
                report['summary']['warnings']+=1
    report.update(verified=True,video=proof['sha256'],scope='已核对渲染文件全帧与完整音轨数据。动作点按标记换算。图注统计不含字幕，自动检查不代替人工看片和复听。')
    return report
