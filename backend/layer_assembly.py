"""Human-only compound inspector. A change creates a new source, never modifies
a referenced shot or a historic recipe. Client input cannot name local files.
"""
from copy import deepcopy
import math
from . import layer_rebuild as rb,layer_native
from .layer_origin import _check

def references(spec):
    return [spec['master'],*spec.get('extra',[])]

def resolve(pid,row,spec):
    return [rb.master(pid,row,dict(master=f)) for f in references(spec)]

def summary(r,names):
    layers=[]
    for i,l in enumerate(r['layers']):
        has='src' in l
        priv=l.get('screen',{}).get('private') or l.get('protected')
        name=names[l['src']] if has else ('采样图解' if 'diagram' in l else '相册底布' if 'linen' in l else '安全停留' if 'hold' in l else '局部遮罩' if 'mask' in l else '图形标注')
        mode='mask' if l.get('userMask') else 'source' if has and not priv and 'device' not in l else ''
        if 'diagram' in l and l['diagram']['type'] in ('detect','wait','reticle'):mode='title'
        layers.append(dict(index=i,name=str(name)[:120],start=l.get('start',0),end=l.get('end',r['frames']),
                     mode=mode,edit=l.get('edit',{}),protected=bool(priv),user=bool(l.get('user')),
                     title=l.get('diagram',{}).get('title',''),curve=bool(mode=='source' and l.get('ids') and len(l['ids'])>2 and 'screen' not in l),
                     box=l.get('box') if l.get('userMask') else None))
    return dict(layers=layers,frames=r['frames'])

def store(spec,r,names):
    spec.update(recipe=rb.pack(r),parts=summary(r,names),names=names,mode='recipe')
    return spec

def _num(value,lo,hi):
    _check(type(value) in (int,float) and lo<=value<=hi,'合成参数越界')
    return value

def _media(pid,row,key):
    from .layer_store import _file
    _check(isinstance(key,str) and key in row['files'],'找不到工程内的素材')
    m=row['doc']['media'][key]
    _check(m['kind'] in ('video','image'),'请选择照片或视频')
    f=row['files'][key]
    path=_file(pid,row,key)
    ref=dict(bundled=f['bundled'],bytes=path.stat().st_size) if isinstance(f,dict) and f.get('bundled') else layer_native.reference(path)
    return ref,m

def adjusted(pid,row,shot,patch):
    _check(type(patch)==dict and not shot['locked'],'请选择未锁定的镜头')
    key=shot['source']
    spec=deepcopy(row['origins'].get(key,{}))
    doc=row['doc']
    if not spec.get('parts'):
        if spec.get('mode')=='recipe':
            base=rb.unpack(spec['recipe'])
            _check(base['version']==1)
            n=len(base['ids'])
            l=dict(src=0,subrecipe=base,ids=list(base['ids']))
        else:
            _check(spec.get('mode')=='direct' or patch.get('op')=='colorBase','仅支持原片、相册或可重建的镜头')
            ref,m=_media(pid,row,key)
            n=m['frames']
            _check(n<=(54000 if patch.get('op')=='colorBase' else 1800),'请使用较短的源视频')
            spec['master']=ref
            l=dict(src=0,fit=m.get('fit','cover'))
            if m['kind']=='video':l['ids']=[min(int(j*m['fps']/doc['fps']),m['originFrames']-1) for j in range(n)]
        from .layer_render import _rate
        rate=_rate(doc['fps'])
        r=dict(version=2,frames=n,width=doc['width'],height=doc['height'],fps=[rate.numerator,rate.denominator],layers=[l])
        spec.update(names=[spec['source']],extra=[],notes='原片与独立合成层')
    else:
        r=rb.unpack(spec['recipe'])
    names=spec['names']
    layers=r['layers']
    op=patch.get('op')
    if op=='colorBase':return store(spec,r,names)
    if op in ('add','mask'):
        _check(len(layers)<48,'最多 48 层')
        first,last=shot['offset'],shot['offset']+shot['end']-shot['start']
        if op=='mask':
            layers.append(dict(mask='pixelate',strength=48,userMask=True,user=True,box=[r['width']//4,r['height']//4,r['width']//2,r['height']//2],start=first,end=last))
        else:
            ref,m=_media(pid,row,patch.get('source'))
            l=dict(src=len(names),user=True,start=first,end=last,box=[round(r['width']*.60),round(r['height']*.06),round(r['width']*.36),round(r['height']*.36)])
            if m['kind']=='video':
                _check(m['frames']>=last-first,'叠加视频的时长不足')
                l['ids']=[min(int(j*m['fps']/doc['fps']),m['originFrames']-1) for j in range(last-first)]
            spec.setdefault('extra',[]).append(ref)
            names.append(m['name'])
            layers.append(l)
    else:
        idx=patch.get('index')
        _check(type(idx)==int and 0<=idx<len(layers),'无效图层')
        entry=summary(r,names)['layers'][idx]
        _check(entry['mode'] and not entry['protected'],'保护层不可修改')
        l=layers[idx]
        if op=='remove':
            _check(entry['user'],'仅可删除自己添加的图层')
            layers.pop(idx)
            if 'src' in l:
                del spec['extra'][l['src']-1]; del names[l['src']]
                for other in layers:
                    if other.get('src',-1)>l['src']:other['src']-=1
        elif op=='set' and entry['mode']=='mask':
            from .layer_compound import _quad
            box=_quad(patch.get('box'));x,y,w,h=box
            _check(0<=x<=r['width']-w and 0<=y<=r['height']-h,'请把遮罩保持在画面内')
            l['box']=list(box)
        elif op=='set' and entry['mode']=='title':
            t=patch.get('title')
            _check(type(t)==str and 0<len(t.strip())<=16 and t.isprintable(),'标题限 1 至 16 字')
            l['diagram']['title']=t
        elif op=='set' and entry['mode']=='source':
            ed=patch.get('edit')
            _check(type(ed)==dict and set(ed)<={'dx','dy','zoom','opacity','speed','tail'},'不支持的合成属性')
            values={k:_num(v,*dict(dx=(-8192,8192),dy=(-8192,8192),zoom=(.1,2),opacity=(0,1),speed=(.1,1),tail=(.1,1))[k]) for k,v in ed.items()}
            if 'speed' in ed or 'tail' in ed:
                _check(entry['curve'],'此图层不支持变速')
                ids=l.setdefault('originalIds',l['ids'])
                # Linear speed ramp, frame-addressed. Do not read past the original cut.
                start=values.get('speed',1);end=values.get('tail',1)
                l['ids']=[ids[round(j*start+(end-start)*j*j/(2*(len(ids)-1)))] for j in range(len(ids))]
                if 'subrecipe' in l:
                    _check(not l['subrecipe'].get('blend') and not l['subrecipe'].get('rays'),'叠化或带图形的镜头不可重定时')
                    l['subrecipe']['ids']=l['ids']
            l['edit']=values
        else:raise ValueError('图层不支持此项修改')
    return store(spec,r,names)
