"""Atomic, user-initiated timeline gestures on an isolated layer document.

Groups link timing, never composition order. Sublanes are an organizational
view, so dragging a clip between rows cannot silently change opacity or gain.
"""
from copy import deepcopy
from .layer_doc import (_require, _int, _ident, _string, _protect, _check,
                        _layout, _sync_track, _item, _edit, _record, _MAX_FRAMES)
from .layer_effects import shift_keys

_ARGS = dict(group={'ids'},ungroup={'ids'},move={'ids','delta'},
             lane={'ids','name'},unlane={'ids'},roll={'id','delta'},
             delete={'start','end'},insert={'at','source','offset','length'})


def _metadata(doc):
    return deepcopy(doc.get('timeline',dict(groups=[],lanes=[])))


def _clean(meta,rows,branches):
    live={i['id'] for i in rows}
    def members(ids):
        return [k for key in ids for k in (key,*branches.get(key,())) if k in live]
    for lane in meta['lanes']:
        lane['ids']=members(lane['ids'])
    meta['lanes']=[l for l in meta['lanes'] if l['ids']]
    meta['groups']=[g for g in map(members,meta['groups']) if len(g)>1]
    return meta


def tidy(doc,rows,ops):
    branches={}
    for o in ops:
        if o['op']=='split':
            branches.setdefault(o['id'],[]).append(o['new_id'])
    return _clean(_metadata(doc),rows,branches)


def _free(row):
    _require(not row['locked'],'「'+row['name']+'」已锁定，本次联动未提交')


def _piece(old,start,end,shift,key):
    """Take a surviving half-open interval, then move it on the output grid."""
    _free(old)
    i=deepcopy(old)
    i.update(id=key,start=start,end=end)
    cut=start-old['start']
    if 'offset' in i:
        i['offset']+=cut
    if i['kind']=='overlay':
        # Re-triggering a fade on the new inner edge would create a flash.
        if cut:
            _require(cut>=old['fadeIn'],'剪点位于淡入内，请移至动画边缘')
            i['fadeIn']=0
        if end!=old['end']:
            _require(end<=old['end']-old['fadeOut'],'剪点位于淡出内，请移至动画边缘')
            i['fadeOut']=0
    shift_keys(i,cut)
    if cut or end!=old['end']:
        _sync_track(i,old,{})
    i['start']+=shift
    i['end']+=shift
    _protect(i,[k for k in i if k!='id' and old[k]!=i[k]])
    return i


def _ripple(doc,c):
    insert=c['op']=='insert'
    before=doc['frames']
    if insert:
        a=b=c['at']
        shift=c['length']
        _require(_int(a,0,before) and _int(shift,1,_MAX_FRAMES-before),'插入位置或时长无效')
        _require(_ident(c['source']) and c['source'] in doc['media'] and
                 doc['media'][c['source']]['kind'] in ('image','video'),'请选择项目内的画面素材')
    else:
        a,b=c['start'],c['end']
        _require(_int(a,0,before-1) and _int(b,a+1,before) and b-a<before,'不能删除整条时间线，请缩小范围')
        shift=a-b
    future=dict(doc,frames=before+shift)
    rows=[]
    keys={i['id'] for i in doc['items']}
    number=0
    def uid():
        nonlocal number
        while True:
            number+=1
            key=f'cut-{doc["version"]+1}-{number}'
            if key not in keys:
                keys.add(key)
                return key
    branches={}
    for old in doc['items']:
        l,r,key=old['start'],old['end'],old['id']
        if r<=a:
            rows.append(old)
            continue
        _free(old)
        if l<a:
            rows.append(_piece(old,l,a,0,key))
        if r>b:
            if l<a:
                branches[key]=[uid()]
                key=branches[key][0]
            rows.append(_piece(old,max(l,b),r,shift,key))
    if insert:
        src=c['source']
        shot=_item(future,dict(kind='video',source=src,start=a,end=a+shift,offset=c['offset'],
                               name=doc['media'][src]['name'][:120]),uid())
        _protect(shot,['source','offset','start','end'])
        rows.append(shot)
    for row in rows:
        _check(future,row)
    _layout(rows)
    meta=_clean(_metadata(doc),rows,branches) if doc.get('timeline') else None
    return rows,future['frames'],meta


def _selected(ids,lookup):
    _require(isinstance(ids,list) and ids and len(ids)<=len(lookup)
             and all(_ident(k) and k in lookup for k in ids) and len(set(ids))==len(ids),
             '请选择时间线中的片段')
    return set(ids)


def arrange(doc,c,reason):
    _require(isinstance(c,dict) and isinstance(c.get('op'),str) and c['op'] in _ARGS
             and set(c)==_ARGS[c['op']]|{'op'},'联动编辑参数无效')
    op=c['op']
    frames=doc['frames']
    rows=doc['items']
    by_id={i['id']:i for i in rows}
    if op in ('delete','insert'):
        rows,frames,meta=_ripple(doc,c)
        _record(doc,rows,'human',reason or op,frames=frames,timeline=meta)
        return
    if 'delta' in c:
        delta=c['delta']
        _require(_int(delta,-frames,frames) and delta,'请输入非零的整帧位移')
    meta=_metadata(doc)
    groups=meta['groups']
    if op=='roll':
        key=c['id']
        _require(_ident(key) and key in by_id and by_id[key]['kind']=='video','请选择切点左侧的主画面')
        left=by_id[key]
        right=next((i for i in rows if i['kind']=='video' and i['start']==left['end']),None)
        _require(right,'右侧没有相邻镜头')
        edge=left['end']+delta
        _require(left['start']<edge<right['end'],'滚动修剪须为两侧各保留至少一帧')
        rows=_edit(doc,[dict(op='set',id=key,fields={'end':edge}),
                        dict(op='set',id=right['id'],fields={'start':edge})],False)
        meta=None
    else:
        ids=_selected(c['ids'],by_id)
        if op in ('move','group','ungroup'):
            # A group is indivisible even if the request includes only one member.
            others=[]
            for g in groups:
                if ids.intersection(g):ids.update(g)
                else:others.append(g)
            for key in ids:_free(by_id[key])
            if op=='move':
                rows=[]
                for i in doc['items']:
                    if i['id'] in ids:
                        i=_piece(i,i['start'],i['end'],delta,i['id'])
                        _check(doc,i)
                    rows.append(i)
                _layout(rows)
                meta=None
            elif op=='group':
                _require(len(ids)>1,'编组需要至少两个片段')
                meta['groups']=others+[sorted(ids)]
            else:
                _require(len(others)<len(groups),'所选片段没有编组')
                meta['groups']=others
        else:
            tracks=meta['lanes']
            for key in ids:_free(by_id[key])
            if op=='unlane':
                _require(any(ids.intersection(t['ids']) for t in tracks),'已在默认轨道')
            for t in tracks:
                t['ids']=[k for k in t['ids'] if k not in ids]
            if op=='lane':
                name=c['name']
                kinds={by_id[k]['kind'] for k in ids}
                _require(_string(name,5) and name.strip() and name==name.strip() and
                         not any(x in name for x in '\r\t\n'),'分轨名应为 1 至 5 个字符')
                _require(len(kinds)==1 and kinds<={'label','overlay','music','fx','ring'},
                         '请选择同类图注、叠加、音乐、音效或标记片段')
                kind=kinds.pop()
                track=next((t for t in tracks if t['kind']==kind and t['name']==name),None)
                if track is None:
                    track=dict(kind=kind,name=name,ids=[])
                    tracks.append(track)
                track['ids']=sorted(track['ids']+list(ids))
            meta=_clean(meta,rows,{})
            _require(len(meta['lanes'])<=64,'自定义分轨最多 64 条')
    _record(doc,rows,'human',reason or op,timeline=meta)
