"""Budgeted proxy screening before full-resolution assembly."""
from math import isfinite
from . import opening_options, revision_review as rr, story_arc, opening_review


def choose(cfg,u,s,renderer):
    from .narrative_selection import relevance
    rows=[];candidates=opening_options.options(cfg,u,s)[:3]
    for i,item in enumerate(candidates):
        shot=item['segment']
        media=renderer(cfg,u,shot,i)
        rr.need(media['frames']==u['frames'] and all(isfinite(media[k]) for k in ('motion','brightness','detail')),'开场试剪不完整')
        arc=story_arc.profile(cfg,u,shot)
        lead=opening_review.inspect(cfg,u,shot)
        rel=relevance(cfg,u,shot)['score']
        m=media['motion']
        pixels=min(1.8,m*.52)-min(3,max(0,m-15)*.15)
        if not 28<=media['brightness']<=230:pixels-=3
        if rows and media['detail']<.40*rows[0]['media']['detail']:pixels-=1.7
        turn=lead.get('turn') or {}
        match=1.3 if turn.get('life_ok') and turn.get('turn_ok') and turn.get('cut') else 0
        merit=(rel or 0)*.38-arc['penalty']-lead['penalty']+pixels+match
        rows.append(dict(name=item['name'],reason=item['reason'],plan=rr.digest(shot),media=media,shots=shot['shots'],
            score=round(merit,3),moment=lead['first']['active_frames'],relevance=rel,penalty=arc['penalty']))
    winner=max(range(len(rows)),key=lambda n:rows[n]['score'])
    if rows[winner]['score']<rows[0]['score']+.85:winner=0
    trace=dict(selected=winner,candidates=rows)
    note=dict(frame=0,action='apply' if winner else 'keep',kind='开场试剪',
        text='完整试剪 '+str(len(rows))+' 版。'+'、'.join(r['name']+' '+str(r['score']) for r in rows)+
        '。选用'+rows[winner]['name']+'，综合语义、首秒画面与转折。差距不足 0.85 保留原方案')
    return candidates[winner]['segment'],trace,note


def review(cfg,draft,notes,renderer,submitted=None):
    traces={}
    from .minimax47 import enabled
    reserve=(cfg.get('edition') in (45,46,47) and submitted and renderer and
             (getattr(renderer,'panel',None) or enabled(cfg)))
    def tune(i,u):
        s=draft['segments'][i]
        s,updates=story_arc.tune(cfg,u,s,draft)
        notes[i].extend(updates)
        if cfg.get('edition') in (42,43,44,45,46,47) and submitted:
            from . import performance_cut
            s,updates=performance_cut.preserve(cfg,u,submitted['segments'][i],s)
            notes[i].extend(updates)
        return s
    if reserve:
        # Resolve existing later protections before the opening can borrow a take.
        for i,u in enumerate(cfg['units']):
            draft['segments'][i]=tune(i,u)
    for i,u in enumerate(cfg['units']):
        s=draft['segments'][i] if reserve else tune(i,u)
        if u.get('opening') and renderer:
            if cfg.get('edition') in (42,43,44,45,46,47) and submitted:
                later=[x for o in draft['segments'][i+1:] for x in o['shots']]
                from . import performance_cut
                allocation=None
                if reserve and u['opening'].get('evidence'):
                    from .supply45 import Reservation,blocked
                    if not blocked(submitted,submitted['segments'][i],draft,s):
                        allocation=Reservation(cfg,i,draft['segments'])
                s,traces[i],note=performance_cut.choose(cfg,u,submitted['segments'][i],s,renderer,later,reservation=allocation)
                if allocation:allocation.finish(s,traces[i],notes)
                choice=traces[i]['candidates'][traces[i]['selected']]
                notes[i].append(dict(frame=0,kind='表情与转折',action='keep',text=choice['expression']['summary']))
                if 'story' in choice:
                    notes[i].append(dict(frame=0,kind='逐句证据',action='keep',text=choice['story']['summary']))
            else:s,traces[i],note=choose(cfg,u,s,renderer)
            notes[i]=[n for n in notes[i] if n['kind'] not in ('首镜动势','连续照片','开场检查','生活铺垫','转折落点')]
            notes[i].append(note)
            lead=opening_review.inspect(cfg,u,s)
            notes[i].append(dict(frame=0,kind='开场检查',action='keep',text=lead['summary']))
            notes[i].extend(dict(frame=f['frame'],action='review',kind=f['kind'],text=f['detail']) for f in lead['flags'])
        arc=story_arc.profile(cfg,u,s)
        if arc['cues']:
            notes[i].append(dict(frame=0,action='keep',kind='段落起承',text=arc['summary']))
        notes[i].extend(dict(**row,action='review',kind='段落复查') for row in arc['notes'])
        draft['segments'][i]=s
    return traces
