"""Compare available source moments, sentence windows and intentional sound.
Time on the sequence is in frames (half-open); source intervals are seconds.
Only an explicitly indexed observation can support a semantic match.
"""
import math
import re
from collections import defaultdict

def note(bucket, frame, text, warn=False):
    bucket.append(dict(frame=max(0,int(frame)), text=text, level='review' if warn else 'info'))

def track(title, notes):
    return dict(summary=title, notes=notes)

def finite(x):
    return type(x) in (int,float) and math.isfinite(x)

def dips(segment, n):
    spans=segment.get('dips',[])
    if not isinstance(spans,list) or len(spans)>2:
        raise ValueError('每段可选至多两处音乐收低')
    end=0
    for x in spans:
        if not isinstance(x,list) or len(x)!=3:
            raise ValueError('音乐收低需要起帧、结束帧、相对 dB')
        a,b,g=x
        if not (type(a)==type(b)==int and end<=a<b<=n and finite(g) and -18<=g<=-2):
            raise ValueError('音乐收低区间须有序且不重叠，增益应为 −18 至 −2 dB')
        end=b
    return spans

def bed_envelope(samples, sample_rate, fps, segment):
    """Smooth, unity outside requested dips. No resynthesis or changes to voice."""
    import numpy as np
    if not finite(fps) or fps<=0 or not finite(sample_rate) or sample_rate<=0:
        raise ValueError('帧率或采样率无效')
    envelope=np.ones(samples)
    for a,b,g in dips(segment, sum(x[2] for x in segment['shots'])):
        left=round(a*sample_rate/fps);right=min(samples,round(b*sample_rate/fps))
        n=right-left
        if n<=0:continue
        ramp=min(n//2,round(.095*sample_rate))
        db=np.full(n,float(g))
        if ramp:
            ease=.5-.5*np.cos(np.linspace(0,np.pi,ramp))
            db[:ramp]*=ease
            db[-ramp:]*=ease[::-1]
        envelope[left:right]=10**(db/20)
    return envelope

def choices(assets):
    """Compact material index. No asset paths, model history or timeline decisions."""
    output=[]
    for key,x in assets.items():
        wins=x.get('windows',[])
        observations=x.get('moments',[])
        if not observations and not wins:continue
        parts=[]
        for l,r,text in observations[:4]:
            if x.get('still'):parts.append(str(text)[:60])
            else:parts.append(f'{l:g}~{r:g}秒 {str(text)[:60]}')
        if wins:
            parts.append('画质候选 '+' / '.join(f"{w['start']:.2f}~{w['end']:.2f}" for w in wins[:2]))
        output.append(str(key)+' '+'，'.join(parts))
    return '\n'.join(output)

def selection(spans, assets, fps):
    notes=[]; seen=defaultdict(list);opens=videos=0
    for l,r,obj in spans:
        key,t,_,speed,*_=obj
        asset=assets[key]
        label=asset.get('name',key)
        if asset.get('still'):
            if key in seen:note(notes,l,f'{label} 再次出现，确认是否呼应前文',True)
            seen[key].append((0,0))
            continue
        videos+=1
        end=t+(r-l)*speed/fps
        if any(min(end,b)-max(t,a)>(end-t)*.55 for a,b in seen[key]):
            note(notes,l,f'{label} 大半画面在本段用过，检查动作是否重复',True)
        seen[key].append((t,end))
        at_head=abs(t-asset.get('start',0))<.5/fps
        opens+=int(at_head)
        options=[w for w in asset.get('windows',[]) if w['start']>=asset.get('start',0) and
                 w['start']+(end-t)<=asset.get('end',0)+1e-4 and abs(w['start']-t)>.45]
        observations=[f'{a:g}–{b:g} 秒 {s}' for a,b,s in asset.get('moments',[]) if min(b,end)>max(a,t)]
        if observations:note(notes,l,f'{label} 源 {t:.2f}–{end:.2f} 秒，涉及 '+ '、'.join(observations[:2]))
        if options:
            win=max(options,key=lambda w:w.get('quality',0))
            note(notes,l,f"{label} 当前 {t:.2f} 秒，可比较 {win['start']:.2f} 秒入点。{win.get('reason','先回看主动作')}，需确认主体与动作")
        elif at_head and asset.get('end',0)>end+1:
            note(notes,l,f'{label} 从可用开头进入，比较后续表情、构图和动作起势再决定')
        if speed>1.65:note(notes,l,f'{label} {speed:g} 倍速，请回看人物或动物动作是否突兀',True)
    return track(f'{videos} 个视频镜头，{opens} 个从可用起点进入' if videos else '静态画面，检查景别和阅读时间',notes)

def merge(segments):
    ranges=[]
    for a,b in sorted(segments):
        if b<=a:continue
        if ranges and a<=ranges[-1][1]:ranges[-1][1]=max(ranges[-1][1],b)
        else:ranges.append([a,b])
    return ranges

def timing(u,spans,fps):
    notes=[]; results=[]
    for goal in u.get('beats',[]):
        a,b=goal['range']; name=goal['text']
        if not(type(a)==type(b)==int and 0<=a<b<=u['frames'] and 0<goal.get('min',1)<=b-a):
            raise ValueError('关键句窗口或最低可读时长无效')
        parts=[]
        for l,r,shot in spans:
            k,t,_,v=shot[:4]
            if k not in goal['assets']:continue
            src=goal.get('source_by_asset',{}).get(k)
            if src:
                left=max(l,round(l+(src[0]-t)*fps/v))
                right=min(r,round(l+(src[1]-t)*fps/v))
                if right>left:parts.append((left,right))
            else:parts.append((l,r))
        visible=merge(parts)
        matched=merge((max(a,l),min(b,r)) for l,r in visible)
        covered=sum(y-x for x,y in matched)
        longest=max((y-x for x,y in matched),default=0)
        ok=longest>=goal.get('min',1)
        first=matched[0][0] if matched else None
        onset=min(visible,key=lambda p:abs(p[0]-a))[0]-a if visible else None
        results.append(dict(name=name,range=[a,b],overlap=covered,longest=longest,first=first,onset=onset,ok=ok))
        msg=f'「{name}」{a}–{b} 帧，句内连续 {longest}/{b-a} 帧'
        if not ok:
            if not visible:msg+='，未找到对应实拍区间，可选 '+' / '.join(goal['assets'][:4])
            elif onset<0:msg+=f'，最近入画早 {abs(onset)} 帧，试着后移或延长'
            elif onset>0:msg+=f'，最近入画晚 {onset} 帧，试着提前'
            else:msg+='，给关键画面留出完整停留时间'
        note(notes,a,msg,not ok)
    return dict(summary=f"{sum(m['ok'] for m in results)}/{len(results)} 个关键句达到连续时长" if results else '未指定关键句素材，需实看',
                notes=notes,matches=results)

def sound(u,seg,fps):
    notes=[]; points=seg.get('fx',[]); bed=dips(seg,u['frames'])
    if not all(isinstance(x,(tuple,list)) and len(x)==2 and type(x[0])==int and 0<=x[0]<u['frames'] and isinstance(x[1],str) for x in points):
        raise ValueError('音效帧或类型无效')
    events=[x[2] for x in u.get('events',[])]
    for i,(at,key) in enumerate(sorted(points)):
        warn=False;msg=f'{key} · 第 {at} 帧'
        if i and at-prev<fps*.28:msg+='，与前一提示过近';warn=True
        if any(abs(at-e)<.22*fps for e in events):msg+='，检查与实拍动作声是否叠加';warn=True
        note(notes,at,msg,warn)
        prev=at
    for a,b,g in bed:note(notes,a,f'音乐第 {a}–{b} 帧收低 {g:g} dB，保留口播')
    for h in u.get('sound_intent',[]):
        a,b=h['range']
        if not 0<=a<b<=u['frames']:raise ValueError('声音提示区间无效')
        hits=[name for f,name in points if a<=f<b]
        if h['type']=='quiet':
            lowered=any(max(a,l)<min(b,r) for l,r,_ in bed)
            warn=bool(hits) or (not lowered and bool(seg.get('music',[0])[0]))
            msg='留白，如有音乐可适度收低' if warn else '保留了转折处的留白'
        else:
            relevant=[e for e in hits if not h.get('sounds') or e in h['sounds']]
            warn=not relevant
            msg='可考虑 '+ ' / '.join(h.get('sounds',[]))+'，按画面取舍' if warn else '已安排 '+'、'.join(relevant)
        note(notes,a,h['text']+f' · {a}–{b} 帧，'+msg,warn)
    return track(f'{len(points)} 个可选音效，{len(bed)} 处音乐动态，{len(events)} 个已标动作',notes)

def inspect(u,s,assets,fps):
    spans=[];t=0
    for item in s['shots']:
        spans.append((t,t+item[2],item))
        t+=item[2]
    return dict(selection=selection(spans,assets,fps),timing=timing(u,spans,fps),sound=sound(u,s,fps))

def feedback(craft):
    return ' '.join(f"{label} {i['frame']}f {i['text']}" for k,label in
                    [('selection','选镜'),('timing','时机'),('sound','声音')]
                    for i in [n for n in craft[k]['notes'] if n['level']=='review'][:4])

def project(p,section,selected,a,b,records):
    """Native project view. Observations are suggestions, never inferred from filenames."""
    fps=p['fps']; assets={};spans=[];times=[]; sounds=[]; points=[]
    design=p.get('sound_design') or {}
    for x in selected:
        asset=x['asset']; s=x['scene']; k=asset['id']
        l=max(a,x['start']);r=min(b,x['end'])
        rate=s.get('speed',1)
        t=s.get('source_in',0)+(l-x['start'])*rate/fps
        assets[k]=dict(name=asset.get('name',k)[:48],start=0,end=asset.get('duration') or 0,still=asset.get('kind')=='image',
                       moments=[[z['start'],z['end'],z['observation'][:60]] for z in records if z['asset']==k][:8])
        spans.append((l-a,r-a,[k,t,r-l,rate]))
        for cue in design.get('cues',[]):
            if cue.get('scene_id') and cue['scene_id']==s.get('id'):
                at=x['start']+round(cue['offset']*fps)
                if a<=at<b:points.append((at-a,cue['type']))
    for start,typ in points:note(sounds,start,f'{typ} · 核听与画面的同步')
    for c in section.get('review_checks',[]):
        left=max(0,round(c['start']*fps)-a);right=min(b-a,round(c['end']*fps)-a)
        if right<=left:continue
        longest=max((min(r,right)-max(l,left) for l,r,_ in spans),default=0)
        note(times,left,f'{c["kind"]} · 最长连续镜头 {max(0,longest)}/{right-left} 帧。{c["prompt"]}',longest<min(right-left,fps*.65))
    for c in p.get('captions',[]):
        start=round(c['start']*fps)-a
        if not 0<=start<b-a:continue
        t=c.get('text','')
        if re.search('但其实|遗憾|生病|失去|可惜|难过|病史|然而',t):
            note(sounds,start,'情绪转折，核听是否需要轻收配乐，让原声说完',any(abs(k-start)<fps*.5 for k,_ in points))
        elif re.search('成功|收到|推送|完成|提示|终于|结果',t):
            note(sounds,start,'结果出现时可跟随现场声或轻提示，已有声音避免叠加')
    if not times:note(times,0,'检查关键动作进入与退出的时机，未指定实拍对应关系')
    if not sounds:note(sounds,0,'回听环境声与口播。外部混音中的声音点无法从时间线拆出')
    return dict(selection=selection(spans,assets,fps),timing=track(f'{len(spans)} 镜，按口播区间回看',times),
                sound=track(f'{len(points)} 个可定位的时间线音效',sounds))
