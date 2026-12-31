"""Reference checks for the same brief. A reference contains no shot recipe."""
from copy import deepcopy
from . import action_comparison, continuity44, revision_review as rr
from .revision_review import digest, need


def brief(cfg):
    return digest([cfg['fps'], [[u['id'], u['frames'], u.get('cues', []),
                    u.get('events', []), u.get('sight', [])] for u in cfg['units']]])


def timing(cfg,u,s):
    from . import auto_director as ad
    from .opening_story import profile
    events = ad._row(cfg, u, s)['events']
    reading = max((shot[2] for shot in s['shots'] if cfg['assets'][shot[0]].get('reading')), default=0)
    cues = []
    if (u.get('opening') or {}).get('evidence'):
        cues = [c['cue'] for c in profile(cfg, u, s)['cues'] if c['ok']]
    return dict(reading=reading,opening=cues,errors=[None if e['actual'] is None else abs(e['delta']) for e in events])


def plan_loss(a,b):
    why = []
    if set(a['opening']) - set(b['opening']):
        why.append('开场丢失已确认的逐句证据')
    if b['reading'] < a['reading']:
        why.append('正文连续阅读时间缩短')
    if any(x is not None and (y is None or y>x) for x,y in zip(a['errors'],b['errors'],strict=True)):
        why.append('动作与报读的偏差增加')
    return why


def describe(cfg,u,s,measured):
    c,m = measured['content'],measured['metrics']
    out = timing(cfg,u,s)
    out.update(actions=[j for j,r in enumerate(action_comparison.windows(u,c)) if r['state']=='ok'],
               missing=sorted(set(c['missed'])),conflicts=c['conflicts'],
               black=m['black_frames'],stalls=m['stall_frames'],lag=m.get('voice_lag_ms'),
               hits=c.get('label_hits',0),tests=c.get('label_tests',0))
    return out


def compare(a,b):
    why = plan_loss(a,b)
    if set(a['actions']) - set(b['actions']):
        why.append('已确认的连续动作缺少实拍支撑')
    if set(b['missing']) - set(a['missing']):
        why.append('原来可见的关键画面缺失')
    for key,reason in (('conflicts','画面冲突增加'),('black','黑帧增加'),('stalls','卡顿帧增加')):
        if b[key]>a[key]:
            why.append(reason)
    if a['lag'] is not None and (b['lag'] is None or abs(b['lag'])>max(40,abs(a['lag'])+10)):
        why.append('口播与原录音偏移增大或无法测量')
    if b['tests']-b['hits']>a['tests']-a['hits']:
        why.append('应显示却未检出的图注采样增加')
    return why


def reference(cfg,plan,audit,path,title=None):
    """Capture only measured floors and the reference fingerprint."""
    from .render_evidence import _validate
    from .revision_media import fingerprint
    need(audit.get('engine')=='0.'+str(cfg['edition']), '参考版本不一致')
    sha=fingerprint(path)
    _validate(cfg,plan,audit,sha)
    need(audit['summary']['errors']==0 and audit['picture_check']['ok']
         and not audit.get('gate46',{}).get('blocked'), '有未解决的错误，不能作为成片基准')
    total,edges=continuity44.totals(cfg,plan['segments'])
    rows=[]
    for u,s,r in zip(cfg['units'],plan['segments'],audit['sections'],strict=True):
        sc=r['screening']
        actual=sc.get('final') or {}
        need(sc['stage']=='已复核' and actual.get('hash')==sha and actual.get('blocked') is False,
             '只接受已完成合成复核的成片')
        rows.append(describe(cfg,u,s,actual))
    body=dict(format=1,title=title or audit['engine'],brief=brief(cfg),video=sha,
              total=total,edges=edges,sections=rows)
    return dict(body=body,checksum=digest(body))


def get_reference(cfg):
    ref=cfg.get('quality_reference')
    if ref is None:
        return None
    body=ref.get('body',{})
    need(ref.get('checksum')==digest(body) and body.get('format')==1, '成片基准已改动')
    need(body.get('brief')==brief(cfg) and len(body['sections'])==len(body['edges'])==len(cfg['units']),
         '成片基准的口播、段长、动作或帧率不匹配')
    return body


def decorate(cfg,plan,report,logs):
    from . import binding46
    base=get_reference(cfg)
    for u,s,row,changes in zip(cfg['units'],plan['segments'],report['sections'],logs,strict=True):
        binding=binding46.inspect(cfg,u,s)
        pending=[x['text'] for x in binding if x['state']!='supported']
        row['quality46']=dict(binding=binding,allocation=deepcopy(changes),
            baseline=base['title'] if base else '本次方案',risks=pending,decision='待实际成片复核',
            blocked=any(x['state']=='conflict' for x in binding))


def schedule(cfg,segments):
    """Try supported outline sources before distributing shared actions."""
    from . import joint46,binding46
    original=deepcopy(segments)
    trial=deepcopy(segments)
    logs=[]
    for i,u in enumerate(cfg['units']):
        trial[i],notes=binding46.prefer_tracked(cfg,u,trial[i],trial[:i]+trial[i+1:])
        logs.append(notes)
    trial,proposals=joint46.apply(cfg,trial)
    for dest,src in zip(logs,proposals,strict=True):
        dest.extend(src)
    before,prev=continuity44.totals(cfg,original)
    after,new=continuity44.totals(cfg,trial)
    veto=[]
    if after>before or any(x>y for x,y in zip(new,prev,strict=True)):
        veto.append('全片复用或相邻重放增加')
    for u,old,s in zip(cfg['units'],original,trial,strict=True):
        if old==s:
            continue
        veto.extend(plan_loss(timing(cfg,u,old),timing(cfg,u,s)))
        for key in set(old)|set(s):
            if key!='shots':
                need(old.get(key)==s.get(key),'调度只能修改画面')
        def valid_labels(seg):
            return {x['label'] for x in binding46.inspect(cfg,u,seg) if x['state']=='supported'}
        if valid_labels(old)-valid_labels(s):
            veto.append('换镜丢失原图注依据')
    if veto:
        return original,[[dict(frame=0,text='撤销联合调度，'+'、'.join(dict.fromkeys(veto)),
                        kind='跨段联合选镜',action='keep')] if a!=b else []
                        for a,b in zip(original,trial,strict=True)]
    return trial,logs


def repair(cfg,plan):
    """For an edited timeline apply just the new checks."""
    from . import binding46,continuity,aesthetic_review,auto_director,narrative_selection as ns
    need(cfg.get('edition') in (46,47), '单稿回放仅适用于 0.46 和 0.47')
    get_reference(cfg)
    out=deepcopy(plan)
    _,original=rr.evaluate(cfg,plan)
    out['segments'],notes=schedule(cfg,out['segments'])
    for i,u in enumerate(cfg['units']):
        s,edits=binding46.apply(cfg,u,out['segments'][i])
        if cfg['edition']==47:
            from .minimax47 import neutralize
            s,extra=neutralize(cfg,u,s,plan,plan['segments'][i])
            edits=list(edits)+extra
        out['segments'][i]=s
        notes[i].extend(e for e in edits if e['action']!='keep')
    _,r=rr.evaluate(cfg,out)
    need(not r['summary']['errors'],'修订稿仍有无效镜头或图注，请检查素材和计划')
    r.update(source=digest(plan),engine='0.'+str(cfg['edition']),previous=None,scope='单稿修订，待渲染复核')
    continuity.inspect(cfg,out,r)
    aesthetic_review.inspect(cfg,out,r)
    for u,s,z,orig,events in zip(cfg['units'],out['segments'],r['sections'],original['sections'],notes,strict=True):
        need(aesthetic_review._valid(cfg,u,s),'单稿镜头超出预算或素材可用范围')
        edits=[e for e in events if e['action'] not in ('review','keep')]
        z.update(linkage=events,changes=[e['text'] for e in edits],decision='自动修订' if edits else '保留')
        z['automation']=dict(before=auto_director._record(orig,u),after=auto_director._record(z,u),
            status='repaired' if edits else 'kept',edits=edits,remaining=[e['text'] for e in z['issues']],candidates=1)
        z['screening']=dict(stage='待渲染',winner='',reasons=['修订现有单稿'],
            candidates=[ns._candidate(cfg,u,s,'单稿')],final=None)
    r['summary']['changes']=sum(len(row['changes']) for row in r['sections'])
    decorate(cfg,out,r,notes)
    if cfg['edition']==47:
        from .minimax47 import annotate
        annotate(cfg,out,r)
    return out,r

def _visible(image, points):
    """Test the editor's mint outline against the real encoded pixels."""
    import numpy as np
    h,w=image.shape[:2]
    p=np.asarray(points,dtype=float)
    x=np.clip(np.rint(p[:,0]*w/1920).astype(int),0,w-1)
    y=np.clip(np.rint(p[:,1]*h/1080).astype(int),0,h-1)
    b,g,r=image[y,x].astype(int).T
    return float(((g>145)&(g-r>50)&(b-r>35)).mean())


def outlines(cfg,plan,path):
    from . import binding46,tutorial_region
    import cv2
    requests={}
    rows=[]
    offset=0
    for i,(u,s) in enumerate(zip(cfg['units'],plan['segments'],strict=True)):
        rec=dict(frames=0,missing=[],minimum=None)
        rows.append(rec)
        for a,b,_,style,text in s.get('labels',()):
            if style not in ('tag','note') or not (binding46._rule(cfg,u,text) or {}).get('tracked'):
                continue
            for f in range(a,b):
                curve=tutorial_region.cue(cfg,u,s,f)
                if curve:
                    requests[offset+f]=(i,f,curve)
                else:
                    rec['missing'].append(f)
        offset+=u['frames']
    if not requests:
        return rows
    cap=cv2.VideoCapture(str(path))
    try:
        for frame in range(max(requests)+1):
            need(cap.grab(),'成片解码中断，无法核实图注轮廓')
            if frame not in requests:
                continue
            i,f,curve=requests[frame]
            success,image=cap.retrieve()
            need(success,'指定帧解码失败')
            score=round(_visible(image,curve),4)
            rec=rows[i]
            rec['minimum']=min(score,rec['minimum'] if rec['minimum'] is not None else 1.)
            rec['frames']+=1
            if score<.65:
                rec['missing'].append(f)
    finally:
        cap.release()
    return rows


def evaluate_render(cfg,plan,proof,path):
    """Attach the same semantic and historical vetoes to both competing renders."""
    from . import binding46,revision_media
    ref=get_reference(cfg)
    lines=outlines(cfg,plan,path)
    total,edges=continuity44.totals(cfg,plan['segments'])
    for i,(u,s,m) in enumerate(zip(cfg['units'],plan['segments'],proof['sections'],strict=True)):
        actual=describe(cfg,u,s,m)
        labels=binding46.inspect(cfg,u,s)
        why=[x['text'] for x in labels if x['state']=='conflict']
        if lines[i]['missing']:
            why.append('图注承诺的范围轮廓未在成片中连续检出')
        if ref:
            why.extend(compare(ref['sections'][i],actual))
            # A boundary belongs to the pair of selected shots. A cut that
            # repeats in this draft can be clean when its neighbour changes.
        if m['blocked']:
            why.append('实片内容或技术检查未通过')
        m['checks46']=dict(binding=labels,outline=lines[i],metrics=actual,risks=why)
        if why:
            m['blocked']=True
            m['flags'].extend(dict(frame=0,text=x) for x in why)
    need(revision_media.fingerprint(path)==proof['sha256'],'轮廓复核期间成片已变化')
    proof['schedule46']=dict(total=total,edges=edges)


def conclude(cfg,plan,report,proof):
    """Commit only on the actual final render. A rejected cut keeps its reasons."""
    ref=get_reference(cfg)
    layout=proof['schedule46']
    all_issues=[]
    out=[]
    for i,(r,m) in enumerate(zip(report['sections'],proof['sections'],strict=True)):
        checks=m['checks46']
        reasons=list(checks['risks'])
        if ref and layout['edges'][i]>ref['edges'][i]:
            reasons.append('相邻段重放超过参考片')
        if ref and layout['total']>ref['total'] and i==0:
            reasons.append(f"全片重复 {layout['total']} 帧，基准 {ref['total']} 帧")
        extra=[x['text'] for x in checks['binding'] if x['state']=='unknown']
        summary=deepcopy(r.get('quality46',{}))
        summary.update(checks,blocked=bool(reasons),risks=reasons+extra,
                       baseline=ref['title'] if ref else '本次方案',
                       decision='暂停交付，保留参考成片' if reasons else
                       ('通过成片基准检查' if ref else '仅核验本次成片，未指定历史基准'))
        out.append(summary)
        all_issues.extend(f'第 {i+1} 段，{z}' for z in reasons)
    for row,q in zip(report['sections'],out,strict=True):
        row['quality46']=q
    report['gate46']=dict(video=proof['sha256'],result=digest(plan),schema=digest(cfg),
        baseline=ref['video'] if ref else None,blocked=bool(all_issues),reasons=all_issues,**layout)
    return all_issues


def finish_single(cfg,plan,report,path):
    from . import narrative_selection as ns
    need(cfg['edition'] in (46,47) and all(len(x['screening']['candidates'])==1 and
        x['screening']['candidates'][0]['name']=='单稿' and
        x['screening']['candidates'][0]['plan']==digest(s)
        for x,s in zip(report['sections'],plan['segments'],strict=True)), '单稿与复核方案不匹配')
    proof=ns._verify(cfg,(plan,report,path))
    errors=conclude(cfg,plan,report,proof)
    for row,m in zip(report['sections'],proof['sections'],strict=True):
        row['screening'].update(stage='已复核' if not errors else '待复看',
            final={**m,'hash':proof['sha256']},winner='单稿',reasons=[row['quality46']['decision']])
    report['scope']='固定输入单稿回放。画面与口播复核完成，未加入新的模型评分。'
    return proof

def delivery_issues(report,video,inputs=None):
    gate=report.get('gate46') or {}
    if gate.get('blocked'):
        return gate.get('reasons') or ['防退步检查拦截，保留原成片']
    if inputs is not None:
        cfg=inputs.get('schema') or {}
        decision=inputs.get('decision') or {}
        try:
            ref=get_reference(cfg)
            valid=(cfg.get('edition') in (46,47) and gate.get('schema')==digest(cfg) and
                   gate.get('result')==digest(decision) and
                   gate.get('baseline')==(ref['video'] if ref else None) and
                   len(cfg['units'])==len(decision['segments'])==len(report['sections']) and
                   all(r.get('id')==s.get('id') for r,s in zip(cfg['units'],decision['segments'])))
        except (KeyError,TypeError,ValueError,AttributeError):
            valid=False
        if not valid:
            return ['本次工程的基准、分段或剪辑方案与核验记录不一致，请重新核验']
    if not (video and report.get('verified') and gate.get('blocked') is False and
            gate.get('video')==report.get('video')==video and
            gate.get('schema')==report.get('schema') and gate.get('result')==report.get('result')
            and report.get('sections') and all(
                row.get('quality46',{}).get('blocked') is False and
                row.get('screening',{}).get('stage')=='已复核' and
                (row['screening'].get('final') or {}).get('blocked') is False and
                (row['screening'].get('final') or {}).get('hash')==video
                for row in report['sections'])):
        return ['缺少本次导出的防退步核验，请复核实际成片']
    return []
