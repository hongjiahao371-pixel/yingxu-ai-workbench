"""Cross-check transitional labels on one continuous take of the actual render."""
import cv2
import numpy as np
from .auto_director import spans
from .semantic_recheck import _parse


def _claims(s, fps):
    for i, (a, b, _, style, text) in enumerate(s.get('labels', ())):
        if style not in ('tag', 'note'):
            continue
        action = _parse(text)[0]
        if action not in ('leaving', 'passing'):
            continue
        for left, right, shot in spans(s['shots']):
            if left <= a < b <= right:
                yield i, action, left, shot, a, b, min(right, b + round(.18*fps))


def ticks(s, fps):
    for _, _, _, _, a, b, stop in _claims(s, fps):
        yield from range(a, stop, max(1, round(fps*.1)))
        yield from range(max(a, stop-3), stop)


def trajectory(images, frames, fps):
    """Estimate coherent subject travel relative to the two side strips."""
    base = dict(valid=False, active=0, steps=0, travel=0., coherence=0.)
    if len(frames)<5 or frames[-1]-frames[0]<.42*fps:
        return base
    if any(b-a > max(2,round(.22*fps)) for a,b in zip(frames,frames[1:])):
        return base
    # Mask the common lower subtitle and the top third containing callouts.
    def crop(frame):
        img=images[frame]
        h,w=img.shape[:2]
        part=img[round(h*.29):round(h*.78),round(w*.1):round(w*.9)]
        return cv2.resize(cv2.cvtColor(part,cv2.COLOR_BGR2GRAY),(192,80),interpolation=cv2.INTER_AREA)
    previous=crop(frames[0])
    vectors=[]
    for t in frames[1:]:
        current=crop(t)
        if cv2.absdiff(previous,current).mean()>40:
            return base
        flow=cv2.calcOpticalFlowFarneback(previous,current,None,.5,3,17,3,5,1.2,0)
        previous=current
        border=np.concatenate([flow[:,:20],flow[:,-20:]],1)
        camera=np.median(border.reshape(-1,2),axis=0)
        relative=flow-camera
        moving=np.linalg.norm(relative,axis=2)>.8
        # Neither global camera motion nor tiny overlay animation is an action.
        if .12<=moving.mean()<=.86 and np.linalg.norm(camera)<1.5:
            vec=np.median(relative[moving],axis=0)
            if np.linalg.norm(vec)>.75:
                vectors.append(vec)
    if not vectors:
        return base
    displacement=float(np.linalg.norm(np.sum(vectors,axis=0)))
    coherence=displacement/float(np.linalg.norm(vectors,axis=1).sum())
    n=len(frames)-1
    return dict(valid=bool(len(vectors)>=max(4,.6*n) and displacement>=.1*192 and coherence>=.75),
                active=len(vectors),steps=n,travel=round(displacement/192,4),coherence=round(coherence,4))


def _grounded(cfg, shot, left, action, a, b):
    k,t,n,rate=shot[:4]
    src=cfg.get('assets',{}).get(k,{})
    if src.get('still') or src.get('excluded') or src.get('reading'):
        return False
    bounds=src.get('role_bounds',{})
    if action not in bounds or action not in src.get('roles',()):
        return False
    x,y=bounds[action]
    lo,hi=src.get('subject_range',(x,y))
    start=max(a,left+(max(x,lo)-t)*cfg['fps']/rate)
    end=min(b,left+(min(y,hi)-t)*cfg['fps']/rate)
    return end-start>=max(.55*(b-a),.38*cfg['fps'])


def assess(cfg, u, s, observations, panels, images):
    """Downgrade conflicting pose samples to review, never alter predicted classes."""
    fps=cfg['fps']
    result=dict(windows=[],labels=[])
    for group in u.get('sight',()):
        if not group.get('sequence'):
            continue
        lo,hi=group['range']
        for l,r,_ in spans(s['shots']):
            a,b=max(lo,l),min(hi,r)
            if b<=a:
                continue
            phases=[]
            for j in range(3):
                frames=[t for t in sorted(observations) if a+(b-a)*j/3<=t<a+(b-a)*(j+1)/3]
                support=[t for t in frames if (observations[t]['certain'] or observations[t].get('supported')) and
                         set(group['roles']).intersection(observations[t]['roles'])]
                phases.append(dict(samples=len(frames),hits=len(support),first=support[0] if support else None,
                                   last=support[-1] if support else None))
            result['windows'].append(dict(text=group.get('text',''),start=a,end=b,phases=phases))
    for z,action,left,shot,a,b,stop in _claims(s,fps):
        fs=[t for t in sorted(observations) if a<=t<stop]
        visible=[t for t in fs if t<b and panels.get((t,z)) is True]
        opposing=[t for t in visible if observations[t]['certain'] and 'idle' in observations[t]['roles']]
        hard=[t for t in fs if observations[t]['certain'] and
              set(observations[t]['roles']).intersection(('drinking','sleep','sitting','feeding'))]
        tail=[t for t in fs if t>=max(b-.24*fps,a+.55*(b-a)) and
              set(observations[t]['roles']).intersection((action,'walking')) and
              observations[t]['confidence']>=.85 and observations[t]['margin']>=.009]
        grounded=_grounded(cfg,shot,left,action,a,b)
        track=trajectory(images,fs,fps)
        # An enduring contradiction or an ambiguous endpoint retains the original veto.
        ok=(grounded and track['valid'] and not hard and len(visible)>=3 and len(opposing)>=2
            and len(tail)>=2 and tail[-1]>=stop-1-round(.1*fps)
            and opposing[-1]<tail[0] and opposing[-1]-opposing[0]<=min(.62*fps,.6*(b-a))
            and opposing[-1]<b-.19*fps and tail[0]-opposing[-1]<=.65*fps)
        if ok:
            for t in opposing:
                observations[t].setdefault('phase_review',set()).add(z)
        result['labels'].append(dict(index=z,action=action,start=a,end=b,stop=stop,tail=tail,
             grounded=grounded,opposed=opposing,hard=hard,motion=track,review=bool(ok)))
    return result
