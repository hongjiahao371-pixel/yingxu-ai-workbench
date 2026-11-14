"""Apply chosen style attributes, never a previous product's text or recording."""
import copy,json,re
from . import core,editorial,production as pr

ATTRS=('size','on_light','emphasis','primary_color','secondary_color','animation','max_width')
DEFAULT={'id':'review-clean','name':'清爽双行 · 数码评测','version':1,'label':{'size':1,'on_light':False,'emphasis':True,'primary_color':'#FFFFFF','secondary_color':'#85AFFF','animation':'reveal','max_width':.46},
 'grade':{'profile':'neutral','rgb_gains':[1,1,1],'midtone_delta':.025,'saturation':.98,'brightness':0,'stabilization':'none','denoise':False},
 'sound':{'music_db':-25,'sfx_db':-16,'animation_effects':{'reveal':'click','fade':'pop','none':'chime'}},
 'scope':'调色仅为起点；保留每条素材的 LUT、增稳与降噪，试听录音不改。'}

def folder():
    p=core.DATA/'style_packs';p.mkdir(exist_ok=True);return p
def load(ident):
    if ident==DEFAULT['id']:return copy.deepcopy(DEFAULT)
    if not re.fullmatch('[a-f0-9]{16}',ident):raise ValueError('风格包编号无效')
    path=folder()/(ident+'.json')
    if not path.is_file():raise ValueError('风格包不存在')
    return json.loads(path.read_text('utf8'))
def listing(args=None):return {'items':[DEFAULT,*[json.loads(p.read_text('utf8')) for p in sorted(folder().glob('*.json'))]]}
def capture(args):
    from .visual_editor import context
    p=core.get_project(args['project_id'])
    if p['revision']!=args['expected_revision']:raise ValueError('工程版本已变化')
    s,labels,_=context(p,args['scene_id'])
    if not labels:raise ValueError('该镜头没有可保存的产品标识')
    name=args['name'].strip()
    if not 1<=len(name)<=80:raise ValueError('风格包名称需为 1–80 字')
    g=copy.deepcopy(s.get('finishing_grade') or DEFAULT['grade'])
    if p.get('production'):
        m=p['production']['plan'];t=next(x for x in m['scenes'] if x['scene_id']==s['id']);g=copy.deepcopy(m['assets'][t['asset']]['grade'])
    else:g.update(brightness=s.get('exposure',0)*.2,saturation=s.get('saturation',1))
    if g['profile']!='neutral':raise ValueError('旧项目内置还原曲线不能跨素材套用，请先使用 neutral 与独立 LUT')
    pack=copy.deepcopy(DEFAULT);pack.update(id=core.uid(),name=name,created=core.now(),source={'project_id':p['id'],'revision':p['revision'],'scene_id':s['id']})
    pack['label'].update({k:labels[0][k] for k in ATTRS if k in labels[0]});pack['grade']=g
    pack['sound'].update(music_db=p['music_db'],sfx_db=p['sfx_db'])
    core.write_json(folder()/(pack['id']+'.json'),pack);return pack

def apply(args):
    with core.TASK_LOCK,core.LOCK:
        p=core.get_project(args['project_id']);core.ensure_idle(p['id'])
        if p['revision']!=args['expected_revision']:raise ValueError('工程版本冲突')
        if p.get('production'):raise ValueError('请先返回源时间线，应用风格后重新准备精剪；已确认的完整混音可保留')
        pack=load(args['pack_id']);ids=set(args['scene_ids']);parts=set(args.get('parts',['labels']))
        if not ids or ids-{s['id'] for s in p['scenes']}:raise ValueError('请明确选择有效镜头')
        if not parts or parts-{'labels','color','sound'}:raise ValueError('风格应用范围无效')
        if 'sound' in parts and p['audio_mode']=='mixed':raise ValueError('完整混音模式不能改配乐或音效')
        q=copy.deepcopy(p);changes=[];skipped=[];assets={a['id']:a for a in p['assets']}
        for s in q['scenes']:
            if s['id'] not in ids:continue
            if s.get('locked'):skipped.append({'scene_id':s['id'],'reason':'镜头已锁定'});continue
            if 'labels' in parts:
                if s['id'] in p.get('visual_protection',{}):skipped.append({'scene_id':s['id'],'reason':'人工标识保护'})
                else:
                    for l in s.get('labels',[]):l.update(copy.deepcopy(pack['label']))
                    if s.get('labels'):changes.append({'scene_id':s['id'],'part':'labels'})
            if 'color' in parts and assets[s['asset_id']]['kind'] in ('video','image'):
                g=copy.deepcopy(pack['grade']);old=s.get('finishing_grade') or {}
                g.update(stabilization=old.get('stabilization','vidstab') if s.get('stabilize') else 'none',denoise=bool(s.get('denoise')))
                pr.grade(g);s.update(finishing_grade=g,exposure=g.get('brightness',0)/.2,saturation=g['saturation'])
                changes.append({'scene_id':s['id'],'part':'color'})
        if 'sound' in parts:
            q.update(music_db=pack['sound']['music_db'],sfx_db=pack['sound']['sfx_db'])
            changes.append({'part':'sound_levels','scope':'全片配乐与音效总增益；试听轨不改变'})
            from . import sound_design as sd
            existing=copy.deepcopy(p.get('sound_design'))
            if existing and not sd.current_design(p):raise ValueError('现有声音方案已过期，请先核对后恢复')
            d=existing or {'origin':'agent_explicit','summary':'风格包标识配对音效','cues':[],'music':{'mode':'selected' if p.get('music') else 'none','segments':[]},'music_bindings':{},'reference_required':False,'reference_signature':''}
            position=0
            for s in q['scenes']:
                if s['id'] in ids and not s.get('locked') and s['id'] not in p.get('visual_protection',{}) and s.get('labels') and not any(c['scene_id']==s['id'] for c in d['cues']):
                    l=s['labels'][0];kind=pack['sound']['animation_effects'].get(l.get('animation','fade'),'pop');off=l.get('start',0)
                    lo=position+off;hi=lo+len(sd.synth_effect(kind))/sd.SR
                    cue={'scene_id':s['id'],'offset':off,'type':kind,'gain_db':-18,'reason':'对应标识 '+l['primary'],'evidence_segments':[]}
                    if not any(lo<x['end'] and hi>x['start'] for x in p.get('listening',[])):
                        try:sd.validate_cues([*d['cues'],cue],q)
                        except ValueError:skipped.append({'scene_id':s['id'],'reason':'保留音效间隔与密度限制'})
                        else:d['cues'].append(cue);changes.append({'scene_id':s['id'],'part':'paired_sound','effect':kind})
                position+=s['frames']/p['fps']
            d.update(timeline_signature=sd.timeline_signature(q),listening_signature=sd._h(q.get('listening',[])),created=core.now())
            d['plan_id']=sd._h({k:v for k,v in d.items() if k!='plan_id'});q['sound_design']=d;q['auto_sfx']=False
            q['active_style_pack']={'id':pack['id'],'version':pack['version'],'parts':sorted(parts)}
        issues=editorial.label_issues(q)
        if issues:raise ValueError(issues[0]['text'])
        from .visual_editor import guard
        guard(p,q)
        # Label/color edits keep an existing sound cue's timing basis intact.
        if q.get('sound_design'):
            from .sound_design import sound_scenes
            q['audio_scene_basis']=copy.deepcopy(sound_scenes(p))
        result={'revision':p['revision'],'changes':changes,'skipped':skipped,'animation_effects':pack['sound']['animation_effects'],'can_apply':True}
        if args.get('dry_run',True):return dict(result,dry_run=True)
        if not changes:return dict(result,changed=False)
        core.commit_change(p,q,'应用风格包 · '+pack['name']);return dict(result,revision=q['revision'],version_id=q['versions'][-1]['id'],changed=True)
