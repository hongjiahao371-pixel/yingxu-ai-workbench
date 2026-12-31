"""Compile raw-frame observations separately from the editor's proposals.
Only declared subjects and authorised source IDs can influence a cut.
"""
from copy import deepcopy
from statistics import median, mean
import math

def regions(rows, predicate, gap=0):
    out=[]
    for j,r in enumerate(rows):
        if not predicate(r):continue
        if out and j<=out[-1][1]+gap:out[-1][1]=j+1
        else:out.append([j,j+1])
    return out

def subject_span(rows,query,end):
    """Find sustained visual support for an explicit positive/negative pair.
    Differences are cosine margins, not probabilities. No result is not a veto.
    """
    group,yes,no=query[:3];threshold=query[3] if len(query)>3 else .016
    if len(rows)<4 or not all({yes,no}<=set(r.get('scores',{}).get(group,{})) for r in rows):return
    def supports(r):
        s=r['scores'][group]
        return s[yes]>=.245 and s[yes]-s[no]>=threshold and r['quality']>=55
    spans=regions(rows,supports,gap=1)
    candidates=[]
    for a,b in spans:
        start=rows[a]['t'];stop=rows[b]['t'] if b<len(rows) else end
        if b-a>=4 and stop-start>=.54 and mean(supports(x) for x in rows[a:b])>=.72:
            candidates.append((start,stop))
    if candidates:return list(max(candidates,key=lambda p:p[1]-p[0]))

def describe(report,query=None,end=None):
    rows=report.get('rows',[])
    if len(rows)<3:return {}
    dt=median(b['t']-a['t'] for a,b in zip(rows,rows[1:]))
    if not .001<dt<=.55:return {}
    stop=min(rows[-1]['t']+dt,end) if end else rows[-1]['t']+dt
    def at(k):return round(rows[k]['t'] if k<len(rows) else stop,3)
    def edge(r):
        box=r.get('subject')
        if not box or r['motion']<.055:return False
        x,y,w,h=box
        return w*h>.26 and min(x,y,1-x-w,1-y-h)<.012
    activity=[[at(a),at(b)] for a,b in regions(rows,lambda r:r['motion']>=.014 and r['drift']<.04,gap=1)
              if b-a>=2 and at(b)-at(a)>.16]
    crowded=[[at(a),at(b)] for a,b in regions(rows,edge,gap=1) if b-a>=3]
    soft=[[at(a),at(b)] for a,b in regions(rows,lambda r:r['quality']<65) if b-a>=2]
    d=dict(samples=len(rows),step=round(dt,4),activity=activity,edge=crowded,soft=soft)
    if query:
        span=subject_span(rows,query,stop)
        if span:
            d.update(supported=[round(v,3)for v in span],query=list(query))
    return d

def enrich(schema,probes,queries=None):
    """Optional visual refinement. Never expand an approved range or add an asset."""
    out=deepcopy(schema);queries=queries or {}
    for k,v in out['assets'].items():
        if v.get('still') or k not in probes:continue
        info=describe(probes[k],queries.get(k),v['end'])
        if info:v['visual']=info
    for u in out['units']:
        if u.get('locked'):continue
        for g in u.get('beats',[]):
            for k in g.get('visual_check',[]):
                if k not in g['assets']:continue
                span=out['assets'][k].get('visual',{}).get('supported')
                if not span:continue
                a,b=g.get('source_by_asset',{}).get(k,[out['assets'][k]['start'],out['assets'][k]['end']])
                l=max(a,span[0]);r=min(b,span[1])
                if r-l>=.45:g.setdefault('source_by_asset',{})[k]=[l,r]
    return out

def hints(assets):
    lines=[]
    for k,item in assets.items():
        data=item.get('visual')
        if not data:continue
        parts=[]
        for name,label in [('activity','局部动作'),('edge','大幅运动触边'),('soft','细节偏弱')]:
            if data[name]:
                parts.append(label+' '+' / '.join(f'{a:g}–{b:g}' for a,b in data[name][:3]))
        if data.get('supported'):
            a,b=data['supported'];parts.append('视觉候选「'+data['query'][1]+f'」 {a:g}–{b:g}')
        if parts:lines.append(k+' '+'，'.join(parts))
    return '\n'.join(lines)

def _cost(u,row,spans,assets,fps):
    if not u.get('visual_timing'):return (0,0)
    loss=0;crop=0
    for m,g in zip(row['craft']['timing']['matches'],u.get('beats',[])):
        a,b=g['range']
        # A lead-in shorter than 0.2s and a small tail are normal. Penalise
        # conspicuous mistiming, without chasing a one-frame optimum.
        if m['onset'] is not None and g.get('snap',True):
            loss+=min(round(.65*fps),max(0,abs(m['onset'])-round(.2*fps)))
        loss+=max(0,round(.92*(b-a))-m['longest'])
    for a,b,x in spans:
        k,t,n,v,mv,tr=x
        if k in {z[0] for z in u.get('events',[])}:continue
        info=assets[k].get('visual',{})
        if not info:continue
        for flag in ('edge','soft'):
            for lo,hi in info[flag]:
                overlap=max(0,min(t+n*v/fps,hi)-max(t,lo))
                crop+=round(overlap*fps/v)*(2 if mv=='tight' else 1)
    return (loss,max(0,crop-round(.24*fps)))

def variants(config,u,seg,spans):
    """Offer joint timing trims. Preserve source continuity and shot count."""
    if not u.get('visual_timing') or u.get('events'):return
    fps=config['fps'];minlen=config.get('min_frames',1);assets=config['assets']
    orig=seg['shots']
    for j,(a,b,x) in enumerate(spans):
        k,t,count,v,mv,tr=x
        info=assets[k].get('visual',{})
        if info:
            for l,r in info['edge']+info['soft']:
                if min(t+count*v/fps,r)-max(l,t)<.2:continue
                for rate in dict.fromkeys([v,max(.7,round(v*.8,3))]):
                    if rate>v:continue
                    for pos in [max(assets[k]['start'],l-count*rate/fps),r,assets[k]['start']]:
                        if pos+count*rate/fps>assets[k]['end']+1e-6:continue
                        new=deepcopy(orig)
                        new[j][1]=round(pos,6);new[j][3]=rate
                        if mv=='tight':new[j][4]='still'
                        yield new,a,f'{k} 调整至 {pos:.2f} 秒、{rate:g} 倍，避开主体触边或细节下降'
        for g in u.get('beats',[]):
            if k not in g['assets'] or not g.get('snap',True):continue
            l,r=g['range']
            if b<=l or a>=r:continue
            # Only adjacent cuts may move. Extra time may come from the other
            # side of the same source, never by holding or looping a frame.
            if abs(a-l)>1.5*fps or abs(b-r)>2*fps:continue
            for left,right in [(l,r),(l,b),(a,r)]:
                if not j and left!=0 or j==len(orig)-1 and right!=u['frames']:continue
                if left==a and right==b:continue
                new=deepcopy(orig)
                if j:new[j-1][2]+=left-a
                if j+1<len(orig):
                    nxt=new[j+1];nxt[2]+=b-right
                    if not assets[nxt[0]].get('still'):
                        nxt[1]=round(max(assets[nxt[0]]['start'],nxt[1]+(right-b)*nxt[3]/fps),6)
                new[j][2]=right-left
                if any(y[2]<minlen for y in new):continue
                for y in new[max(0,j-1):j+2]:
                    lib=assets[y[0]]
                    if lib.get('still'):continue
                    maxrate=math.floor((lib['end']-lib['start'])*fps*10000/y[2])/10000
                    if maxrate<max(.6,y[3]*.8):break
                    y[3]=min(y[3],maxrate)
                    y[1]=round(max(lib['start'],min(y[1],lib['end']-y[2]*y[3]/fps)),6)
                else:yield new,left,f'「{g["text"]}」前后联动修剪，{k} 从 {a}–{b} 调至 {left}–{right} 帧'
