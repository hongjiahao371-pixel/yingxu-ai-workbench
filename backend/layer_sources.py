"""Convert a regular timeline or compact director cut to native layers."""
from __future__ import annotations
import copy
from pathlib import Path

import numpy as np
import soundfile as sf
from . import render


def intervals(points):
    if len(points)==0:
        return
    start=prev=int(points[0])
    for i in points[1:]:
        if int(i)>prev+1:
            yield start,prev+1
            start=int(i)
        prev=int(i)
    yield start,prev+1


def layout(p):
    w,h,fps = p['width'],p['height'],p['fps']
    total=sum(s['frames'] for s in p['scenes'])
    if not total:
        raise ValueError('请先在剪辑工作台生成镜头时间线')
    if p.get('production'):
        raise ValueError('当前版本支持普通镜头时间线和自动导演工程。精剪制作计划请继续使用原编辑页。')
    plate=copy.deepcopy(p)
    scripted=p.get('revision_inputs') or {}
    plan=scripted.get('decision') or {}
    segments=plan.get('segments',[])
    schema=scripted.get('schema') or {}
    gfx=set(p.get('director_text_layers') or [])
    linked=bool(gfx and segments)
    if linked and [x[2] for s in segments for x in s['shots']] != [s['frames'] for s in p['scenes']]:
        raise ValueError('图文与原剪点不相符，请先在原工程核对自动剪辑版本')
    items,notes,cues=[],[],[]
    scale=min(w/1920,h/1080)
    def text(kind,start,end,string,x,y,size,accent,focus=(),color='#FFFFF8'):
        if not string or end<=start:
            return
        string=' '.join(str(string).splitlines()).strip()
        if not string:
            return
        if len(string)>80:
            raise ValueError('单条文字超过 80 字，请先在原稿中分句')
        size=max(12,min(round(scale*size),int(w*.9/max(1,len(string)))))
        items.append(dict(id=f'{kind}-{len(items):04}',kind=kind,name=string[:24],
                          text=string,x=round(x),y=round(y),size=size,color=color,
                          accent=accent,focus=list(focus)[:3],start=start,end=end))
    pos=0
    for ix,sc in enumerate(plate['scenes']):
        end=pos+sc['frames']
        name=sc.get('note') or next((a['name'] for a in p['assets'] if a['id']==sc['asset_id']), '镜头')
        items.append(dict(kind='video',id=f'v-{ix:04}',name=str(name)[:40],start=pos,end=end,
                          source='plate',offset=pos,locked=bool(sc.get('locked'))))
        if linked:
            sc['overlays']=[o for o in sc.get('overlays',[]) if o.get('asset_id') not in gfx]
        if sc.get('overlays') or sc.get('hero_titles'):
            notes.append('画中画和人物后置特效保留在画面底片内。')
        for lab in sc.get('labels') or []:
            a=max(pos,pos+round(lab.get('start',0)*fps))
            b=min(end,pos+round(lab.get('end',sc['frames']/fps)*fps))
            size=46*lab.get('size',1)
            for j,key in enumerate(('primary','secondary')):
                text('label',a,b,lab.get(key,''),lab.get('x',.5)*w,min(h,lab.get('y',.16)*h+j*size*1.8*scale),
                     size*(1 if not j else .83),'#53E0BE',color=lab.get(key+'_color') or '#FFFFF8')
        if not sc.get('labels') and sc.get('title'):
            text('label',pos,end,sc['title'],w*.5,h*.16,48,'#53E0BE')
        sc['labels']=[]
        sc['title']=''
        pos=end
    plate['caption_suppression']=[[0,total/fps]]
    pos=0
    if linked:
        for j,seg in enumerate(segments):
            n=sum(shot[2] for shot in seg['shots'])
            style=(plan.get('section_styles') or [plan]*len(segments))[j]
            accent=style.get('accent','#FFE455')
            cues.append((pos,pos+n,accent,seg.get('focus') or []))
            for a,b,corner,fmt,string in seg.get('labels',[]):
                size=54 if fmt=='number' else 44
                pad=max(.16,min(.41,(len(string)*size/2+115)*scale/w))
                px=w*(pad if corner.endswith('L') else 1-pad if corner.endswith('R') else .5)
                py=h*(.46 if corner.startswith('M') else .15)
                text('label',pos+a,pos+b,string,px,py,size,accent)
            if j<len(schema.get('units',())):
                from .tutorial_region import cue
                unit=schema['units'][j]
                if unit.get('tutorial_hints'):
                    outlines={}
                    for f in range(n):
                        points=cue(schema,unit,seg,f)
                        if points and len(points)>1:
                            outlines[f]=np.array(points)
                    for a,b in intervals(sorted(outlines)):
                        samples=[outlines[f] for f in range(a,b)]
                        rects=[np.r_[r.min(0),r.max(0)] for r in samples]
                        l,t,r,bottom=np.median(rects,axis=0)*[w/1920,h/1080,w/1920,h/1080]
                        if min(r-l,bottom-t)<12:
                            continue
                        items.append(dict(kind='ring',id=f'r-{j}-{a}',name='区域示意',start=pos+a,end=pos+b,
                                x=round((l+r)/2),y=round((t+bottom)/2),w=round(r-l),h=round(bottom-t),
                                size=max(2,round(6*scale)),color='#5DF7DC',
                                track=[[round((x1+x2)*w/3840), round((y1+y2)*h/2160),
                                        round((x2-x1)*w/1920),round((y2-y1)*h/1080),0,1]
                                       for x1,y1,x2,y2 in rects]))
                        notes.append('已按帧迁移原区域轮廓，必要时可校准。')
            pos+=n
    previous=0
    for cap in p.get('captions',[]):
        a,b=round(cap['start']*fps),min(total,round(cap['end']*fps))
        if not linked and any(x<=a/fps and b/fps<=y for x,y in p.get('caption_suppression',[])):
            continue
        if a<previous:
            raise ValueError('原字幕有重叠，请先校准字幕时间')
        previous=b
        accent,focus=next(((color,hi) for left,right,color,hi in cues if left<=a<right),('#FFDA5D',[]))
        size=68 if linked else (p.get('caption_size') or 48)/scale
        text('caption',a,b,cap['text'],w/2,h*.872,size,accent,[v for v in focus if v in cap['text']])
    return plate,items,[(a,b) for a,b,*_ in cues] or [(0,total)],list(dict.fromkeys(notes))

def _read(path):
    x,sr=sf.read(str(path),always_2d=True,dtype='float32')
    if sr!=48000 or x.shape[1]!=2:
        raise ValueError('分轨需为 48 kHz 双声道')
    return x


def prepare(p,folder,task,stems=None):
    """stems is a trusted local import, never paths supplied by web clients."""
    folder=Path(folder)
    folder.mkdir(parents=True,exist_ok=True)
    plate,items,spans,notes=layout(p)
    fps=p['fps']
    total=sum(x['frames'] for x in p['scenes'])
    plate_path=render.render_project(p['id'],task,quality='high',layer_plate=(plate,folder))
    paths={'plate':plate_path.name}
    return finish(p,folder,task,stems,items,spans,notes,paths,{},False)


def finish(p,folder,task,stems,items,spans,notes,paths,library,direct):
    fps=p['fps']
    total=sum(x['frames'] for x in p['scenes'])
    task.update(79,'建立独立音轨')
    if stems:
        tracks={k:_read(stems[k]) for k in ['voice','music','fx']}
    else:
        mix=render.audio_mix(p,task,folder)
        if p.get('audio_mode')=='mixed' or p.get('listening'):
            notes.append('源工程只有总混音或含试听窗口，按一条音轨保留，无法单独调整配乐。')
            tracks={'mix':_read(mix)}
        else:
            tracks={k:_read(folder/f'stem_{role}.wav') for k,role in
                    [('voice','voice'),('source','clip'),('music','music'),('fx','sfx')]}
            notes.append('口播、同期声、音乐和音效分轨来自旧版最终响度处理之前。')
    for key,raw in tracks.items():
        if not np.any(raw):
            continue
        name={'voice':'口播','music':'配乐','fx':'音效','source':'同期声','mix':'原始总混音'}[key]
        role={'mix':'voice','source':'fx'}.get(key,key)
        count=round(total*48000/fps)
        if abs(len(raw)-count)>1600 or not np.isfinite(raw).all():
            raise ValueError('分轨长度或采样错误')
        clean=np.pad(raw[:count],((0,max(0,count-len(raw))),(0,0)))
        if np.max(abs(clean))>1.0001:
            raise ValueError('分轨超出峰值范围，请先在原工程降低音量')
        sf.write(folder/f'{key}.wav',clean,48000,subtype='PCM_24')
        paths[key]=key+'.wav'
        slots=spans
        if key=='fx':
            mask=np.any(abs(clean)>1e-6,axis=1)
            edges=np.round(np.arange(total)*48000/fps).astype(int)
            active=np.logical_or.reduceat(mask,edges)
            active=active|np.r_[False,active[:-1]]|np.r_[active[1:],False]
            slots=list(intervals(np.flatnonzero(active))) or spans
        for n,(a,b) in enumerate(slots):
            items.append(dict(id=f'{key}-{n+1}',kind=role,name=f'{name} {n+1}',source=key,offset=a,
                              start=a,end=b,gain=0,locked=role=='voice'))
    media={k:dict(name='画面底片' if k=='plate' else k,frames=total,kind='video' if k=='plate' else 'audio',
                  url=f'/api/projects/{p["id"]}/layers/files/{folder.name}/{k}') for k in paths if k not in library}
    media.update(library)
    task.update(94,'核对剪点、字幕和音轨')
    return dict(width=p['width'],height=p['height'],fps=fps,frames=total,media=media,items=items,direct=direct),paths,notes
