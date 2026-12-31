"""Bridge active timeline coordinates to a single verified camera take."""
from fractions import Fraction
import math

from .layer_track import track
from .layer_occlusion import keep_reveal


def _valid(doc, box):
    w,h=doc['width'],doc['height']
    return (isinstance(box,list) and len(box)==5
            and all(type(x) in (int,float) and abs(x)<=100000 for x in box)
            and 0<=box[0]<=w and 0<=box[1]<=h and 2<=box[2]<=2*w
            and 2<=box[3]<=2*h and abs(box[4])<=360)


def _adjust(doc, row, index, box):
    old=row.get('track')
    if not old or not _valid(doc,box):
        raise ValueError('请先跟踪，再选择有效的校准框')
    # Preserve motion between frames. Propagate a compact, smooth correction
    # a quarter second either side; stop at earlier exact manual keyframes.
    distance=max(2,min(16,round(doc['fps']*.25)))
    out=[list(p) for p in old]
    delta=[box[k]-old[index][k] for k in range(5)]
    delta[4]=(delta[4]+180)%360-180
    out[index]=[*box,1.]
    for direction in (-1,1):
        for d in range(1,distance):
            j=index+direction*d
            if not 0<=j<len(old) or old[j][5]>=1:
                break
            f=.5+.5*math.cos(math.pi*d/distance)
            fixed=[round(old[j][k]+delta[k]*f,4) for k in range(5)]
            fixed[4]=round((fixed[4]+180)%360-180,4)
            if not _valid(doc,fixed):
                break
            out[j][:5]=fixed
    return out


def _follow(doc, files, row, index, seed, visible_arcs=None):
    if not _valid(doc,seed):
        raise ValueError('请先在画面中对准跟踪目标')
    a,b=row['start'],row['end']
    videos=[v for v in doc['items'] if v['kind']=='video' and not v.get('hidden')
            and v['start']<b and v['end']>a]
    if len(videos)!=1 or videos[0]['start']>a or videos[0]['end']<b:
        raise ValueError('跟踪需要一段连贯的可见画面，请在剪点处分割图层')
    video=videos[0]
    ref=video['source']
    meta=doc['media'][ref]
    if meta.get('kind')!='video' or ref not in files:
        raise ValueError('跟踪需要已连接的视频原片')
    dw,dh=doc['width'],doc['height']
    sw,sh=meta.get('width',dw),meta.get('height',dh)
    l,t,w,h=video.get('crop') or [0,0,sw,sh]
    scale=(min if meta.get('fit')=='contain' else max)(dw/w,dh/h)
    dx=(dw-w*scale)/2-l*scale
    dy=(dh-h*scale)/2-t*scale
    raw=[(seed[0]-dx)/scale,(seed[1]-dy)/scale,seed[2]/scale,seed[3]/scale,seed[4]]
    if not (l<=raw[0]<l+w and t<=raw[1]<t+h):
        raise ValueError('跟踪中心位于画面外或留黑区，请移动到实际素材上')
    fps=Fraction(doc['fps']).limit_denominator(100000)
    native=Fraction(meta.get('fps',doc['fps'])).limit_denominator(100000)
    ratio=Fraction(1) if abs(fps-native)<.0001 else native/fps
    offset=video.get('offset',0)+a-video['start']
    positions=[int((offset+i)*ratio) for i in range(b-a)]
    if meta.get('originFrames') and positions[-1]>=meta['originFrames']:
        raise ValueError('跟踪区间超出原片帧数，请缩短图层')
    pivot=positions[index]
    mode='ellipse' if row['kind']=='ring' else 'flow'
    forward_arcs=[] if mode=='ellipse' else None
    backward_arcs=[] if mode=='ellipse' else None
    ahead=track(files[ref],pivot,positions[-1]-pivot+1,raw,mode=mode,preserve_margin=True,visible_arcs=forward_arcs)
    back=(track(files[ref],positions[0],pivot-positions[0]+1,raw,mode=mode,reverse=True,preserve_margin=True,
                visible_arcs=backward_arcs)
          if pivot>positions[0] else [])
    if mode=='ellipse' and visible_arcs is not None:
        visible_arcs.extend(forward_arcs[p-pivot] if p>=pivot else backward_arcs[pivot-p] for p in positions)
    out=[None]*len(positions)
    for indices in (range(index,len(out)), range(index-1,-1,-1)):
        last=seed
        for i in indices:
            n=positions[i]-pivot
            x,y,w,h,angle,confidence=ahead[n] if n>=0 else back[-n]
            box=[round(k,4) for k in [x*scale+dx, y*scale+dy, w*scale, h*scale, angle]]
            if _valid(doc,box):
                last=box
            else:
                confidence=0.
            out[i]=[*last,confidence]
    out[index]=[*seed,1.]
    return out


def follow(doc, files, body):
    """Construct a detached set operation. The caller applies/version-checks it."""
    if (not isinstance(body,dict) or body.get('action') not in ('anchor','track')
            or set(body)-{'action','version','id','frame','box'}):
        raise ValueError('未知跟踪操作')
    row=next((r for r in doc['items'] if r['id']==body.get('id')),None)
    if not row or row['kind'] not in ('ring','overlay') or row.get('locked'):
        raise ValueError('请选择未锁定的标记或画中画图层')
    frame=body.get('frame')
    if type(frame) is not int or not row['start']<=frame<row['end']:
        raise ValueError('请将播放头定位到图层内')
    index=frame-row['start']
    arcs=[]
    if body['action']=='anchor':
        samples=_adjust(doc,row,index,body.get('box'))
    else:
        seed=(row['track'][index][:5] if row.get('track') else
              [row[k] for k in ('x','y','w','h')]+[row.get('rotation',0)])
        samples=_follow(doc,files,row,index,body.get('box',seed),arcs)
    fields={'track':samples}
    if row['kind']=='ring':
        previous=[list(p) for p in row.get('arcs',[])]
        fields['arcs']=keep_reveal(previous,arcs) if arcs else previous
    return dict(op='set',id=row['id'],fields=fields)
