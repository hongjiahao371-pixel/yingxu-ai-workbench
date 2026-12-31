"""Transactions for the native layered timeline.

This module has no I/O, clock, DB or provider dependencies. The caller owns
the project lock and persists the returned state in one compare-and-swap.
Time intervals are half-open integer frame ranges.
"""
from __future__ import annotations

import copy
import math
import re
from .layer_effects import shift_keys

_AUDIO = {'voice', 'music', 'fx'}
_SOURCE = _AUDIO | {'video', 'overlay'}
_FOLLOW = {'overlay','ring'}
_BOX = ('x','y','w','h','rotation')
_TEXT = {'label', 'caption'}
_KINDS = _SOURCE | _TEXT | {'ring','grade'}
_TIMING = {'start', 'end'}
_BASE = _TIMING | {'name', 'locked', 'hidden'}
_GEOMETRY = {'x', 'y', 'color', 'size'}
_PALETTE = {'focus', 'text', 'accent'}
_TRIM = _TIMING | {'offset', 'source', 'crop'}
_MEDIA = {'audio', 'video', 'image'}
_NO_OVERLAP = {'video', 'voice', 'caption', 'grade'}
_ADD = _KINDS - {'video', 'voice'}
_LABELS = {'overlay':'画中画','grade':'调色','video': '画面', 'voice': '口播', 'music': '音乐', 'fx': '音效',
           'caption': '字幕', 'label': '图注', 'ring': '圈线'}
_HISTORY = 60
_MAX_FRAMES = 100_000_000
_MAX_ITEMS = 20000


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _int(x, lo, hi):
    # A JSON boolean is not an integer frame.
    return type(x) is int and lo <= x <= hi


def _num(x, lo, hi):
    return type(x) in (int, float) and lo <= x <= hi and math.isfinite(x)


def _ident(x):
    return (isinstance(x, str) and x not in ('__proto__', 'prototype', 'constructor')
            and bool(re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', x)))


def _string(x, limit):
    return (isinstance(x, str) and len(x) <= limit
            and not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]', x))


def _delta(before, after):
    """Only store changed rows, retaining insertion indices for z-order."""
    old = {row['id']: row for row in before}
    new = {row['id']: row for row in after}
    touched = {key for key in old.keys() | new.keys()
               if old.get(key) != new.get(key)}
    def subset(rows):
        return [[i, copy.deepcopy(row)] for i, row in enumerate(rows)
                if row['id'] in touched]
    return dict(before=subset(before), after=subset(after))


def _restore(rows, change, direction):
    keys = {item['id'] for side in ('before', 'after') for _, item in change[side]}
    result = [x for x in rows if x['id'] not in keys]
    for index, item in change[direction]:
        result.insert(index, copy.deepcopy(item))
    return result


def _fields(kind):
    if kind=='video':
        return _BASE | {'source','offset','crop'}
    if kind=='overlay':
        return _BASE | set(_BOX) | {'track','source','offset','opacity','z','fadeIn','fadeOut','keyframes','panel'}
    if kind=='grade':
        return _BASE | {'brightness','contrast','saturation'}
    if kind=='ring':
        return _BASE | _GEOMETRY | {'w','h','rotation','track','arcs'}
    if kind in _SOURCE:
        extra = {'source', 'offset'}
        if kind in _AUDIO:
            extra.add('gain')
    else:
        extra = _GEOMETRY | (_PALETTE if kind in _TEXT else {'w', 'h'})
    return _BASE | extra | ({'background'} if kind=='label' else set())


def _color(x):
    return isinstance(x, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', x)


def _list_of_keys(fields, allowed):
    return (isinstance(fields, list) and len(fields) <= len(allowed)
            and all(isinstance(k, str) and k in allowed for k in fields)
            and len(set(fields)) == len(fields))


def _media(key, item):
    _require(_ident(key) and isinstance(item, dict), '素材编号或信息无效')
    kind = item.get('kind')
    _require(isinstance(kind, str) and kind in _MEDIA, '素材类型无效')
    frames = item.get('frames')
    _require(_int(frames, 1, _MAX_FRAMES), '素材帧数无效')
    url = item.get('url', '')
    _require(_string(url, 1024) and (not url or url.startswith('/api/'))
             and not re.search(r'[\s\\]|\.{2}|%2[eEfF]|%5[cC]', url),
             '只能引用工作台内的媒体')
    name = item.get('name', key)
    _require(_string(name, 512), '素材名称无效')
    # The resolver may also hold system paths or private preparation state.
    result = dict(kind=kind, frames=frames, name=name, url=url)
    for field in ('width','height','originFrames'):
        if field in item:
            _require(_int(item[field],1,_MAX_FRAMES),'无效的素材尺寸或帧数')
            result[field]=item[field]
    if 'fps' in item:
        _require(_num(item['fps'],.01,1000),'无效的素材帧率')
        result['fps']=item['fps']
    if 'fit' in item:
        _require(item['fit'] in ('cover','contain'),'素材缩放方式无效')
        result['fit']=item['fit']
    if 'proxyUrl' in item:
        proxy=item['proxyUrl']
        _require(_string(proxy,1024) and re.fullmatch('/api/[a-zA-Z0-9_/-]+',proxy),'代理地址无效')
        result.update(proxyUrl=proxy,forceProxy=bool(item.get('forceProxy')))
    return result


def _defaults(doc, kind):
    h, w = doc['height'], doc['width']
    base = dict(name=_LABELS[kind], locked=False, hidden=False, protected=[])
    if kind=='grade':
        base.update(brightness=0,contrast=1,saturation=1)
    elif kind=='overlay':
        base.update(offset=0,x=w/2,y=h/2,w=w*.4,h=h*.4,opacity=1,rotation=0,z=10,
                    fadeIn=0,fadeOut=0,track=[],keyframes=[],panel=None,source='')
    elif kind in _SOURCE:
        base.update(offset=0)
        if kind=='video':base['crop']=[]
        if kind in _AUDIO:
            base.update(gain=0)
    elif kind in _TEXT:
        cap = kind == 'caption'
        if not cap:base['background']='#0B171E'
        base.update(x=round(w / 2), y=round(h * (940 / 1080 if cap else .24)),
                    size=max(8, round((68 if cap else 46) * h / 1080)),
                    color='#FFFFF8', accent='#FFCC55', focus=[], text=_LABELS[kind])
    else:
        base.update(x=round(w / 2), y=round(h / 2), w=max(1, round(w / 4)),
                    h=max(1, round(h / 4)), color='#55F1CC', size=max(1, round(h / 180)),rotation=0,track=[],arcs=[])
    return base


def _check_panel(panel):
    _require(isinstance(panel,dict) and set(panel)=={'width','height','parts'} and
             _int(panel['width'],4,4096) and _int(panel['height'],4,4096)
             and panel['height']*panel['width']<=8388608
             and isinstance(panel['parts'],list) and 1<=len(panel['parts'])<=48,'卡片画布或组件数量无效')
    for p in panel['parts']:
        _require(isinstance(p,dict) and p.get('kind') in ('text','clock','rect')
                 and _string(p.get('name'),40) and _color(p.get('color'))
                 and _int(p.get('x'),-4096,4096) and _int(p.get('y'),-4096,4096),'卡片组件坐标或颜色无效')
        expected={'kind','name','x','y','color'}
        if p['kind']=='text':
            expected.update(('text','size','align','font'))
            _require(_string(p.get('text'),80) and not re.search(r'[\r\t\n]',p['text'])
                     and _int(p.get('size'),6,512) and p.get('align') in ('left','right')
                     and p.get('font') in ('yahei','bold','heavy','number'),'卡片文字或字体无效')
        else:
            expected.update(('w','h'))
            _require(_int(p.get('w'),1,4096) and _int(p.get('h'),1,4096),'卡片组件尺寸无效')
            if p['kind']=='rect':
                expected.update(('radius','opacity'))
                if 'shadow' in p:expected.add('shadow')
                _require(_int(p.get('radius'),0,2048) and _num(p.get('opacity'),0,1)
                         and type(p.get('shadow',False)) is bool,'背景样式无效')
        _require(set(p)==expected,'卡片组件参数缺失或未知')


def _check_keys(row,doc):
    keys=row['keyframes']
    _require(isinstance(keys,list) and len(keys)<=512,'每个图层最多 512 个关键帧')
    previous=-_MAX_FRAMES-1
    for k in keys:
        _require(isinstance(k,list) and len(k)==7 and _int(k[0],previous+1,_MAX_FRAMES)
                 and _num(k[1],-doc['width'],doc['width']) and _num(k[2],-doc['height'],doc['height'])
                 and _num(k[3],.01,4) and _num(k[4],-720,720) and _num(k[5],0,1)
                 and k[6] in ('linear','out','smooth','hold'),'关键帧超出范围、重复或顺序有误')
        previous=k[0]


def _check(doc, row):
    key, kind = row['id'], row['kind']
    _require(_ident(key), '图层编号无效')
    allowed = _fields(kind)
    _require(set(row) == allowed | {'id', 'kind', 'protected'}, f'{key} 含有未知或缺失字段')
    _require(_int(row['start'], 0, doc['frames'] - 1)
             and _int(row['end'], row['start'] + 1, doc['frames']), f'{key} 片段时间范围无效')
    _require(_string(row['name'], 128), f'{key} 名称过长或无效')
    _require(type(row['locked']) is bool and type(row['hidden']) is bool, f'{key} 锁定或显示状态无效')
    _require(_list_of_keys(row['protected'], allowed - {'locked'}), f'{key} 保护字段无效')
    if kind=='grade':
        _require(_num(row['brightness'],-1,1) and _num(row['contrast'],0,3)
                 and _num(row['saturation'],0,3), '调色超出范围')
        return
    if kind in _FOLLOW:
        def visible(box):
            w,h=doc['width'],doc['height']
            return (_num(box[0],0,w) and _num(box[1],0,h) and _num(box[2],2,2*w)
                    and _num(box[3],2,2*h) and _num(box[4],-360,360))
        _require(visible([row[k] for k in _BOX]), '位置、尺寸或旋转角度无效')
        track=row['track']
        _require(isinstance(track,list) and (not track or len(track)==row['end']-row['start'])
                 and len(track)<=54000 and all(isinstance(b,list) and len(b)==6 and visible(b)
                 and _num(b[5],0,1) for b in track),'逐帧轨迹无效或与区间不匹配')
        if kind=='ring':
            arcs=row['arcs']
            _require(isinstance(arcs,list) and (not arcs or len(arcs)==len(track))
                     and all(isinstance(a,list) and len(a)==2 and _num(a[0],-720,720)
                     and _num(a[1],a[0],a[0]+360.00001) for a in arcs),'遮挡弧线不匹配')
        else:
            _check_keys(row,doc)
            _require(_num(row['opacity'],0,1) and _int(row['z'],0,100) and
                     all(_int(row[k],0,doc['frames']) for k in ('fadeIn','fadeOut')),
                     '画中画层级、透明度或淡入淡出时间无效')
            if row['panel'] is not None:
                _require(row['source']=='' and _int(row['offset'],0,_MAX_FRAMES),'参数卡片不能引用外部媒体')
                _check_panel(row['panel'])
                return
    if kind in _SOURCE:
        src = row['source']
        _require(_ident(src) and src in doc['media'], f'{key} 引用的素材不存在')
        meta = doc['media'][src]
        _require(meta['kind'] in (('audio',) if kind in _AUDIO else ('video','image')), f'{key} 素材类型不符')
        if kind=='video':
            c=row['crop']
            _require(isinstance(c,list) and (not c or (len(c)==4 and all(_int(x,0,65536) for x in c)
                    and min(c[2:])>=2 and c[0]+c[2]<=meta.get('width',0) and c[1]+c[3]<=meta.get('height',0))),
                    '裁切矩形超出原片')
        length = row['end'] - row['start']
        _require(_int(row['offset'], 0, meta['frames'] - length), f'{key} 超出素材可用时长')
        if kind in _AUDIO:
            _require(_num(row['gain'], -60, 12), f'{key} 音量须在 −60 到 +12 dB 之间')
        return
    _require(_num(row['x'], 0, doc['width']) and _num(row['y'], 0, doc['height']),
             f'{key} 图层中心超出画面')
    _require(_color(row['color']), f'{key} 颜色格式应为 #RRGGBB')
    if kind=='label':_require(_color(row['background']),'图注背景格式应为 #RRGGBB')
    if kind == 'ring':
        _require(_num(row['size'], 1, 128) and _num(row['w'], 4, doc['width'] * 2)
                 and _num(row['h'], 4, doc['height'] * 2)
                 and row['w'] * row['h'] <= 16_777_216, f'{key} 圈线尺寸无效')
        return
    _require(_string(row['text'], 80) and row['text'].strip() and len(row['text'].splitlines()) == 1
             and not re.search(r'[\n\r\t]', row['text']), f'{key} 请填写一行 1 至 80 字的文字')
    _require(_num(row['size'], 6, 512) and _color(row['accent']), f'{key} 文字大小或强调色无效')
    _require(isinstance(row['focus'], list) and len(row['focus']) <= 24
             and all(_string(s, 80) and s.strip() for s in row['focus']), f'{key} 高亮词无效')


def _layout(rows):
    _require(len(rows) <= _MAX_ITEMS, '图层数量超出上限')
    _require(len({x['id'] for x in rows}) == len(rows), '图层编号重复')
    # Check the resulting timeline, not intermediate states during a bulk trim.
    last = {}
    for row in sorted((x for x in rows if x['kind'] in _NO_OVERLAP), key=lambda x: x['start']):
        kind = row['kind']
        prev = last.get(kind)
        if prev is not None and prev['end'] > row['start']:
            raise ValueError(f"{_LABELS[kind]}轨上的 {prev['id']} 与 {row['id']} 重叠")
        last[kind] = row


def _item(doc, raw, default_id):
    _require(isinstance(raw, dict), '图层内容无效')
    kind = raw.get('kind')
    _require(isinstance(kind, str) and kind in _KINDS, '图层类型无效')
    row = dict(_defaults(doc, kind), id=default_id)
    row.update(copy.deepcopy(raw))
    if kind in _FOLLOW and row.get('track'):
        _sync_track(row,{}, {'track':row['track']})
    _check(doc, row)
    return row


def make(*, width, height, fps, frames, media, items, direct=False):
    """Create revision 1 from trusted preparation output. Omit filesystem paths."""
    _require(_int(width, 1, 16384) and _int(height, 1, 16384), '画幅无效')
    _require(_num(fps, 1, 240) and _int(frames, 1, _MAX_FRAMES), '帧率或总帧数无效')
    _require(isinstance(media, dict) and isinstance(items, list), '需要媒体表和图层列表')
    doc = dict(schema=60, direct=bool(direct), version=1, width=width, height=height, fps=fps, frames=frames,
               media={key: _media(key, m) for key, m in media.items()},
               items=[], proposals=[], canUndo=False, canRedo=False, _undo=[], _redo=[])
    doc['items'] = [_item(doc, raw, f'layer-{i+1}') for i, raw in enumerate(items)]
    _layout(doc['items'])
    return doc


_ARGS = dict(edit={'ops'}, propose={'ops'}, accept={'id'}, reject={'id'}, undo=set(), redo=set(),
             arrange={'command'})
_OPS = dict(add={'item'}, set={'id', 'fields'}, release={'id', 'fields'},
            split={'id', 'frame'}, remove={'id'})


def _commands(doc, raw, ai):
    """Resolve generated IDs once, so pending previews cannot change under rebase."""
    _require(isinstance(raw, list) and 1 <= len(raw) <= 512, '每次需要 1 至 512 个图层操作')
    keys = {r['id'] for r in doc['items']}
    result = []
    for i, op in enumerate(raw):
        _require(isinstance(op, dict) and isinstance(op.get('op'), str)
                 and op['op'] in _OPS, '图层操作无效')
        kind = op['op']
        _require(set(op) == {'op'} | _OPS[kind], f'{kind} 参数无效')
        if kind != 'add':
            _require(_ident(op['id']), '图层操作编号无效')
        if kind == 'release':
            _require(not ai, 'AI 无权解除人工保护')
        if kind == 'set':
            fields = op['fields']
            _require(isinstance(fields, dict) and fields, '请指定修改字段')
            _require(not ai or 'locked' not in fields, 'AI 无权修改图层锁')
        if kind in ('split', 'add'):
            new = f'layer-{doc["version"] + 1}-{i + 1}'
            while new in keys:
                new += '_'
            if kind == 'add':
                item = op['item']
                _require(isinstance(item, dict) and isinstance(item.get('kind'), str)
                         and (item['kind'] in _ADD or (doc.get('direct') and item['kind']=='video')), '此工程不支持新增此类片段')
                _require('protected' not in item and not (ai and item.get('locked')),
                         '不能指定新图层的保护字段或由 AI 锁定图层')
                item = _item(doc, item, new)
                new = item['id']
                op = dict(op, item=item)
            else:
                _require(_ident(new), '无法分配新图层编号')
                op = dict(op, new_id=new)
            _require(new not in keys, f'图层编号 {new} 已存在')
            keys.add(new)
        result.append(copy.deepcopy(op))
    return result


def _targets(op):
    """Temporal edits read the source mapping as a group, even for a single edge."""
    if op['op'] == 'set':
        fields = set(op['fields'])
        if fields & _TRIM:
            fields |= _TRIM
        return fields
    return None


def _protect(row, fields):
    row['protected'] = sorted((set(row['protected']) | set(fields)) - {'locked'})


def _sync_track(row,before,fields):
    if row['kind'] not in _FOLLOW:
        return
    if 'track' in fields:
        if row['kind']=='ring' and not row['track']:
            row['arcs']=[]
    elif before.get('track'):
        _require(all(type(row[k]) is int for k in ('start','end')), '请输入帧数')
        size=row['end']-row['start']
        pos=row['start']-before['start'] if size!=before['end']-before['start'] else 0
        _require(pos>=0 and pos+size<=len(before['track']) and size>0,
                 '跟踪区间外没有数据，请清除轨迹后延长并重新跟踪')
        if row.get('arcs'):
            row['arcs']=row['arcs'][pos:pos+size]
        _require(all(_num(row[k],-100000,100000) for k in _BOX),'无效的轨迹位置')
        delta=[row[k]-before[k] for k in _BOX]
        row['track']=[[b[i]+delta[i] for i in range(5)]+[b[5]] for b in before['track'][pos:pos+size]]
    if row.get('track') and isinstance(row['track'],list) and isinstance(row['track'][0],list):
        row.update(zip(_BOX,row['track'][0][:5]))


def _edit(doc, ops, ai):
    rows = copy.deepcopy(doc['items'])
    lookup = {r['id']: r for r in rows}
    grouped = {key for ids in doc.get('timeline',{}).get('groups',[]) for key in ids}
    for op in ops:
        kind = op['op']
        if kind == 'add':
            row = copy.deepcopy(op['item'])
            _check(doc, row)
            _require(row['id'] not in lookup, '新图层编号已被占用')
            if not ai:
                _protect(row, _fields(row['kind']))
            rows.append(row)
            lookup[row['id']] = row
            continue
        key = op['id']
        _require(key in lookup, f'{key} 图层不存在')
        row = lookup[key]
        if key in grouped and (kind in ('split','remove') or
                              (kind=='set' and _TIMING.intersection(op['fields']))):
            raise ValueError('已编组的片段必须联动移动，请先解组再单独修剪')
        allowed = _fields(row['kind'])
        if not ai and row['locked']:
            _require(kind == 'set' and set(op['fields']) == {'locked'}
                     and op['fields']['locked'] is False, f'{key} 已锁定，请先单独解锁')
        if kind == 'release':
            fields = op['fields']
            _require(fields and _list_of_keys(fields, allowed - {'locked'}), '解除保护的字段无效')
            row['protected'] = sorted(set(row['protected']) - set(fields))
        elif kind == 'set':
            fields = op['fields']
            _require(set(fields) <= allowed, f'{key} 包含不可修改的字段')
            before = dict(row)
            if row['kind']=='video' and 'source' in fields and fields['source']!=row['source']:row['crop']=[]
            row.update(copy.deepcopy(fields))
            if (row['kind'] in _SOURCE and 'offset' not in fields
                    and row['end'] == before['end'] and 'start' in fields
                    and type(row['start']) is int):
                # A trim changes the first source frame, a move does not.
                row['offset'] = max(0,row['offset']+row['start']-before['start']) if row.get('panel') else row['offset'] + row['start']-before['start']
            if (before.get('keyframes') and 'keyframes' not in fields and
                    type(row['start']) is int and type(row['end']) is int
                    and row['end']-row['start']!=before['end']-before['start']):
                shift_keys(row,row['start']-before['start'])
            _sync_track(row,before,fields)
            _check(doc, row)
            if not ai:
                _protect(row, [k for k in allowed if row[k] != before[k]])
        elif kind == 'remove':
            _require(row['kind'] in _ADD or (row['kind']=='video' and doc.get('direct')), '此工程不支持移除此片段')
            rows.remove(row)
            del lookup[key]
        else:
            at = op['frame']
            _require(_int(at, row['start'] + 1, row['end'] - 1), '分割点必须在片段内部')
            new = copy.deepcopy(row)
            new.update(id=op['new_id'], start=at)
            shift_keys(new,at-row['start'])
            _require(new['id'] not in lookup, '分割生成的编号已被占用')
            if row.get('track'):
                _sync_track(new,dict(row),{'start':at})
                row['track']=row['track'][:at-row['start']]
                if row.get('arcs'):
                    row['arcs']=row['arcs'][:at-row['start']]
            row['end'] = at
            if 'offset' in new:
                new['offset'] += at - row['start']
            if not ai:
                _protect(row, ['end'])
                _protect(new, ['start', 'offset'] if 'offset' in new else ['start'])
            _check(doc, row)
            _check(doc, new)
            rows.insert(rows.index(row) + 1, new)
            lookup[new['id']] = new
    _layout(rows)
    return rows


def _proposal(doc, ops, reason):
    ids = {op['id'] for op in ops if 'id' in op}
    baseline = {r['id']: copy.deepcopy(r) for r in doc['items'] if r['id'] in ids}
    return dict(id=f'p-{doc["version"] + 1}', baseVersion=doc['version'], _frames=doc['frames'],
                reason=reason or 'AI 修改建议', ops=ops, conflicts=[], _base=baseline)


def _conflicts(doc, proposal):
    """Rebase only disjoint properties; split/remove depend on the whole item."""
    current = {x['id']: x for x in doc['items']}
    errors = []
    if proposal.get('_frames',doc['frames']) != doc['frames']:
        errors.append('波纹编辑后时长已变化，请按新时间线重新提案')
    for op in proposal['ops']:
        key = op.get('id')
        if not key or key not in proposal['_base']:
            continue
        was = proposal['_base'][key]
        now = current.get(key)
        if not now or now['kind'] != was['kind']:
            errors.append(f'{key} 图层已移除或更换')
            continue
        if now['locked']:
            errors.append(f'{key} 已锁定')
        fields = _targets(op)
        if fields is None:
            fields = _fields(now['kind']) - {'locked'}
        if now['kind'] in _FOLLOW:
            if now['kind']=='overlay':
                if 'keyframes' in fields or ((now.get('keyframes') or was.get('keyframes')) and fields & _TIMING):
                    fields |= {'keyframes'} | _TIMING
                if 'panel' in fields or ('source' in fields and (now.get('panel') or was.get('panel'))):
                    fields |= {'panel','source'}
            # A static box can rebase X and Y independently. A trajectory
            # stores all coordinates together and is relative to its trim.
            tracked = now.get('track') or was.get('track')
            if fields & {'track', 'arcs'} or (tracked and fields & (set(_BOX) | _TRIM)):
                fields |= set(_BOX) | {'track', 'arcs'} | _TRIM
        guarded = fields.intersection(now['protected'])
        if guarded:
            errors.append(f'{key} 受人工保护的字段 ' + '、'.join(sorted(guarded)))
        changed = {f for f in fields if now.get(f) != was.get(f)}
        if changed:
            errors.append(f'{key} 提案后已修改 ' + '、'.join(sorted(changed)))
    if not errors:
        try:
            preview = _edit(doc, proposal['ops'], True)
            if preview == doc['items']:
                errors.append('提案与当前时间线相同')
        except ValueError as e:
            errors.append(str(e))
    return list(dict.fromkeys(errors))


def _record(doc, rows, author, reason, *, frames=None, timeline=None, ops=()):
    change = _delta(doc['items'], rows)
    if frames is not None and frames != doc['frames']:
        change['length'] = [doc['frames'],frames]
        doc['frames'] = frames
    if timeline is None and doc.get('timeline'):
        from .layer_timeline import tidy
        timeline = tidy(doc,rows,ops)
    if timeline is not None and timeline!=doc.get('timeline'):
        change['timeline'] = [doc.get('timeline'),timeline]
        doc['timeline'] = timeline
    _require(any(change.values()), '本次操作未改变时间线')
    doc['_undo'].append(dict(change, author=author, reason=reason))
    del doc['_undo'][:-_HISTORY]
    doc['_redo'].clear()
    doc['items'] = rows


def apply(doc, body):
    """One atomic transaction. Only the external human route may call edit,
    release, undo/redo, accept or reject. The agent route must force propose.
    """
    _require(isinstance(doc, dict) and doc.get('schema') in (50,51,52,53,54,55,56,57,58,59,60), '请重新准备多轨工程')
    _require(isinstance(body, dict) and isinstance(body.get('action'), str)
             and body['action'] in _ARGS, '未知工程操作')
    action = body['action']
    _require(set(body) - {'action', 'version', 'reason'} == _ARGS[action], '工程操作参数不完整或包含未知项')
    _require(type(body.get('version')) is int and body['version'] == doc['version'],
             '多轨工程已有其他修改，请刷新后再提交')
    reason = body.get('reason', '')
    _require(_string(reason, 512), '修改理由无效或过长')
    new = copy.deepcopy(doc)
    if action == 'arrange':
        from .layer_timeline import arrange
        arrange(new,body['command'],reason)
    elif action in ('edit', 'propose'):
        ai = action == 'propose'
        ops = _commands(new, body['ops'], ai)
        rows = _edit(new, ops, ai)
        if ai:
            _require(len(new['proposals']) < 24, '待审提案已满，请先审阅现有提案')
            new['proposals'].append(_proposal(new, ops, reason))
        else:
            _record(new, rows, 'human', reason, ops=ops)
    elif action in ('accept', 'reject'):
        _require(_ident(body['id']), '提案编号无效')
        target = next((p for p in new['proposals'] if p['id'] == body['id']), None)
        _require(target is not None, '提案不存在或已处理')
        if action == 'accept':
            blocked = _conflicts(new, target)
            _require(not blocked, '提案未应用。' + '。'.join(blocked))
            rows = _edit(new, target['ops'], True)
            _record(new, rows, 'ai', target['reason'], ops=target['ops'])
        new['proposals'].remove(target)
    else:
        undo = action == 'undo'
        src, dst = (new['_undo'], new['_redo']) if undo else (new['_redo'], new['_undo'])
        _require(src, '没有可撤销的修改' if undo else '没有可重做的修改')
        change = src.pop()
        new['items'] = _restore(new['items'], change, 'before' if undo else 'after')
        if 'length' in change:
            new['frames']=change['length'][0 if undo else 1]
        if 'timeline' in change:
            meta=change['timeline'][0 if undo else 1]
            if meta is None:
                new.pop('timeline',None)
            else:
                new['timeline']=copy.deepcopy(meta)
        dst.append(change)
    new['version'] += 1
    new['canUndo'] = bool(new['_undo'])
    new['canRedo'] = bool(new['_redo'])
    for proposal in new['proposals']:
        proposal['conflicts'] = _conflicts(new, proposal)
    return new


def public(doc):
    """Return a detached client view without private history or merge baselines."""
    if doc is None:
        return None
    result = {k: copy.deepcopy(v) for k, v in doc.items() if not k.startswith('_') and k != 'proposals'}
    result['proposals'] = [{k: copy.deepcopy(v) for k, v in p.items() if not k.startswith('_')}
                           for p in doc['proposals']]
    return result
