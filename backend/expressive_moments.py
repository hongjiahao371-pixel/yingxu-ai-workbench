"""Visible expression intervals. Positive evidence only, independent of pixel motion.

assets[k].expressions is a list of observed {kind,start,end,text,samples,
confidence,peak?}. Seconds are source-relative and half-open. Source photos
have start=end=0. A peak marks the distinctive part of an action and cannot
be satisfied by the lead-in alone. Observations are not emotional diagnoses.
"""
from math import isfinite
from .auto_director import spans
from .opening_review import _interval


# Only explicit subject observations count. A long optical-flow run is never eye contact.
_FIRST = {'eye_contact':4.45, 'portrait':2.1, 'turn':2.85, 'play':3.35,
          'groom':2.55, 'sleep':2.15, 'rest':1.18, 'approach':2.25,
          'interaction':2.75, 'held':2.1, 'feeding':1.6, 'drinking':2.15,
          'leave':1.1, 'smile':3.6, 'laugh':3.8, 'surprise':3.8, 'reaction':3.25}
_DUR = {'tongue':.10, 'eye_contact':.40, 'turn':.45, 'play':.72, 'held':.9,
        'recovery':.7, 'sleep':.7, 'feeding':.6}
_LIFE = {'sleep':1., 'groom':.92, 'play':.85, 'rest':.55, 'portrait':.55,
         'eye_contact':.7, 'turn':.62, 'smile':.85, 'laugh':.9,
         'reaction':.85, 'surprise':.75, 'interaction':.65}
_STATIC = {'sleep','rest','portrait','held','feeding','recovery','eye_contact','smile'}


def _number(v):
    return type(v) in (int,float) and isfinite(v)


def _observe(cfg, seg, fps):
    for i,(l,r,x) in enumerate(spans(seg['shots'])):
        k,t,n,v=x[:4]
        a=cfg['assets'][k]
        still=bool(a.get('still'))
        # Ignore the frames most heavily covered by an entrance transition.
        trans=x[5] if len(x)>5 else 'cut'
        visible=l+({'fade':3,'snap':2}.get(trans,0))
        for item in a.get('expressions',()) or ():
            if not isinstance(item,dict):continue
            kind=item.get('kind')
            if not isinstance(kind,str) or kind not in (*_FIRST,'tongue','recovery'):continue
            c=item.get('confidence',1.)
            if not _number(c) or not .55<=c<=1:continue
            if still:
                if kind not in _STATIC:continue
                start,end=visible,r
                left=right=0.
                c*=.72 if kind=='eye_contact' else .96
            else:
                samples=item.get('samples',0)
                if type(samples)!=int or samples<2:continue
                lo,hi=item.get('start'),item.get('end')
                if not _number(lo) or not _number(hi) or hi<=lo:continue
                low,high=a.get('subject_range',(a.get('start',0),a.get('end',hi)))
                left=max(lo,low,t);right=min(hi,high,t+n*v/fps)
                if right<=left:continue
                b,e=_interval(x,fps,left,right)
                start,end=max(visible,l+b),l+e
                if 'peak' in item:
                    peak=item['peak']
                    if not isinstance(peak,(list,tuple)) or len(peak)!=2 or not all(map(_number,peak)):continue
                    p,q=peak
                    if not lo<=p<q<=hi:continue
                    seen=max(0.,min(q,right)-max(p,left,t+(start-l)*v/fps))/(q-p)
                    if seen<.48:continue
                    c*=min(1,seen/.9)
            if end-start<max(2,round(_DUR.get(kind,.5)*fps*.42)):continue
            yield dict(kind=kind,asset=k,shot=i,start=start,end=end,frames=end-start,
                       still=still,source=[round(left,5),round(right,5)],
                       confidence=round(c,4),text=str(item.get('text') or kind))


def profile(cfg,u,seg):
    """Conservative opening score. Unannotated segments receive no bonus or veto."""
    fps=cfg['fps']
    if not _number(fps) or not 0<fps<=240:raise ValueError('表情复核帧率无效')
    events=list(_observe(cfg,seg,fps))
    op=u.get('opening') or {}
    end=u.get('frames',sum(x[2] for x in seg['shots']))
    pivot=op.get('turn',end)
    first=min(pivot,round(fps*min(1.5,op.get('first_seconds',1.0))))
    def strength(e,start=0,stop=end):
        overlap=max(0,min(stop,e['end'])-max(start,e['start']))
        if overlap<2:return 0.
        return e['confidence']*min(1,overlap/(_DUR.get(e['kind'],.5)*fps))
    # Do not combine a flash-frame eye contact in one shot with an unrelated
    # gesture in the next. An early expression contributes even in an otherwise
    # quiet opening. A later reaction can count but cannot erase an empty start.
    hook=0.;lead=None;gesture=None;contact=False
    for e in events:
        kind=e['kind']
        if kind not in _FIRST or e['start']>=first:continue
        early=max(.36,1-.64*e['start']/max(1,first))
        score=_FIRST[kind]*early*strength(e,stop=first)
        accent=None
        if kind=='eye_contact' and not e['still'] and e['frames']>=round(.4*fps):
            accents=[z for z in events if z['kind']=='tongue' and z['shot']==e['shot']
                     and strength(z,e['start'],min(first,e['end']))>=.55]
            if accents:
                accent=accents[0];score+=.65*early
        if score>hook:
            hook=min(5.,score);lead=e;gesture=accent
            contact=(kind=='eye_contact' and not e['still'] and strength(e,stop=first)>=.84
                     and e['frames']>=round(.40*fps) and e['start']<=.22*fps)
    relationship=max((strength(z,stop=pivot) for z in events
                      if z['kind'] in ('held','interaction')),default=0.)
    daily=max((strength(z,stop=pivot) for z in events
               if z['kind'] in ('feeding','play','groom','drinking','turn','reaction')),default=0.)
    bridge=1.24*relationship+.76*daily
    turn=0.;pair=None
    if 0<pivot<end:
        after_kinds=op.get('after_expressions',('recovery',))
        after=[z for z in events if z['kind'] in after_kinds]
        for before in events:
            if before['kind'] not in _LIFE:continue
            for after_event in after:
                if before['shot']>=after_event['shot']:continue
                if before['end']>pivot or after_event['start']<pivot:continue
                gap=after_event['start']-before['end']
                if gap>.45*fps:continue
                if any(z['start']<pivot for z in after):continue
                quality=min(strength(before,max(0,pivot-1.6*fps),pivot),
                            strength(after_event,pivot,min(end,pivot+1.6*fps)))
                score=3*quality*_LIFE[before['kind']]*max(0,1-max(0,gap-3)/(.45*fps))
                if score>turn:
                    turn=score;pair=(before,after_event)
    protected=bool(op and contact and hook>=3.65 and
                   (pivot==end or (turn>=1.4 and relationship>.53)))
    notes=[]
    if lead:
        notes.append(f"开头第 {lead['start']}–{lead['end']-1} 帧{lead['text']}")
        if gesture:notes.append(gesture['text'])
    if pair:notes.append(f"第 {pivot} 帧从{pair[0]['text']}切到{pair[1]['text']}")
    if protected:notes.append('保留原稿的持续对视和转折')
    if not notes:notes.append('缺少足够的表情或转折标注，保留人工判断')
    return dict(score=round(hook+bridge+turn,3),hook=round(hook,3),turn=round(turn,3),
                bridge=round(bridge,3),moments=events,summary='。'.join(notes),protected=protected)
