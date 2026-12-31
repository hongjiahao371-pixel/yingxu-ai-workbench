"""Short, ephemeral streams from protected camera originals.

Only the local decoder sees clean pixels. The wire carries an already masked
picture, plus per-picture source PTS for auditing. Nothing is written to disk.
The final curve, timeline grade and all timeline graphics stay GPU-side.
"""
from fractions import Fraction
import re,struct,threading
from . import core,layer_rebuild,layer_compound,layer_store,layer_screen
from .layer_origin import _check

_slots=threading.BoundedSemaphore(2)

def select(spec,meta):
    if (spec.get('mode')!='recipe' or not spec.get('rebuilt') or spec.get('extra')
        or spec.get('color') or spec.get('protected') or not spec.get('master')):return
    r=layer_rebuild.unpack(spec['recipe'])
    if not r or r.get('version')!=2 or set(r)!={'version','width','height','fps','frames','layers'}:return
    n=r['frames']
    if (n!=meta['frames'] or n>360 or (r['width'],r['height'])!=(3840,2160)
        or meta.get('kind')!='video' or (meta['width'],meta['height'])!=(3840,2160)):return
    layer_compound.validate([None],r)
    lut=None
    vary=False
    frames=[]
    for l in r['layers']:
        a,b=l.get('start',0),l.get('end',n)
        if a!=len(frames):return
        if set(l)=={'start','end','hold'} and frames and l['hold']==a-1:
            frames.extend([frames[-1]]*(b-a))
            continue
        if set(l)!={'start','end','src','ids','screen'} or l['src']!=0:return
        screen=l['screen'].copy()
        if (type(screen.get('private'))!=bool or not isinstance(screen.get('masks'),list)
            or set(screen)-{'masks','transform','sharpen','screenGrade','selective','panel','focus','curves','private'}):return
        curve=screen.pop('curves')
        if lut is not None and curve!=lut:vary=True
        if len(curve)!=3 or any(len(c)!=256 or any(type(v)!=int or not 0<=v<=255 for v in c) for c in curve):return
        lut=curve
        frames.extend((k,l['screen'],j) for j,k in enumerate(l['ids']))
    if len(frames)!=n or any(a[0]>b[0] for a,b in zip(frames,frames[1:])):return
    if vary:
        # Per-region LUTs have to precede a held frame. Apply these in the
        # local pass; an identity table then leaves the picture untouched.
        lut=[list(range(256)) for _ in range(3)]
    else:
        stripped={}
        normalized=[]
        last=None
        for f in frames:
            if f is not last:
                last=f
                k,src,j=f
                if id(src) not in stripped:
                    stripped[id(src)]={k:v for k,v in src.items() if k!='curves'}
                current=k,stripped[id(src)],j
            normalized.append(current)
        frames=normalized
    return r,frames,lut

def plans(pid,row):
    from .layer_native import _IDENTITY,_RGB
    doc=row['doc']
    used={i['source']for i in doc['items']if i['kind']=='video'and not i.get('hidden')}
    used.difference_update(i['source']for i in doc['items']if i['kind']=='video' and i.get('protected'))
    for key in sorted(used):
        if not re.fullmatch('[a-zA-Z0-9_-]{1,128}',key):continue
        spec=row.get('origins',{}).get(key,{})
        cfg=select(spec,doc['media'][key])
        if not cfg:continue
        r,frames,lut=cfg
        if abs(r['fps'][0]/r['fps'][1]-doc['fps'])>.001:continue
        yield key,dict(id='screen:'+key,width=3840,height=2160,ids=[f[0] for f in frames],
                       matrices=[_IDENTITY]*len(frames),curves=lut[::-1],color_matrix=_RGB,
                       screenUrl=f'/api/projects/{pid}/layers/stream/{key}/{doc["version"]}')

def _encoder(rate):
    import av
    c=av.CodecContext.create('h264_nvenc','w')
    c.width,c.height=3840,2160
    c.time_base=1/rate
    c.framerate=rate
    c.pix_fmt='nv12'
    c.max_b_frames=0
    c.gop_size=60
    c.colorspace=c.color_primaries=c.color_trc=c.color_range=1
    c.options=dict(preset='p2',tune='ull',rc='constqp',qp='10',zerolatency='1',delay='0',profile='high')
    c.open()
    return c

def _pictures(path,selected,begin,end):
    import av
    from av.video.reformatter import VideoReformatter
    r,frames,_=selected
    rate=Fraction(*r['fps'])
    to_rgb=VideoReformatter()
    to_wire=VideoReformatter()
    from av.codec.hwaccel import HWAccel
    with av.open(str(path),hwaccel=HWAccel('cuda',allow_software_fallback=True),options={'probesize':'1048576','analyzeduration':'250000'}) as h:
        v=h.streams.video[0]
        v.thread_count=4
        v.thread_type='AUTO'
        fps=v.average_rate
        cc=v.codec_context
        _check(v.width==3840 and v.height==2160 and fps and 1<=fps<=120 and
               cc.color_range==cc.color_trc==cc.color_primaries==cc.colorspace==1 and
               v.sample_aspect_ratio in (None,1) and not v.start_time)
        c=_encoder(rate)
        h.seek(int(frames[begin][0]/fps/v.time_base),stream=v,backward=True)
        video=h.decode(v)
        last=-1
        prev=None
        for n in range(begin,end):
            want,screen,j=frames[n]
            while last<want:
                picture=next(video)
                _check(picture.pts is not None and not picture.is_corrupt and not picture.rotation)
                tick=picture.pts*picture.time_base*fps
                last=round(tick)
                _check(abs(tick-last)<.25)
            _check(last==want)
            if frames[n] is not prev:
                im=to_rgb.reformat(picture,format='bgr24',src_colorspace='ITU709',threads=4).to_ndarray()
                safe=layer_screen.process(im,screen,j)
                pic=to_wire.reformat(av.VideoFrame.from_ndarray(safe,format='bgr24'),
                    format='nv12',dst_colorspace='ITU709',threads=4)
                prev=frames[n]
            pic.pts=n-begin
            pic.time_base=c.time_base
            pic.pict_type=0
            packets=c.encode(pic)
            _check(len(packets)==1 and packets[0].pts==n-begin)
            p=packets[0]
            pts=round(picture.pts*picture.time_base*1000000)
            yield struct.pack('<6I',p.size,n,want,pts&0xffffffff,pts>>32,int(p.is_keyframe))+bytes(p)

def feed(pid,key,version,begin,end):
    from contextlib import closing
    with closing(core.connect()) as db:
        db.execute('BEGIN')
        row=layer_store._read(db,pid)
        _check(row and row.get('base')==layer_store._revision(db,pid))
    _check(row['doc']['version']==version and key in dict(plans(pid,row)))
    spec=row['origins'][key]
    plan=select(spec,row['doc']['media'][key])
    _check(0<=begin<end<=len(plan[1]))
    # Hidden and trimmed-out material cannot be requested as an alternate
    # viewport. The client supplies a range, never a mask or transform.
    _check(any(i['kind']=='video' and i.get('source')==key and not i.get('hidden') and
               not i.get('protected') and i.get('offset',0)<=begin and
               end<=i.get('offset',0)+i.get('end',0)-i.get('start',0)
               for i in row['doc']['items']))
    path=layer_rebuild.master(pid,row,spec)
    if not _slots.acquire(timeout=20):return
    try:
        yield from _pictures(path,plan,begin,end)
    finally:
        _slots.release()
