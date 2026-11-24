"""Executable review conventions; evidence gaps stay visible to users and agents."""
from __future__ import annotations
import copy, math, re
from collections import Counter
from pathlib import Path
from . import core
from .label_renderer import load_style, make_label, composite_at

PROFILE = {
    'id': 'tech-review-v1', 'name': '数码评测精剪', 'version': 1,
    'description': '产品对应的双行标识、自然明亮调色、完整口播与公平试听。',
    'rules': [
        '重录按语义选出正确完整的一遍，保留尾字，不机械保留最后一遍。',
        '核对真实素材与运镜起点，画面与当句论点对应。',
        '核对 Log 模式与 LUT，转换后逐镜头调色和必要增稳。',
        '型号与参数两行对齐产品，固定字形与坐标；普通项灰色、重点克制蓝光。',
        '音箱每次每款试听默认 10 秒，同组同乐句；试听时其余声音静音。',
        '局部修订仅改授权范围，已认可的画面和音轨保持。',
        '自动检测、抽帧、连续帧和实际耳听分别记录，不能互相冒充。'
    ],
    'scope': '可执行约束与制作起点，不代表自动获得商业成片审美验收。'
}

def enabled(p):
    return p.get('editing_profile') == PROFILE['id']

def style_for(p):
    style = load_style()
    scale = p['width'] / 1920
    style['canvas'] = [p['width'], p['height']]
    for key in ('primary_size','secondary_size','line_offset','padding','safe_margin'):
        style[key] = max(1, round(style[key] * scale))
    return style

def label_layers(p, scene):
    style = style_for(p)
    result = []
    for label in scene.get('labels', []):
        layers = layers_for_label(p, label, style)
        result.append((label.get('start',0), label.get('end',scene['frames']/p['fps']), layers))
    # Legacy title content can use the new type treatment without deleting it.
    if not result and scene.get('title') and enabled(p):
        layers = make_label(scene['title'],'',p['width']*.5,p['height']*.10,style=style,max_width=p['width']*.85)
        result.append((0,scene['frames']/p['fps'],layers))
    return result


def layers_for_label(p, label, style=None):
    """One raster implementation for the editor, generic export and finishing export."""
    style = copy.deepcopy(style or style_for(p))
    size = label.get('size', 1)
    for key in ('primary_size', 'secondary_size', 'line_offset'):
        style[key] = round(style[key] * size)
    tone = 'dark' if label.get('on_light') else 'light'
    for key in ('primary', 'secondary'):
        if label.get(key+'_color'):
            style['colors'][tone+'_'+key] = label[key+'_color']
            if key == 'secondary': style['colors'][tone+'_accent'] = label[key+'_color']
    layers = make_label(label['primary'], label.get('secondary',''),
        label['x']*p['width'], label['y']*p['height'], style=style,
        on_light=label.get('on_light',False), emphasis=label.get('emphasis',True),
        max_width=p['width']*label.get('max_width',.46))
    for layer in layers: layer['animation'] = label.get('animation','fade')
    return layers

def paint_labels(im, cached, local, style):
    for start,end,layers in cached:
        im = composite_at(layers,local-start,end-start,background=im,style=style)
    return im.convert('RGB')

def label_issues(p):
    issues=[]
    fields={'primary','secondary','x','y','on_light','emphasis','start','end','max_width','size','primary_color','secondary_color','animation'}
    for i,s in enumerate(p['scenes']):
        try:
            labels=s.get('labels',[])
            if not isinstance(labels,list) or len(labels)>8:raise ValueError('每镜头最多 8 个标识')
            for label in labels:
                if not isinstance(label,dict) or set(label)-fields:raise ValueError('标识包含不支持的参数')
                if not isinstance(label.get('primary'),str) or not isinstance(label.get('secondary',''),str):raise ValueError('标识需要文字内容')
                if len(label['primary'])>80 or len(label.get('secondary',''))>100:raise ValueError('请精简过长标识')
                if label.get('animation','fade') not in ('fade','reveal','none'):raise ValueError('标识动画无效')
                size=label.get('size',1)
                if type(size) not in (int,float) or not math.isfinite(size) or not .6<=size<=1.8:raise ValueError('标识字号比例应为 0.6–1.8')
                for key in ('primary_color','secondary_color'):
                    if key in label and (not isinstance(label[key],str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',label[key])):raise ValueError('标识颜色需要 #RRGGBB')
                for key in ('on_light','emphasis'):
                    if key in label and type(label[key]) is not bool:raise ValueError('标识明暗选项无效')
                a,b=label.get('start',0),label.get('end',s['frames']/p['fps'])
                if not all(isinstance(v,(int,float)) and math.isfinite(v) for v in [a,b,label.get('x'),label.get('y'),label.get('max_width',.46)]):raise ValueError('坐标和时间必须为有效数值')
                if not 0<=a<b<=s['frames']/p['fps']+.001:raise ValueError('标识时间超出本镜头')
                if not 0<label.get('max_width',.46)<=1:raise ValueError('标识宽度无效')
            if labels or (enabled(p) and s.get('title')):label_layers(p,s)
        except (KeyError,TypeError,ValueError,FileNotFoundError) as exc:
            issues.append({'severity':'error','code':'label','scene_id':s['id'],'text':f'镜头 {i+1} 标识：{exc}'})
    return issues

def editorial_issues(p):
    issues=label_issues(p)
    duration=sum(s['frames'] for s in p['scenes'])/p['fps'] if p['scenes'] else p.get('voice_duration',0)
    eps=.51/p['fps']
    assets={a['id']:a for a in p['assets']}
    seen={};spans=[]
    for i,take in enumerate(p.get('voice_takes',[])):
        if not isinstance(take,dict):
            issues.append({'severity':'error','code':'take','text':'口播选段格式无效'});continue
        sentence=take.get('sentence_id')
        if not isinstance(sentence,str) or not sentence:
            issues.append({'severity':'error','code':'take','text':'口播选段缺少语义句子编号'});continue
        if sentence in seen and not take.get('intentional_repeat'):
            issues.append({'severity':'error','code':'repeat_take','text':f'同一句口播被保留多次：{sentence}'})
        seen[sentence]=i
        try:
            a,b=take['start'],take['end']
            if not all(isinstance(v,(int,float)) and math.isfinite(v) for v in (a,b)) or not 0<=a<b<=duration+eps:raise ValueError()
            if any(a<y-eps and b>x+eps for x,y in spans):raise ValueError()
            spans.append((a,b))
            if take.get('speed',1)!=1:raise ValueError()
        except (KeyError,TypeError,ValueError):issues.append({'severity':'error','code':'take','text':f'口播选段 {sentence} 时间重叠、越界或改变了语速'})
    listening=[]
    for i,item in enumerate(p.get('listening',[])):
        try:
            if set(item)-{'start','end','asset_id','source_in','gain_db','product','group','target_seconds'}:raise ValueError('含不支持的试听处理参数')
            a,b,source=item['start'],item['end'],item['source_in']
            gain=item.get('gain_db',0);target=item.get('target_seconds',10)
            if not all(isinstance(v,(int,float)) and math.isfinite(v) for v in (a,b,source,gain,target)):raise ValueError('时间和增益无效')
            if not (0<=a<b<=duration+eps and source>=0 and -30<=gain<=12 and target>0):raise ValueError('时间或增益越界')
            if abs(b-a-target)>eps:raise ValueError(f'每款应为 {target:g} 秒，当前 {b-a:.2f} 秒')
            asset=assets.get(item['asset_id'])
            if not asset or asset['kind'] not in ('audio','video') or not Path(asset['path']).is_file():raise ValueError('缺少实际录音素材')
            if source+b-a>asset['duration']+eps:raise ValueError('实际录音长度不足')
            if any(a<y-eps and b>x+eps for x,y in listening):raise ValueError('试听片段重叠')
            listening.append((a,b))
        except (KeyError,TypeError,ValueError) as exc:
            issues.append({'severity':'error','code':'listening','text':f'试听 {i+1}：{exc}'})
    return issues

def quality_report(p):
    from .media import validate_plan
    issues=validate_plan(p)
    if p.get('suspended_sound_design'):issues.append({'severity':'error','code':'sound_suspended','text':'声音方案仍在暂存，先完成画面修改并恢复原配乐音效，或明确替换方案，再导出。'})
    if p.get('production'):
        from .production import status
        issues.extend({'severity':'error','code':'production_stale','text':x} for x in status(p,True)['issues'])
    from . import sound_coverage
    coverage=sound_coverage.report(p);issues.extend(coverage['issues'])
    normalized=[re.sub(r'\W+','',c.get('text','')).lower() for c in p['captions']]
    for text,n in Counter(normalized).items():
        if len(text)>=8 and n>1:issues.append({'severity':'review','code':'possible_repeat','text':f'字幕中出现 {n} 次相同长句，请核对口播重录：{text[:55]}'})
    if not p.get('voice_takes') and (p.get('narration') or p.get('captions')):
        issues.append({'severity':'review','code':'unverified_takes','text':'尚无逐句选段记录，不能确认口播重录已清理干净。'})
    if p.get('voice_compilation'):
        issues.append({'severity':'review','code':'voice_cut_review','text':'已执行口播选段并保存源片映射；仍需回听剪点、尾字，以及确认选择的是正确一遍。'})
    if p.get('listening') and p.get('audio_mode')=='mixed':issues.append({'severity':'review','code':'mixed_audio','text':'使用既有完整混音，试听分轨无法独立验证；保留原混音。'})
    if any(a.get('log_profile') in ('dlog','dlog2','dlog_m') for a in p['assets']):issues.append({'severity':'review','code':'grade_review','text':'LUT 是色彩转换，仍需逐镜头检查曝光、白平衡和增稳效果。'})
    from . import content_audit
    content=content_audit.summary(p)
    if any(content['counts'].values()):
        issues.append({'severity':'review','code':'content_candidates','text':'文稿顺序、型号拼写或画面描述存在待核对候选；运行 content_audit 分页定位。候选不自动阻止渲染，也不代表已确认错误。','counts':content['counts']})
    return {'revision':p.get('revision',0),'ready_for_render':not any(i['severity']=='error' for i in issues),'content_audit':content,
        'issues':issues,'profile':p.get('editing_profile'),'scenes':len(p['scenes']),
        'listening_count':len(p.get('listening',[])),'music_coverage':sound_coverage.summary(coverage),
        'evidence_scope':'工程结构、选段记录与时间检查；未代替实际耳听、逐帧目视或客户验收。'}

def apply_profile(pid,revision):
    with core.TASK_LOCK,core.LOCK:
        core.ensure_idle(pid);p=core.get_project(pid)
        if p.get('revision',0)!=revision:raise ValueError('工程已更新，请刷新后再应用风格')
        q=copy.deepcopy(p);q['editing_profile']=PROFILE['id']
        return core.commit_change(p,q,'应用数码评测精剪规范')
