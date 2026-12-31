"""Shot-level finishing. All paths are recovered from the local versioned document.
Read neutral plates after the source recipe, before captions and foreground tracks.
"""
import base64
from contextlib import closing
from functools import lru_cache

from . import layer_rebuild as rb, layer_assembly
from .layer_origin import _check


def lookup(row, key, writable=False):
    shot=next((s for s in row['doc']['items'] if s['id']==key and s['kind']=='video'),None)
    _check(shot is not None,'请选择主视频轨镜头')
    _check(not writable or not shot['locked'],'请先解锁所选画面')
    return shot


def changes(row, patches):
    from .layer_color import normalize
    _check(type(patches)==list and 1<=len(patches)<=24,'一次可调整 1 至 24 个镜头')
    selected={}
    for p in patches:
        _check(type(p)==dict and set(p)=={'id','cfg'} and type(p['id'])==str,'请指定镜头与调色设置')
        lookup(row,p['id'],True)
        _check(p['id'] not in selected,'请勿重复选择镜头')
        selected[p['id']]=normalize(p['cfg'])
    return selected


def base(pid,row,item):
    from copy import deepcopy
    spec=row.get('origins',{}).get(item['source'],{})
    if spec.get('mode')=='recipe':
        return deepcopy(spec)
    # A simple full-frame camera plate needs no 8-bit compound render.
    if spec.get('mode')=='direct':
        from .layer_render import _rate
        ref,m=layer_assembly._media(pid,row,item['source'])
        doc=row['doc']
        n=m['frames']
        if (m['kind']=='video' and 0<n<=54000 and (m['width'],m['height'])==(doc['width'],doc['height'])
                and m.get('originFrames') and m['width']*m['height']<=4096*2160):
            rate=_rate(doc['fps'])
            ids=[min(int(j*m['fps']/doc['fps']+1e-7),m['originFrames']-1) for j in range(n)]
            recipe=dict(version=1,width=doc['width'],height=doc['height'],fps=[rate.numerator,rate.denominator],
                        source_fps=m['fps'],ids=ids,matrices=[[1,0,0,0,1,0]]*n,curves=[list(range(256))]*3)
            return dict(spec,master=ref,recipe=rb.pack(recipe),mode='recipe',depth=10)
    # Direct CFR/non-project fps is converted with the same presentation mapping
    # as a new compound base. The reference always points at the original plate.
    return layer_assembly.adjusted(pid,row,dict(item,locked=False),{'op':'colorBase'})


@lru_cache(maxsize=24)
def _neutral(paths,stamps,packed,idx):
    import cv2
    from . import layer_origin,layer_compound
    r=rb.unpack(packed)
    if r['version']==2:
        feed=layer_compound.frames(list(paths),r,[idx])
    else:
        _check(0<=idx<layer_origin.validate(r),'帧超出原素材')
        r['ids']=[r['ids'][idx]]
        r['matrices']=[r['matrices'][idx]]
        r['blend']=[[0,k,a] for n,k,a in r.get('blend',[]) if n==idx]
        r['rays']=[[start-idx,*rest] for start,*rest in r.get('rays',[])]
        # Random access to 4K HEVC originals can be expensive. Use the same
        # accelerated decode as production when present, then fall back to CPU.
        import av
        try:
            with closing(layer_origin._frames(paths[0],r,True)) as accelerated:
                picture=next(accelerated)
            feed=(p for p in (picture,))
        except (av.FFmpegError,RuntimeError,ImportError,NotImplementedError,AttributeError,ValueError):
            feed=layer_origin._frames(paths[0],r)
    with closing(feed):
        image=next(feed,None)
    _check(image is not None,'缺少有效调色画面')
    h,w=image.shape[:2]
    scale=min(1,1280/w,720/h)
    if scale<1:
        image=cv2.resize(image,(round(w*scale),round(h*scale)),interpolation=cv2.INTER_AREA)
    image.flags.writeable=False
    return image


def source(pid,row,item,n):
    spec=base(pid,row,item)
    paths=tuple(layer_assembly.resolve(pid,row,spec))
    stamps=tuple((p.stat().st_size,p.stat().st_mtime_ns) for p in paths)
    return _neutral(paths,stamps,spec['recipe'],n)


def _jpeg(img,thumb=False):
    import cv2
    if thumb and img.shape[1]>360:
        img=cv2.resize(img,(360,round(360*img.shape[0]/img.shape[1])),interpolation=cv2.INTER_AREA)
    ok,b=cv2.imencode('.jpg',img,[cv2.IMWRITE_JPEG_QUALITY,88 if thumb else 95])
    _check(ok,'无法生成调色对照')
    return 'data:image/jpeg;base64,'+base64.b64encode(b).decode('ascii')


def view(pid,row,body):
    from . import layer_match,layer_color
    from . import layer_live
    if body['action'] in ('colorLive','colorSegment'):return layer_live.live(pid,row,body)
    if body['action']=='colorTrack':return track(pid,row,body)
    preview=body['action']=='colorPreview'
    allowed={'version','action','id','frame','cfg'}|({'detect','subjectIndex'} if preview else {'targets','mode'})
    _check(not set(body)-allowed,'不支持的调色选项')
    item=lookup(row,body.get('id'))
    frame=body.get('frame')
    _check(type(frame)==int and item['start']<=frame<item['end'],'请选择镜头范围内的一帧')
    idx=item['offset']+frame-item['start']
    cfg=body.get('cfg',row.get('origins',{}).get(item['source'],{}).get('color',{}))
    settings=layer_color.normalize(cfg)
    bound=layer_live.bind(pid,base(pid,row,item),settings)
    proc=layer_color.Processor(settings,bound)
    img=source(pid,row,item,idx)
    ref=proc(img,idx)
    if preview:
        idx_m=body.get('subjectIndex')
        alpha=None
        if type(idx_m)==int and 0<=idx_m<len(settings['masks']):
            m=settings['masks'][idx_m]
            if m.get('subject'):alpha=_jpeg(bound(m['subject'],idx))
        return dict(subjectMatte=alpha,before=_jpeg(img),after=_jpeg(ref),matte=_jpeg(proc.matte(img,idx)),
                    face=layer_match.find_face(img) if body.get('detect') else None,
                    version=body['version'],frame=frame)
    targets,mode=body.get('targets'),body.get('mode','auto')
    _check(mode in ('auto','skin','neutral') and type(targets)==list and 1<=len(targets)<=24
        and all(type(i)==str for i in targets) and len(set(targets))==len(targets)
        and item['id'] not in targets,'请另选 1 至 24 个目标镜头')
    results=[]
    for key in targets:
        shot=lookup(row,key,True)
        span=shot['end']-shot['start']-1
        mid=span//2
        ids=[shot['offset']+n for n in (span//5,mid,span*4//5)]
        imgs=[source(pid,row,shot,n) for n in ids]
        r=layer_match.match(ref,imgs,mode)
        changed=layer_color.process(imgs[1],r['cfg'],ids[1])
        results.append(dict(r,id=key,metrics={k:r.get(k) for k in ('before','after')},frame=shot['start']+mid,
                            before=_jpeg(imgs[1],True),after=_jpeg(changed,True)))
    return dict(version=body['version'],results=results)


def track(pid,row,body):
    # Face boxes only. Sample the existing safe plate, never request a raw
    # camera frame behind an internal privacy layer.
    import math
    import cv2
    from . import layer_match,layer_store
    _check(set(body)=={'action','id','frame','version'},'请指定跟随起点')
    shot=lookup(row,body['id'],True)
    _check(type(body['frame'])==int and shot['start']<=body['frame']<shot['end'],'请选中镜头内的帧')
    span=shot['end']-shot['start']
    _check(3<=span<=900,'人脸跟随支持 3 至 900 帧的片段，请先分切')
    points=min(span,45,math.ceil(span/5)+1)
    first=shot['offset']
    ids=sorted(set(first+round(j*(span-1)/(points-1)) for j in range(points)))
    key=shot['source']
    ref=row['files'][key]
    proxy=ref.get('proxy') if isinstance(ref,dict) else None
    cap=None
    if proxy and row['doc']['media'][key]['kind']=='video':
        cap=cv2.VideoCapture(str(layer_store._file(pid,dict(directory=row['directory'],files={key:proxy}),key)))
    boxes=[]
    try:
        for idx in ids:
            img=None
            if cap is not None and cap.isOpened() and cap.set(cv2.CAP_PROP_POS_FRAMES,idx):
                ok,img=cap.read()
                if not ok or abs(cap.get(cv2.CAP_PROP_POS_FRAMES)-1-idx)>.51:img=None
            face=layer_match.find_face(img if img is not None else source(pid,row,shot,idx))
            if face:boxes.append(dict(frame=idx,**face))
    finally:
        if cap is not None:cap.release()
    _check(len(boxes)>=max(3,len(ids)*.77),'未连续检测到清晰人脸，请手动标注关键帧')
    gap=math.ceil(span/(points-1))
    _check(boxes[0]['frame']-first<=gap and ids[-1]-boxes[-1]['frame']<=gap,'镜头首尾缺少人脸，请缩短范围')
    for a,b in zip(boxes,boxes[1:]):
        _check(b['frame']-a['frame']<=3*gap and math.hypot(a['cx']-b['cx'],a['cy']-b['cy'])<.24 and
            .52<b['rx']/a['rx']<1.95,'疑似目标切换或遮挡，请拆分镜头或手动标记')
    def geometry(scale,feather):
        keys=[]
        for j,c in enumerate(boxes):
            a,b=boxes[max(j-1,0)],boxes[min(j+1,len(boxes)-1)]
            vals={k:round((a[k]+4*c[k]+b[k])/6*(scale if k.startswith('r') else 1),6)
                  for k in ('cx','cy','rx','ry')}
            keys.append(dict(frame=c['frame'],angle=0,**vals))
        return dict({k:v for k,v in keys[0].items() if k!='frame'},feather=feather,keys=keys)
    mask=dict(geometry(1.86,66),name='人脸跟随',shape='ellipse',enabled=True,invert=False,
              exposure=.13,shadows=5,opacity=100)
    return dict(region=geometry(1.28,42),mask=mask,samples=len(ids),detected=len(boxes),version=body['version'])
