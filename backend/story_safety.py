"""Technical checks and editorial vetoes for a single editor's own two passes."""
from copy import deepcopy
from . import revision_review as rr, continuity, auto_director as ad, story_review as story
from . import context_link, aesthetic_review as aesthetic, content_watch


def bind(cfg,submitted,work,audit):
    linked=deepcopy(work);logs=[]
    for u,orig,s in zip(cfg['units'],submitted['segments'],work['segments'],strict=True):
        final,events=context_link.apply(cfg,u,orig,s)
        if cfg.get('edition') in (41,42,43,44,45,46,47):
            from .semantic_recheck import refine
            final, checks = refine(cfg, u, orig, final)
            events.extend(checks)
            if cfg['edition'] in (46,47):
                from . import binding46
                final, revised=binding46.apply(cfg,u,final)
                events.extend(revised)
                if cfg['edition']==47:
                    from .minimax47 import neutralize
                    final, extra=neutralize(cfg,u,final,submitted,orig,work)
                    events.extend(extra)
            events.sort(key=lambda e: e['frame'])
        rr.need(final['shots']==s['shots'] or u.get('locked'),'联动层不得更换已经确认的画面')
        linked['segments'][len(logs)]=final
        logs.append(events)
    _,out=rr.evaluate(cfg,linked)
    rr.need(out['summary']['errors']<=audit['summary']['errors'],'联动后出现新增硬错误')
    continuity.inspect(cfg,linked,out);aesthetic.inspect(cfg,linked,out)
    for u,s,old,row,events in zip(cfg['units'],linked['segments'],audit['sections'],out['sections'],logs,strict=True):
        row['linkage']=events
        auto=deepcopy(old['automation'])
        auto['edits'].extend(e for e in events if e['action'] not in ('review', 'keep'))
        auto['remaining']=[x['text'] for x in row['issues']]+[e['text'] for e in events if e['action']=='review']
        auto.update(after=ad._record(row,u),status='review' if auto['remaining'] else 'repaired' if auto['edits'] else 'kept')
        block=deepcopy(old['narrative']);choices=block['choices'];h=rr.digest(s)
        cost,flags,hits=story._facts(cfg,u,s)
        for c in choices:c['selected']=c['sha256']==h
        if not any(c['selected']for c in choices):
            choices.append(dict(selected=True,name='声画联动',sha256=h,plan=deepcopy(s),score=round(max(0,100-cost),2),
                                reason='。'.join(z['text'] for z in events)))
        pick=next(c for c in choices if c['selected'])
        auto['section_plans']=len(choices)
        block.update(cues=hits,flags=flags,summary=f"采用{pick['name']}，图注与声音复核 {len(events)} 处")
        row.update(automation=auto,narrative=block,changes=[x['text'] for x in auto['edits']],decision=old['decision'])
        chosen=row['aesthetics']['chosen']
        row['aesthetics']=dict(old['aesthetics'],chosen=chosen)
    out['summary']['changes']=sum(len(z['changes']) for z in out['sections'])
    return linked,out


def add_content(cfg,plan,report,path,proof):
    from .revision_media import fingerprint
    templates=report.get('label_templates')
    if cfg.get('verify_titles'):
        rr.need(all(rr.digest([i,label]) in (templates or {}) for i,s in enumerate(plan['segments'])
                    for label in s['labels']),'缺少图注渲染模板')
    data=content_watch.inspect(path,cfg,plan,templates)
    rr.need(fingerprint(path)==proof['sha256'],'实片在内容复核期间发生变化')
    for row,m in zip(proof['sections'],data,strict=True):
        row['content']=m
        row['penalty']=round(row['penalty']+m['penalty'],3)
        row['blocked']=row['blocked'] or m['blocked']
        row['flags'].extend(m['flags'])
    return proof


def guards(cfg,u,before,after,first,second):
    """A small aesthetic gain must not offset new factual damage."""
    stop=[]
    a=first['content'];b=second['content']
    if second['blocked']:stop.append('实拍冲突或技术异常，复审不能直接入选')
    if first['blocked']:return []
    lost=set(b['missed'])-set(a['missed'])
    if lost:stop.append('复审缺少已见实拍依据，'+'、'.join(sorted(lost)))
    if b['conflicts']>a['conflicts']:stop.append('复审的图注或动作冲突增加')
    if second['penalty']>first['penalty']+2:stop.append('复审新增实片异常')
    if first['relevance'] is not None and second['relevance']<first['relevance']-4:
        stop.append('语句直接覆盖明显下降')
    if a['samples'] and b['samples'] and b['uncertain']/b['samples']>a['uncertain']/a['samples']+.30:
        stop.append('复审待辨认画面比例上升，先保留可核对的一稿')
    if len(set(a['cue_hits'])-set(b['cue_hits']))>=2 and len(b['cue_hits'])<len(a['cue_hits']):
        stop.append('两个以上口播点丢失实拍支撑')
    if after!=before and second['score']<first['score']-1.5:stop.append('同段联合得分退步超过容差')
    return list(dict.fromkeys(stop))
