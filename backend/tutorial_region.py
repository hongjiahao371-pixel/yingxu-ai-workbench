"""Reproject a measured area with the same centered crop and ease used by render."""
from math import pi,cos,sin,isfinite,radians
from bisect import bisect_right


def outline(track,second,zoom=1.,amount=1.,output=(1920,1080)):
    points=track.get('ellipses',[])
    if not points or not 0<amount<=1 or not isfinite(second) or not 1<=zoom<=4:return []
    w,h=track['size']
    if w<=0 or h<=0 or abs(w/h-output[0]/output[1])>.001:return []
    if any(len(p)!=6 or not all(isfinite(x) for x in p) for p in points):return []
    times=[p[0] for p in points]
    if any(b<=a for a,b in zip(times,times[1:])):return []
    if second<times[0]-.26 or second>times[-1]+.26:return []
    idx=bisect_right(times,second)
    a,b=points[max(idx-1,0)],points[min(idx,len(points)-1)]
    if b[0]-a[0]>.55:return []
    frac=(second-a[0])/(b[0]-a[0]) if b[0]!=a[0] else 0.
    x,y,rx,ry,angle=[u+frac*(v-u) for u,v in zip(a[1:],b[1:])]
    if min(rx,ry)<=0 or abs(a[-1]-b[-1])>30:return []
    angle=radians(angle)
    line=[]
    for i in range(1+round(180*amount)):
        t=2*pi*i/180-pi/2
        u=x+rx*cos(t)*cos(angle)-ry*sin(t)*sin(angle)
        v=y+rx*cos(t)*sin(angle)+ry*sin(t)*cos(angle)
        px=round(((u/w-.5)*zoom+.5)*output[0])
        py=round(((v/h-.5)*zoom+.5)*output[1])
        if px<0 or py<0 or px>=output[0] or py>=output[1]:return []
        line.append((px,py))
    return line


def cue(cfg,unit,segment,frame):
    if unit.get('locked') or segment.get('locked'):return []
    start=0
    for key,t,n,v,motion,tr in segment['shots']:
        if start<=frame<start+n:
            asset=cfg['assets'][key]
            reg=asset.get('tracked_region')
            if not reg or asset.get('locked') or not any(h.get('start',0)<=frame<h.get('end',0)
                       and reg.get('role') in h.get('roles',[]) for h in unit.get('tutorial_hints',[])):return []
            k=frame-start
            if k<(6 if tr!='cut' else 1) or k>=n-2:return []
            ease=.5-.5*cos(pi*k/max(1,n-1))
            zoom={'tight':1.13,'in':1+.069*ease,'out':1+.069*(1-ease),'still':1}.get(motion)
            if zoom is None:return []
            return outline(reg,t+k*v/cfg['fps'],zoom,min(1,(k+1)/12))
        start+=n
    return []
