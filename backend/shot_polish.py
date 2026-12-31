"""Preflight and commit an equal-duration change on one silent B-roll shot."""
import copy
import hashlib
import json
import math
from fractions import Fraction
from pathlib import Path

from . import core, cut_safety, media, sound_design, visual_editor

MODES = {'stabilize': '仅增稳', 'slow': '仅慢放', 'both': '慢放并增稳'}


def _source(path):
    # Re-read the actual file. An imported project's fps can be a timeline
    # rate or outdated metadata, neither is proof of enough source frames.
    data = json.loads(media.run([
        'ffprobe','-v','error','-select_streams','v:0','-show_entries',
        'stream=width,height,duration,avg_frame_rate,r_frame_rate:format=duration',
        '-of','json',path], timeout=30))
    try:
        s = data['streams'][0]
        rate = float(Fraction(s['avg_frame_rate']))
        nominal = float(Fraction(s.get('r_frame_rate','0')))
        duration = float(s.get('duration') or data['format']['duration'])
        if not (0 < rate <= 1000 and math.isfinite(duration) and duration > 0
                and s['width'] > 0 and s['height'] > 0):
            raise ValueError
    except (IndexError, KeyError, ValueError, TypeError, ZeroDivisionError):
        raise ValueError('未能读取原片的有效帧率和时长，请重新扫描素材') from None
    return rate, duration, abs(rate-nominal) <= .001*rate


def _target(p, sid):
    if p.get('production'):
        raise ValueError('精剪计划已锁定，请先返回源时间线')
    matches = [(i,s) for i,s in enumerate(p['scenes']) if s.get('id') == sid]
    if len(matches)!=1:
        raise ValueError('未找到唯一对应的镜头，请刷新工程')
    index,s = matches[0]
    if s.get('locked') or sid in p.get('visual_protection', {}):
        raise ValueError('镜头或画面标识受保护，请先核对保护状态')
    if s.get('redactions') or s.get('mosaic'):
        raise ValueError('已有隐私遮挡，增稳或变速可能造成遮挡错位，请单独复核')
    if p.get('suspended_sound_design'):
        raise ValueError('声音方案仍在暂存，普通预览无法检查效果，请先恢复配乐和音效')
    graphics={a['id'] for a in p['assets'] if a.get('kind')=='graphic'}
    if any(item.get('asset_id') in graphics or item.get('redactions') for item in p['scenes']):
        raise ValueError('工程含精剪专用示意图或遮挡层，无法使用普通预览，请在精剪流程中核对')
    if any(c.get('audio_enabled') for c in [s,*(s.get('overlays') or [])]):
        raise ValueError('镜头或画中画使用原声，仅支持静音空镜，以免改变声画同步')
    a = next((a for a in p['assets'] if a['id']==s.get('asset_id')), None)
    if not a or a.get('kind')!='video' or a.get('excluded') or a.get('generated_by'):
        raise ValueError('此处只支持时间线中可用的实拍视频镜头')
    if not a.get('path') or not Path(a['path']).is_file():
        raise ValueError('镜头原片不可访问，请重新连接素材')
    return index,s,a


def _check_revision(p, expected):
    if type(expected) is not int or p['revision']!=expected:
        raise ValueError('工程版本已变化，请重新预检')


def apply(pid, body):
    """Run twice with the same settings, passing check_id on explicit save."""
    if not isinstance(body,dict) or set(body)-{'expected_revision','scene_id','mode','dry_run','check_id'}:
        raise ValueError('试修参数无效')
    mode=body.get('mode')
    sid=body.get('scene_id')
    dry=body.get('dry_run',True)
    if not isinstance(mode,str) or mode not in MODES or type(dry) is not bool or not isinstance(sid,str) or not sid:
        raise ValueError('请选择镜头和试修方式')
    with core.TASK_LOCK,core.LOCK:
        core.ensure_idle(pid)
        p=core.get_project(pid)
        _check_revision(p,body.get('expected_revision'))
    # Do not hold the global project lock during disk or ffprobe access.
    index,s,a=_target(p,sid)
    stamp=core.fingerprint(a['path'])
    if a.get('fingerprint') and stamp!=a['fingerprint']:
        raise ValueError('原片已变化，请重新扫描素材')
    rate,source_duration,regular=_source(a['path'])
    fps=float(p['fps'])
    old=float(s.get('speed',1))
    if not (1<=fps<=120 and .25<=old<=4 and s['frames']>0):
        raise ValueError('镜头速度或时长无效，请先修复时间线')
    speed=old
    if mode!='stabilize':
        if not regular:
            raise ValueError('原片标称帧率与平均帧率不一致，建议仅增稳，避免变帧率素材慢放卡顿')
        # The renderer samples at timeline fps. Round UP at its cache-key
        # precision so a near-60 fps source never becomes a 29.97 fps stream
        # on a 30 fps timeline through automatic 0.5x retiming.
        speed=max(.5,math.ceil(fps/rate*10000-1e-7)/10000)
        if speed>=min(old,1)-.01:
            raise ValueError(f'原片 {rate:.3f} fps，时间线 {fps:.3f} fps，当前倍率下没有足够余量继续慢放，建议仅增稳')
    stabilize=bool(s.get('stabilize')) or mode!='slow'
    if old==speed and bool(s.get('stabilize'))==stabilize:
        raise ValueError('该镜头已启用增稳，无须重复保存')
    entry=float(s.get('source_in',0))
    if (not math.isfinite(entry) or entry<0 or
            media.available_video_frames({'duration':source_duration},entry,fps,speed)<s['frames']):
        raise ValueError('可用原片帧数不足，无法保持镜头时长')
    q=copy.deepcopy(p)
    shot=q['scenes'][index]
    if old!=speed:
        shot['speed']=speed
    if stabilize:
        shot['stabilize']=True
    cut_safety.guard(p,q)
    visual_editor.guard(p,q)
    if p.get('sound_design') and not sound_design.current_design(q):
        raise ValueError('现有声音方案与时间线不匹配，请先核对配乐和音效')
    errors=[row for row in media.validate_plan(q) if row['severity']=='error']
    if errors:
        raise ValueError('试修未保存。'+errors[0]['text'])
    start=sum(row['frames'] for row in p['scenes'][:index])/fps
    duration=s['frames']/fps
    result=dict(scene_id=sid,scene_index=index,revision=p['revision'],mode=mode,
                source_fps=round(rate,4),fps=fps,frames=s['frames'],start=start,duration=duration,
                before_speed=old,speed=speed,stabilize=stabilize,source_in=entry,
                old_out=entry+duration*old,source_out=entry+duration*speed)
    key=hashlib.sha256(core.dump([pid,stamp,s,result]).encode()).hexdigest()
    if not dry and body.get('check_id')!=key:
        raise ValueError('请先预检当前镜头与参数，再确认保存')
    with core.TASK_LOCK,core.LOCK:
        core.ensure_idle(pid)
        latest=core.get_project(pid)
        _check_revision(latest,p['revision'])
        if latest!=p or core.fingerprint(a['path'])!=stamp:
            raise ValueError('工程或原片已变化，请重新预检')
        if dry:
            return dict(result,dry_run=True,check_id=key)
        saved=core.commit_change(p,q,f'镜头 {index+1} · {MODES[mode]}，等长')
        return dict(result,dry_run=False,revision=saved['revision'],version_id=saved['versions'][-1]['id'])
