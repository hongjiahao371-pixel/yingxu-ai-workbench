"""Reserve a scarce opening shot jointly with any displaced later uses."""
from . import source_reuse as reuse, source_schedule as schedule, auto_director as ad
from . import opening_story as story, story_arc, editorial_balance as bal


def blocked(*rows):
    return any(row.get(flag) for row in rows for flag in (
        'locked','preserve_shots','confirmed_fx','events','montage','recorded_events',
        'source_audio','original_audio','keep_audio','action_windows','confirmed_labels'))


def collision(a,b):
    return a[0]==b[0] and (a[3] or b[3] or bal.hit(a[1],a[2],b[1],b[2])>1e-6)


def _replace(cfg,u,seg,j,occupied):
    """Seek an equally supported, clean take with the same timing and action."""
    l,r,x=list(ad.spans(seg['shots']))[j]
    if (blocked(u,seg) or u.get('opening') or
        any(bal.hit(l,r,*label[:2]) for label in seg.get('labels',())) or
        any(l<=fx[0]<r for fx in seg.get('fx',()))):
        return
    before=story_arc.profile(cfg,u,seg)
    options=[]
    for alt,edge in schedule._variants(cfg,u,seg,j,l,r,occupied):
        if edge or alt[3]!=x[3] or any(collision(reuse._source(cfg,alt),v) for v in occupied):
            continue
        options.append((alt[0]!=x[0],abs(alt[1]-x[1]),alt))
    for _,_,alt in sorted(options)[:16]:
        trial=dict(seg,shots=seg['shots'].copy())
        trial['shots'][j]=alt
        if not schedule._safe(cfg,u,seg,trial):continue
        after=story_arc.profile(cfg,u,trial)
        if after['penalty']>before['penalty']:continue
        if any(a['supported'] and not b['supported'] for a,b in zip(before['cues'],after['cues'])):continue
        if any(a['ok'] and not b['ok'] for a,b in zip(before['responses'],after['responses'])):continue
        return trial,dict(unit=u['id'],frame=l,shot=j,old=x,new=alt)


def _resolve(cfg,i,segments,proposal,take):
    current=segments.copy()
    current[i]=proposal
    target=reuse._source(cfg,take)
    changes=[]
    permitted={tuple(pair) for row in reuse.measure(cfg,segments) for item in row['items']
               if item['allowed'] for pair in item['earlier']}
    for m,seg in enumerate(segments):
        if m==i:continue
        for j,x in enumerate(seg['shots']):
            if not collision(target,reuse._source(cfg,x)):continue
            if m<i or (m,j) in permitted:return
            others=[reuse._source(cfg,old) for k,s in enumerate(current)
                    for h,old in enumerate(s['shots']) if (k,h)!=(m,j)]
            found=_replace(cfg,cfg['units'][m],current[m],j,others)
            if not found:return
            current[m],entry=found
            changes.append((m,entry))
    totals=schedule._counts(cfg,current)
    if any(v>w for v,w in zip(totals,schedule._counts(cfg,segments))):return
    return changes,totals


class Reservation:
    """Apply any reserved changes only when screening selects the new take."""
    def __init__(self,cfg,index,segments):
        self.cfg,self.index,self.segments=cfg,index,segments
        self.changes=[]
        self.shots=None
        self.trace=dict(status='keep',reason='当前开场无须预留',alternatives=0,
                        before=list(schedule._counts(cfg,segments)),moves=[])

    def offer(self,unit,rows):
        cfg,i=self.cfg,self.index
        base=rows[0]['segment']
        if (unit.get('recall') is False or blocked(cfg,unit,base)
                or not unit['opening'].get('evidence')):return rows
        old=story.profile(cfg,unit,base)
        missing={v['cue'] for v in old['cues'] if not v['ok']}
        if not missing:return rows
        self.trace.update(reason='无等价余量，保留原方案')
        # A free whole-story improvement already occupies a trial slot.
        if any(story.improved(old,story.profile(cfg,unit,z['segment'])) for z in rows[1:]):
            self.trace.update(reason='现有备选已覆盖缺失动作')
            return rows
        spans=list(ad.spans(base['shots']))
        pool=story._rules(unit)
        permitted={tuple(pair) for row in reuse.measure(cfg,self.segments) for item in row['items']
                   if item['allowed'] for pair in item['earlier']}
        occupied=[reuse._source(cfg,x) for s in self.segments[i+1:] for x in s['shots']]
        sources={x[0] for x in occupied}
        ranked=[]
        trial_unit=dict(unit,opening=dict(unit['opening'],later_shots=[]))
        for j,(l,r,prior) in enumerate(spans):
            active=[g for g in pool if g['cue'] in missing and
                    bal.hit(*unit['cues'][g['cue']][:2],l,r)]
            if not active or (i,j) in permitted or story.ao._pinned(cfg,unit,base,l,r,prior):continue
            if blocked(cfg['assets'][prior[0]]):continue
            for shot in story._offers(cfg,trial_unit,base,l,r,spans,active,occupied=occupied):
                src=reuse._source(cfg,shot)[0]
                if src not in sources or shot==prior or cfg['assets'][shot[0]].get('still'):continue
                if any(h!=j and reuse._source(cfg,x)[0]==src for h,(_,_,x) in enumerate(spans)):continue
                asset=cfg['assets'][shot[0]]
                if blocked(asset) or not asset.get('preview_ok',True):continue
                end=shot[1]+shot[2]*shot[3]/cfg['fps']
                if any(bal.hit(shot[1],end,a,b)>1e-6 for key in ('dark','unsafe','clipped','overexposed','underexposed')
                       for a,b in asset.get('visual',{}).get(key,())):continue
                if asset.get('safe_range'):
                    a,b=asset['safe_range']
                    if shot[1]<a or end>b+1e-6:continue
                trial=dict(base,shots=base['shots'].copy())
                trial['shots'][j]=shot
                if not story.oo._distinct(trial['shots'],base['shots'],cfg['fps']):continue
                new=story.profile(cfg,unit,trial)
                if not story.improved(old,new):continue
                hits=[q for q in new['cues'] if q['ok'] and q['cue'] in missing]
                rank=(-len(hits),l,-sum(q['frames'] for q in hits))
                ranked.append((rank,trial,shot,hits))
        self.trace['alternatives']=len(ranked)
        feasible=[]
        for rank,trial,shot,hits in sorted(ranked,key=lambda x:x[0])[:32]:
            result=_resolve(cfg,i,self.segments,trial,shot)
            if result is None:continue
            moves,totals=result
            feasible.append(((rank[:2],len(moves),totals,rank[-1]),trial,shot,hits,moves,totals))
        for _,trial,shot,hits,moves,totals in sorted(feasible,key=lambda x:x[0]):
            if not story.ao._safe(cfg,unit,base,trial):continue
            self.shots=trial['shots']
            self.changes=moves
            text=f"为开场预留 {shot[0]} 第 {shot[1]:.2f} 秒起的实拍，补足"+'、'.join(q['target'] for q in hits)
            self.trace.update(status='offered',reason=text,reserved=shot,
                              proposed=list(totals),moves=[z for _,z in moves])
            options=[rows[0],dict(name='全片预留',segment=trial,authored=False,reason=text)]
            for other in rows[1:]:
                if story.oo._distinct(other['segment']['shots'],trial['shots'],cfg['fps']):
                    options.append(other)
                    break
            return options
        return rows

    def finish(self,selected,trace,notes):
        if self.shots and selected['shots']==self.shots:
            self.trace['status']='applied'
            for m,item in self.changes:
                self.segments[m]['shots'][item['shot']]=item['new']
                notes[m].append(dict(frame=item['frame'],action='apply',kind='全片预分配',
                    text=f"为开场留出 {item['old'][0]}，本段改用 {item['new'][0]} 第 {item['new'][1]:.2f} 秒的同类实拍"))
        elif self.shots:
            self.trace.update(status='declined',reason='预留方案未获复评选用，后段保持原取材')
        trace['supply45']=self.trace
        notes[self.index].append(dict(frame=0,kind='全片预分配',
                    action='apply' if self.trace['status']=='applied' else 'keep',text=self.trace['reason']))
