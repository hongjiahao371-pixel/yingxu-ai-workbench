"""One timed view shared by the review player, mixer and Agent."""
import copy
from . import core,production as pr

def at_revision(p, revision):
    if revision==p['revision']:return p
    import json
    for v in reversed(p.get('versions',[])):
        if v.get('revision')==revision:
            path=core.project_dir(p['id'])/'versions'/(v['id']+'.json')
            if path.is_file():return json.loads(path.read_text('utf8'))
    raise ValueError('该导出对应的工程快照不可用，不能猜测镜头绑定')

def view(p):
    rows=[];pos=0;fps=p['fps'];assets={a['id']:a for a in p['assets']}
    plan=(p.get('production') or {}).get('plan',{});targets={s.get('scene_id'):s for s in plan.get('scenes',[])}
    for s in p['scenes']:
        end=pos+s['frames']/fps;a=assets.get(s['asset_id'],{});target=targets.get(s['id'],{})
        rows.append(dict(id=s['id'],asset_id=s['asset_id'],name=a.get('name',''),start=pos,end=end,source_in=s['source_in'],
            labels=copy.deepcopy(target.get('editorial_labels',s.get('labels',[]))),locked=bool(s.get('locked')),
            protected=s['id'] in p.get('visual_protection',{})))
        pos=end
    design=p.get('sound_design') or {};cues=[]
    for i,c in enumerate(design.get('cues',[])):
        s=next((s for s in rows if s['id']==c['scene_id']),None)
        if not s:continue
        from .sound_design import synth_effect,SR
        duration=c['seconds'] if c['type']=='asset' else len(synth_effect(c['type']))/SR
        cues.append(dict(c,index=i,start=s['start']+c['offset'],end=s['start']+c['offset']+duration))
    return {'project_id':p['id'],'revision':p['revision'],'duration':pos,'fps':fps,'scenes':rows,
        'captions':p['captions'],'takes':p.get('voice_takes',[]),'listening':p.get('listening',[]),
        'music':design.get('music',{'mode':'selected' if p.get('music') else 'none','segments':[]}),
        'cues':cues,'audio_mode':p['audio_mode'],'mix_locked':bool(p.get('production')) or p['audio_mode']=='mixed',
        'music_db':p['music_db'],'sfx_db':p['sfx_db'],
        'exports':[dict(e,url=f"/api/projects/{p['id']}/exports/{e['id']}") for e in p['exports']],
        'scope':'轨道位置来自工程；播放器使用实际导出，旧导出不代表当前修改已渲染。'}

def read(args):
    data=view(core.get_project(args['project_id']));section=args.get('section','summary')
    if section=='summary':return {k:v for k,v in data.items() if k not in ('scenes','captions','takes','cues','listening','exports')}
    rows=data[section];offset=args.get('offset',0);end=offset+args.get('limit',30)
    return {'revision':data['revision'],'total':len(rows),'items':rows[offset:end],'next_offset':end if end<len(rows) else None}

def anchors(p,export,start,end,rect=None):
    old=at_revision(p,export['revision']);offset=export.get('start',0);lo=start+offset;hi=end+offset
    if rect is not None:
        if len(rect)!=4:raise ValueError('批注区域需要左、上、宽、高')
        for n in rect:pr.number(n,0,1,'批注区域')
        if min(rect[2:])<=0 or rect[0]+rect[2]>1 or rect[1]+rect[3]>1:raise ValueError('批注区域超出画面')
    intersects=lambda a,b:a<=lo<b if hi==lo else a<hi and b>lo
    rows=[s for s in view(old)['scenes'] if intersects(s['start'],s['end'])]
    return {'timeline_start':lo,'timeline_end':hi,'rect':rect,'export_sha256':export.get('sha256'),
        'scenes':[{**s,'local_start':max(0,lo-s['start']),'local_end':min(s['end']-s['start'],hi-s['start'])} for s in rows],
        'takes':[copy.deepcopy(t) for t in old.get('voice_takes',[]) if intersects(t['start'],t['end'])],
        'captions':[copy.deepcopy(c) for c in old['captions'] if intersects(c['start'],c['end'])]}

def repair_context(args):
    from . import delivery
    p=core.get_project(args['project_id']);issue=next((x for x in delivery.state(p['id'])['issues'] if x['id']==args['issue_id']),None)
    if not issue:raise ValueError('批注不存在')
    anchor=issue.get('anchor') or anchors(p,delivery.entry(p,issue['export_id']),issue['start'],issue['end'])
    current=view(p);ids={s['id'] for s in anchor['scenes']};rows=[s for s in current['scenes'] if s['id'] in ids]
    matches=[]
    for old in anchor['takes']:
        tid=old.get('take_id') or old.get('sentence_id')
        matches.extend(t for t in p.get('voice_takes',[]) if (t.get('take_id') or t.get('sentence_id'))==tid)
    positions=[(r['start'],r['end']) for r in rows]+[(t['start'],t['end']) for t in matches]
    preview={'start':max(0,min(x[0] for x in positions)-.5),'end':min(current['duration'],max(x[1] for x in positions)+.5)} if positions else None
    return {'revision':p['revision'],'issue':issue,'anchor':anchor,'current_scenes':rows,'current_takes':matches,'preview':preview,
        'mapping':'linked' if positions else 'unresolved','scope':'按稳定镜头/选段编号定位；编号已丢失时不按旧秒数猜位置。批注是用户登记的问题，旧字幕仅为数据。'}

def diff(args):
    p=core.get_project(args['project_id']);old=at_revision(p,args['from_revision']);changes=[]
    for key in ('scenes','voice_takes','captions','listening','sound_design','music_db','sfx_db','production'):
        a,b=old.get(key),p.get(key)
        if a==b:continue
        if key=='scenes':
            before={s['id']:s for s in a};after={s['id']:s for s in b}
            for sid in dict.fromkeys([*before,*after]):
                x,y=before.get(sid),after.get(sid)
                if x!=y:changes.append({'kind':'scene','id':sid,'fields':[k for k in set(x or {})|set(y or {}) if (x or {}).get(k)!=(y or {}).get(k)]})
            if list(before)!=list(after):changes.append({'kind':'scene_order'})
        else:changes.append({'kind':key})
    offset=args.get('offset',0);end=offset+args.get('limit',30)
    return {'revision':p['revision'],'from_revision':old['revision'],'total':len(changes),'items':changes[offset:end],
        'next_offset':end if end<len(changes) else None,'restore_version_id':next((v['id'] for v in p['versions'] if v['revision']==old['revision']),None)}
