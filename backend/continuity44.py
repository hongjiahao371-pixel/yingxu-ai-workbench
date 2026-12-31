"""Cross-cut selection on compatible *rendered* versions from one author."""
from . import source_reuse as reuse, action_comparison, tutorial_clarity
from .revision_review import need


def edge(cfg, previous, current, unit):
    """Return the replay length on the incoming shot, in displayed frames."""
    if not previous:
        return 0
    a,b=previous['shots'][-1],current['shots'][0]
    if b[0] in unit.get('reuse_ok',()) or cfg['assets'][b[0]].get('repeatable'):
        return 0
    key,start,end,still=reuse._source(cfg,a)
    key2,enter,leave,_=reuse._source(cfg,b)
    if key!=key2 or still:
        return 0
    return max(0,round((min(end,leave)-max(start,enter))*cfg['fps']/b[3]))


def totals(cfg,seq):
    sub=dict(cfg,units=cfg['units'][:len(seq)])
    counts=reuse.measure(sub,seq)
    back=[edge(cfg,seq[i-1] if i else None,seg,u)
          for i,(seg,u) in enumerate(zip(seq,sub['units'],strict=True))]
    return sum(r['overlap_frames'] for r in counts),back


def independent_gain(a,b):
    """A high visual mark cannot by itself cancel a lost action."""
    v,w=a.get('panel42'),b.get('panel42')
    if not v or not w or v['sheet']==w['sheet']:
        return 0
    return w['total']-v['total']


def retained(u,base,alt):
    if alt['blocked'] or alt['penalty']>base['penalty']+1:
        return False
    c,d=base['content'],alt['content']
    if set(d['missed'])-set(c['missed']) or d['conflicts']>c['conflicts']:
        return False
    if base['relevance'] is not None and alt['relevance']<base['relevance']-6:
        return False
    for before,after in zip(action_comparison.windows(u,c),action_comparison.windows(u,d),strict=True):
        if before['state']=='ok' and after['state']!='ok':
            return False
    return True


def shortlist(cfg,u,parts,safe,cs,reference):
    # Keep the reference unless a verified rival can improve the sequence.
    if len(safe)==1:
        return safe,safe[0]!=reference
    if parts[0]==parts[1]:
        return [reference],False
    one,two=cs
    gain=independent_gain(one,two)
    visual=one.get('panel42')
    protect=bool(visual and (gain<0 or
        (visual['total']>=13 and gain<2 and visual['sheet']!=two['panel42']['sheet']
          and (two['panel42']['grades'][1]<visual['grades'][1] or
               two['panel42']['grades'][2]<visual['grades'][2]))))
    a,b=one.get('story44'),two.get('story44')
    if a and b:
        from .opening_story import improved, preserves
        if improved(a,b) and gain>=0 and retained(u,one,two):
            return [1],True
        protect=protect or not preserves(a,b)
    if protect and retained(u,two,one) and one['score']>=two['score']-5:
        return [0],True
    other=1-reference
    base,alt=cs[reference],cs[other]
    if (not retained(u,base,alt) or alt['score']<base['score']-5
            or independent_gain(base,alt)<0):
        return [reference],False
    return [reference,other],False


def within_limit(cfg, seq, limit):
    """Only compare actual selected neighbours. Prefix exposure is monotone."""
    if limit is None:
        return True
    total, edges = totals(cfg, seq)
    return total <= limit['total'] and all(
        n <= limit['edges'][i] for i, n in enumerate(edges))


def _search(cfg, originals, sections, options, ref, limit):
    # Keep every viable prefix of a six-section brief. Larger projects
    # retain a bounded beam. Test the hard limits before score pruning.
    beam=[(0,[],[],0,0)]
    width=64 if limit else 32
    fps=cfg['fps']
    for i,(u,screen,choices) in enumerate(zip(cfg['units'],sections,options,strict=True)):
        cs=screen['candidates']
        trial=[]
        sub=dict(cfg,units=cfg['units'][:i+1])
        for value,order,seq,dist,used in beam:
            for k in choices:
                part=originals[k][i]
                undo=edge(cfg,seq[-1] if seq else None,part,u)
                if limit and undo>limit['edges'][i]:
                    continue
                ext=seq+[part]
                exposure=reuse.measure(sub,ext)[-1]['overlap_frames']
                if limit and used+exposure>limit['total']:
                    continue
                charge=min(4.,exposure/fps*1.1)+min(6.,undo/fps*3.)
                c=cs[k]
                benefit=(c['score']+.75*independent_gain(cs[0],c)
                         +.22*tutorial_clarity.utility(cfg,u,part))
                trial.append((value+benefit-charge,order+[k],ext,dist+int(k!=ref[i]),used+exposure))
        beam=sorted(trial,key=lambda z:(-z[0],z[3],z[1]))[:width]
        if not beam:
            break
    return [node[:4] for node in beam]


def choose(cfg,pairs,sections,eligible,ref):
    """Bounded search after preserving verified actions and locked shots."""
    originals=[p[0]['segments'] for p in pairs]
    base=[originals[k][i] for i,k in enumerate(ref)]
    before,old=totals(cfg,base)
    fps=cfg['fps']
    protected=[]
    shortlist_options=[]
    for i,(u,screen,safe) in enumerate(zip(cfg['units'],sections,eligible,strict=True)):
        cs=screen['candidates']
        parts=[z[i] for z in originals]
        options,guard=shortlist(cfg,u,parts,safe,cs,ref[i])
        protected.append(guard)
        shortlist_options.append(options)
    limit=None
    if cfg.get('edition') in (46,47):
        from .quality46 import get_reference
        limit=get_reference(cfg)
    beam=_search(cfg,originals,sections,shortlist_options,ref,limit)
    rescue=False
    if limit and not beam:
        # A preference for either complete draft can rule out every legal cut.
        # Relax only that preference. Never restore vetoed or weaker evidence.
        rescue=True
        choices=[]
        for i,(u,screen,safe) in enumerate(zip(cfg['units'],sections,eligible,strict=True)):
            cs=screen['candidates']
            best=cs[shortlist_options[i][0]]
            row=[]
            for k in safe:
                c=cs[k]
                if c['blocked']:
                    continue
                if k not in shortlist_options[i]:
                    if (not retained(u,best,c) or c['score']<best['score']-5
                            or independent_gain(best,c)<-1):
                        continue
                    if best.get('story44') and c.get('story44'):
                        from .opening_story import preserves
                        if not preserves(best['story44'],c['story44']):
                            continue
                row.append(k)
            choices.append(row)
        beam=_search(cfg,originals,sections,choices,ref,limit)
        need(beam,'可用组合会增加全片重放，保留成片基准并要求复看')
    need(beam,'没有满足动作与审核约束的组合')
    if cfg.get('edition') in (46,47):
        def allowed(node):
            count,hits=totals(cfg,node[2])
            return count<=before and all(x<=y for x,y in zip(hits,old,strict=True))
        safe=[node for node in beam if allowed(node)]
        if not safe and limit:
            # The ordinary pick itself may breach the historical ceiling.
            safe=beam
        if not safe:
            need(all(k in choices for k,choices in zip(ref,eligible,strict=True)),
                 '优选组合会增加重放，原组合也有动作损失，需人工复查')
            safe=[(0,ref,base,0)]
        beam=safe
    _,order,chosen,_=beam[0]
    after,new=totals(cfg,chosen)
    for i,(k,sc,u) in enumerate(zip(order,sections,cfg['units'],strict=True)):
        changed=k!=ref[i]
        cs=sc['candidates']
        flags=[]
        if i:
            summary=f'第 {i}、{i+1} 段交界动作重放 {old[i]} → {new[i]} 帧'
        else:
            summary='开场先看口播证据，再核对匿名复评'
        if new[i]:
            flags.append(f'同一母片的相邻镜头重叠约 {new[i]/fps:.2f} 秒，请连看交界')
        if i+1<len(new) and old[i+1]!=new[i+1]:
            flags.append(f'下一剪点重放 {old[i+1]} → {new[i+1]} 帧')
        if cs[k].get('story44'):
            flags.append(cs[k]['story44']['summary'])
        if rescue and k not in shortlist_options[i]:
            flags.append('原优选组合超过参考片重放上限，改用动作和内容复核通过的备选')
        if changed:
            decision=('保护叙事或画面表现，' if protected[i] else '连看相邻段后，')+'改用'+cs[k]['name']
            flags.append(f"首选 {cs[ref[i]]['name']} 技术分 {cs[ref[i]]['score']:.2f}，实际采用 {cs[k]['score']:.2f}")
            sc['reasons']=[r for r in sc['reasons'] if r.startswith('视觉复评')]
        else:
            decision='连看后保留'+cs[k]['name']
        sc['continuity44']=dict(summary=summary,decision=decision,before=before,after=after,
            protected=bool(protected[i] and changed),flags=flags,reference=cs[ref[i]]['name'],
            overlap=new[i],previous_overlap=old[i],changed=changed)
    return order,chosen


def check_render(cfg,plan,changes,path):
    """Check the chosen source intervals and decode both sides of each cut."""
    import cv2
    import numpy as np
    total,overlap=totals(cfg,plan['segments'])
    offsets=[0]
    for i,(sc,patch) in enumerate(changes):
        row=sc.get('continuity44',{})
        need(row.get('after')==total and row.get('overlap')==overlap[i],
             '跨段重用记录与实际选稿不符')
        offsets.append(offsets[-1]+cfg['units'][i]['frames'])
    if len(offsets)<3:return
    width=max(3,round(cfg['fps']*1.1))
    def sample(a,b):
        return sorted(set(round(a+(b-a-1)*j/8) for j in range(9)))
    windows=[(sample(max(a,f-width),f),sample(f,min(f+width,b)))
             for a,f,b in zip(offsets,offsets[1:],offsets[2:])]
    required={f for pair in windows for side in pair for f in side}
    cap=cv2.VideoCapture(str(path));thumbs={}
    try:
        need(cap.isOpened(),'跨段审片无法读取合成文件')
        for idx in range(max(required)+1):
            need(cap.grab(),f'交界附近第 {idx} 帧无法解码')
            if idx in required:
                ok,im=cap.retrieve()
                need(ok and im is not None,'交界取帧失败')
                h=im.shape[0]
                view=im[h//7:h*4//5]
                thumbs[idx]=cv2.resize(cv2.cvtColor(view,cv2.COLOR_BGR2GRAY),(64,32),interpolation=cv2.INTER_AREA).astype(np.float32)
    finally:
        cap.release()
    for i,(left,right) in enumerate(windows,1):
        a,b=[np.stack([thumbs[f] for f in side]) for side in (left,right)]
        delta=np.abs(a[:,None]-b[None,:]).mean(axis=(2,3))
        j,k=map(int,np.unravel_index(delta.argmin(),delta.shape))
        moving=min(float(abs(a[-1]-a[0]).mean()),float(abs(b[-1]-b[0]).mean()))>3.
        repeated=moving and sum(float(x)<4 for x in delta.min(axis=0))>=3
        rec=dict(changes[i][0]['continuity44'])
        rec['render']=dict(cut=offsets[i],left=left,right=right,closest=[left[j],right[k]],
                           difference=round(float(delta[j,k]),3),similar=bool(repeated))
        rec['flags']=list(rec['flags'])
        if repeated and not overlap[i] and not cfg['units'][i].get('reuse_ok'):
            rec['flags'].append('交界两侧的运动画面存在多帧近似，请连看核对')
        changes[i][1]['continuity44']=rec
