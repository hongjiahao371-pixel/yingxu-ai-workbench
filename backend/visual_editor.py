"""Editable, deterministic label layers over the workbench's actual processed footage.

Design informed by OpenFilm's frame(t), overrides and look concepts; independent
implementation for our structured Python pipeline. No project code is executed.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import io

import cv2
from PIL import Image

from . import core, editorial, production as pr
from .label_renderer import composite_at


def scene_of(p, sid):
    scene = next((s for s in p['scenes'] if s['id'] == sid), None)
    if scene is None:
        raise ValueError('镜头不存在，请重新选择')
    return scene


def target_of(p, sid):
    if not p.get('production'):
        return None
    return next((s for s in p['production']['plan']['scenes'] if s.get('scene_id') == sid), None)


def context(p, sid):
    scene = scene_of(p, sid)
    target = target_of(p, sid)
    if p.get('production'):
        status = pr.status(p, True)
        if not status['ready']:
            raise ValueError('制作计划需要先修复：'+'；'.join(status['issues']))
        if not target or target['kind'] != 'footage':
            raise ValueError('此编辑器用于产品标识；试听标题请使用原试听编辑入口')
    style = copy.deepcopy(p['production']['plan'].get('label_style') if target else None) or editorial.style_for(p)
    labels = copy.deepcopy(scene.get('labels', []))
    title = scene.get('title', '')
    if target:
        if 'editorial_labels' in target:
            labels = copy.deepcopy(target['editorial_labels'])
            title = target.get('editorial_title','')
        elif target.get('label'):
            l = target['label']
            labels = [dict(primary=l['primary'], secondary=l['secondary'], x=l['x']/1920,
                           y=l['y']/1080, on_light=l['on_light'], animation=l['style'])]
            title = ''
        else:
            labels, title = [], ''
    if not labels and title:
        labels = [dict(primary=title, secondary='', x=.5, y=.1, max_width=.85)]
    return scene, labels, style


def revision(p, value):
    if type(value) is not int or value != p['revision']:
        raise ValueError('工程版本已变化，请重新读取后修改；本次未覆盖其他修改')


def validate(p, scene, labels, style):
    sample = {**p, 'scenes': [{**scene, 'labels': labels, 'title': ''}]}
    issues = editorial.label_issues(sample)
    if issues:
        raise ValueError(issues[0]['text'])
    # Imported finishing plans can carry their own style, so validate it as well.
    return [editorial.layers_for_label(p, label, style) for label in labels]


def png_data(image):
    buf = io.BytesIO()
    image.save(buf, format='PNG')
    return 'data:image/png;base64,'+base64.b64encode(buf.getvalue()).decode('ascii')


def geometry(layers):
    boxes = [layer['image'].getbbox() for layer in layers]
    boxes = [(l['x']+b[0], l['y']+b[1], l['x']+b[2], l['y']+b[3])
             for l,b in zip(layers,boxes) if b]
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def read(args, pictures=False):
    p = core.get_project(args['project_id'])
    if 'expected_revision' in args:
        revision(p, args['expected_revision'])
    scene, saved, style = context(p, args['scene_id'])
    labels = args.get('labels', saved)
    all_layers = validate(p, scene, labels, style)
    elements = []
    for index, (label, layers) in enumerate(zip(labels, all_layers)):
        box = geometry(layers)
        item = {'index': index, 'bounds': box}
        if pictures:
            # Full opacity is for positioning; animation uses the exact same cropped glyphs.
            item['layers'] = [{'x':l['x'],'y':l['y'],'width':l['image'].width,
                               'height':l['image'].height,'delay':l['delay'],
                               'image':png_data(l['image'])} for l in layers]
        elements.append(item)
    return dict(revision=p['revision'], scene_id=scene['id'], width=p['width'], height=p['height'],
                fps=p['fps'], frames=scene['frames'], labels=labels, elements=elements,
                protected=scene['id'] in p.get('visual_protection',{}), locked=bool(scene.get('locked')),
                animations=['fade','reveal','none'], style=style,
                scope='产品标识排版与动画预览；背景另取实际调色增稳底片，不含口播字幕')


def protected_value(p, sid):
    """Exact semantic fields, independent of serialization and unrelated scene edits."""
    scene = next((s for s in p['scenes'] if s['id'] == sid), None)
    if scene is None:
        return None
    target = target_of(p, sid)
    labels,title=scene.get('labels',[]),scene.get('title','')
    if target:
        if 'editorial_labels' in target:
            labels,title=target['editorial_labels'],target.get('editorial_title','')
        elif target.get('label'):
            return {'legacy':target['label']}
        else:
            labels,title=[],''
    style=(p['production']['plan'].get('label_style') if target else None) or editorial.style_for(p)
    return dict(labels=labels,title=title,style=style)


def guard(before, after):
    """Every persistence path honors a person's edits, even legacy whole-project writers."""
    protected = before.get('visual_protection',{})
    for sid, record in protected.items():
        if (after.get('visual_protection',{}).get(sid) != record
                or protected_value(before,sid) != protected_value(after,sid)):
            raise ValueError('镜头 '+sid+' 的标识已由用户确认保护；请在画面编辑器中解除保护后再改，不能静默覆盖')


def edit(args, manual=False):
    pid, sid = args['project_id'], args['scene_id']
    with core.TASK_LOCK, core.LOCK:
        core.ensure_idle(pid)
        p = core.get_project(pid)
        revision(p, args['expected_revision'])
        scene, _, style = context(p, sid)
        if scene.get('locked'):
            raise ValueError('此镜头已锁定，请先手动解锁')
        if not manual and sid in p.get('visual_protection',{}):
            raise ValueError('此标识有用户修改保护，请保留或请用户在画面编辑器中解除保护')
        labels = copy.deepcopy(args['labels'])
        validate(p, scene, labels, style)
        q = copy.deepcopy(p)
        from .sound_design import sound_scenes
        q['audio_scene_basis'] = copy.deepcopy(sound_scenes(p))
        changed = scene_of(q,sid)
        changed.update(labels=labels,title='')
        target = target_of(q,sid)
        if target:
            target.pop('label',None)
            target.update(editorial_labels=copy.deepcopy(labels),editorial_title='')
            q['production']['plan']['label_style'] = style
            pr.validate(q['production']['plan'],q)
            q['production']['plan_digest'] = pr.digest(q['production']['plan'])
            q['production']['project_basis'] = pr.basis(q)
            if q['production'].get('origin') == 'workbench':
                from .production_build import mix_basis
                q['production']['mix_basis'] = mix_basis(q)
        if manual:
            q.setdefault('visual_protection',{})[sid] = {'saved_at':core.now(),'source_revision':p['revision']}
        if args.get('dry_run'):
            return {'can_apply':True,'dry_run':True,'revision':p['revision'],'scene_id':sid}
        core.commit_change(p,q,'手动画面标识修改' if manual else 'Agent 画面标识修改',allow_visual=manual)
        return {'revision':q['revision'],'scene_id':sid,'protected':manual,'version_id':q['versions'][-1]['id']}


def unlock(pid, sid, expected_revision):
    with core.TASK_LOCK, core.LOCK:
        core.ensure_idle(pid)
        p = core.get_project(pid)
        revision(p, expected_revision)
        scene_of(p,sid)
        q = copy.deepcopy(p)
        q.setdefault('visual_protection',{}).pop(sid,None)
        core.commit_change(p,q,'用户解除标识修改保护',allow_visual=True)
        return {'revision':q['revision'],'protected':False}


def check(args):
    p = core.get_project(args['project_id'])
    if 'expected_revision' in args:
        revision(p,args['expected_revision'])
    scene, labels, style = context(p,args['scene_id'])
    labels = args.get('labels',labels)
    layers = validate(p,scene,labels,style)
    reports, warnings = [], []
    for index,(label,glyphs) in enumerate(zip(labels,layers)):
        lo,hi = label.get('start',0),label.get('end',scene['frames']/p['fps'])
        duration = hi-lo
        frames = sorted({0, max(0,round(duration*p['fps'])-1), *[max(0,min(round(duration*p['fps'])-1,round(x*p['fps']))) for x in (.1,.25,.5,.8,duration/2)]})
        def raster(time, current):
            return composite_at(current,time,duration,style=style)
        first = {f:hashlib.sha256(raster(f/p['fps'],glyphs).tobytes()).hexdigest() for f in frames}
        rebuilt = editorial.layers_for_label(p,label,style)
        same = all(first[f] == hashlib.sha256(raster(f/p['fps'],rebuilt).tobytes()).hexdigest() for f in reversed(frames))
        # Interior frames must be identical: the default animation changes only entrance/exit.
        hold = None
        settle = max(style['fade_in_seconds'],.32)+max(g['delay'] for g in glyphs)
        a = settle+1/p['fps']
        b = duration-style['fade_out_seconds']-1/p['fps']
        if b>a:
            hold = raster(a,glyphs).tobytes() == raster(b,glyphs).tobytes()
        reports.append({'index':index,'frames_checked':frames,'repeatable':same,'hold_pixels_stable':hold,'bounds':geometry(glyphs)})
    for i,one in enumerate(reports):
        for j in range(i):
            a,b=one['bounds'],reports[j]['bounds']
            l,r=labels[i],labels[j]
            if (max(l.get('start',0),r.get('start',0)) < min(l.get('end',scene['frames']/p['fps']),r.get('end',scene['frames']/p['fps']))
                and max(a[0],b[0])<min(a[2],b[2]) and max(a[1],b[1])<min(a[3],b[3])):
                warnings.append(f'标识 {j+1} 与 {i+1} 的可见范围重叠，请检查排版')
    return {'revision':p['revision'],'scene_id':scene['id'],'passed':all(r['repeatable'] and r['hold_pixels_stable'] is not False for r in reports),
            'labels':reports,'warnings':warnings,'scope':'原尺寸标识抽样重复渲染、静止期像素和边界检查；不代表全片逐帧审阅、实拍增稳或听审'}


def frame_job(pid, sid, expected_revision, frame, task):
    """Prepare actual graded/stabilized footage, never an ungraded thumbnail."""
    p = core.get_project(pid)
    revision(p,expected_revision)
    scene, _, _ = context(p,sid)
    pr.integer(frame,0,scene['frames']-1,'画面帧号')
    task.update(5,'准备当前镜头的调色增稳画面')
    target = target_of(p,sid)
    asset=next(a for a in p['assets'] if a['id']==scene['asset_id'])
    fingerprints={path:core.fingerprint(path) for path in [asset['path'],*([asset['lut']] if asset.get('lut') else [])]}
    if target:
        from .production_render import sources, make_base
        m = p['production']['plan']
        row = sources(m)[target.get('base_group',target['index'])]
        file, _ = make_base(m,row,core.project_dir(pid)/'production_cache',task)
        offset = target.get('base_start_frame',0)+frame
    else:
        if scene.get('mosaic'):
            raise ValueError('此镜头含通用跟踪遮挡，请使用成片预览核对；画面编辑器未输出未遮挡画面')
        from .render import scene_cache
        file = scene_cache(p,scene,task)
        offset = frame
    cap = cv2.VideoCapture(str(file))
    try:
        cap.set(cv2.CAP_PROP_POS_FRAMES,offset)
        ok, bgr = cap.read()
        if not ok:
            raise ValueError('无法读取实际处理后的画面')
        rgb = cv2.cvtColor(bgr,cv2.COLOR_BGR2RGB)
    finally:
        cap.release()
    if target and target.get('redactions'):
        from .production_privacy import apply
        rgb = apply(rgb,target['redactions'],frame)
    revision(core.get_project(pid),expected_revision)
    if any(core.fingerprint(path)!=fp for path,fp in fingerprints.items()) or (target and pr.dependency_check(p['production']['plan'])):
        raise ValueError('生成画面期间素材依赖发生变化，请重新生成')
    folder = core.project_dir(pid)/'visual_frames'
    folder.mkdir(exist_ok=True)
    key = core.uid()
    Image.fromarray(rgb).save(folder/(key+'.png'))
    result = dict(revision=expected_revision,scene_id=sid,frame=frame,
                  url=f'/api/projects/{pid}/visual/frames/{key}',width=p['width'],height=p['height'],
                  scope='调色增稳底片，含已配置的精剪遮挡，不含标识、字幕及全片首尾淡变')
    core.write_json(folder/(key+'.json'),result)
    return result
