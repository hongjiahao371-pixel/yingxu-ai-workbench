"""0.40. Audit each candidate separately, protect evidence before rewarding change."""
from statistics import median
from . import opening_review, cue_alignment, screen_hold, auto_director as ad

def details(cfg,u,s):
    opening=opening_review.inspect(cfg,u,s)
    sync=cue_alignment.inspect(cfg,u,s) if u.get('action_windows') and u.get('events') else {}
    moments=[]
    for pin in u.get('response_windows',[]):
        a,b=pin['range']
        if not 0<=a<b<=u['frames']:raise ValueError('回应时段超界')
        covered=0
        for l,r,x in ad.spans(s['shots']):
            if not set(cfg['assets'][x[0]].get('roles',())).intersection(pin['roles']):continue
            for lo,hi,*_ in cfg['assets'][x[0]].get('moments',()):
                left=max(a,l,l+round((lo-x[1])*cfg['fps']/x[3]))
                right=min(b,r,l+round((hi-x[1])*cfg['fps']/x[3]))
                covered=max(covered,right-left)
        moments.append(dict(frame=a,frames=covered,ok=covered>=min(b-a,round(.25*cfg['fps'])),text=pin['text']))
    return dict(opening=opening,sync=sync,responses=moments)

def refine(cfg,plan,notes):
    for i,u in enumerate(cfg['units']):
        seg=plan['segments'][i]
        for op in (opening_review.refine,cue_alignment.refine,screen_hold.refine):
            if op==cue_alignment.refine and not (u.get('action_windows') and u.get('events')):continue
            seg,logs=op(cfg,u,seg)
            notes[i].extend(logs)
        plan['segments'][i]=seg
        review=details(cfg,u,seg)
        if u.get('opening'):
            op=review['opening']
            notes[i].append(dict(kind='开场检查',frame=0,action='keep',text=op['summary']))
        for event in review['sync'].get('events',()):
            if event.get('overlap_frames'):
                notes[i].append(dict(kind='前句字幕',frame=event['enter_frame'],action='review',
                    text=f"「{event['word']}」入画后，上一型号字幕仍有 {event['overlap_frames']} 帧。保留完整入画与原声，按此帧核对"))
        for beat in review['responses']:
            notes[i].append(dict(kind='回应时机',frame=beat['frame'],action='keep' if beat['ok'] else 'review',
                text=f"「{beat['text']}」与已标注回应动作重叠 {beat['frames']} 帧。请看镜头是否接得住这句话"))

def observe(cfg,u,s,ticks,frames):
    # This uses decoded candidate pixels independently of the plan's render claims.
    from .screen_hold import detail
    evidence=[]
    for l,r,x in ad.spans(s['shots']):
        asset=cfg['assets'][x[0]]
        rec=asset.get('screen_detail')
        if not rec or not asset.get('screen') or x[4]!='still':continue
        samples=[]
        for t in sorted(ticks):
            if l+5<=t<r-1:
                v=detail(frames[t],rec['region'])
                if v is not None:samples.append([t,v])
        if len(samples)>=4:
            evidence.append(dict(asset=x[0],start=l,end=r,samples=samples,median=median(d for _,d in samples)))
    return evidence

def rate(data):
    sync=data['sync']
    offset=sum(min(3,abs(z['delta'])) for z in sync.get('events',()) if z.get('delta') is not None)
    return round(min(9,data['opening']['penalty'])+min(4,sync.get('overlap_frames',0)*.05+offset*.36)
                 +min(2,sum(1.25 for item in data['responses'] if not item['ok'])),3)

def guard(a,b):
    if a['blocked'] or b['blocked']:return []
    old,new=a['craft40'],b['craft40']
    reasons=[]
    if new['opening']['penalty']>old['opening']['penalty']+2:
        reasons.append('首镜动势、连续照片或转折衔接退步，保留初剪')
    for x,y in zip(old['responses'],new['responses'],strict=True):
        if x['ok'] and not y['ok'] and b['score']<=a['score']+1.5:
            reasons.append('原有回应动作落在口播内，复审失去该时机且无明显增益')
    x,y=old['sync'],new['sync']
    if x and y and y['overlap_frames']>x['overlap_frames']+3 and x['events'] and all(ev.get('complete') for ev in x['events']):
        reasons.append('复审延长了新动作与上一型号的重叠')
    for r in a.get('content',{}).get('screen_samples',()):
        for t in b.get('content',{}).get('screen_samples',()):
            if r['asset']==t['asset'] and r['start']==t['start'] and t['median']<.72*r['median'] and r['median']-t['median']>1:
                reasons.append('成片同一屏幕区域细节明显减少，保留清楚的一稿')
    return list(dict.fromkeys(reasons))
