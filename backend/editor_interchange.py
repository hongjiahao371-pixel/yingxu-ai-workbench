"""Local NLE interchange. Explicit losses, inspected imports, never edits source projects.

FCP7 XML is the interchange format for Premiere/Resolve, not their proprietary
project format. Jianying support is for readable JSON drafts, via pyJianYingDraft.
"""
from __future__ import annotations
import copy, hashlib, json, math, os, re, shutil, time
from pathlib import Path
from urllib.parse import unquote, urlsplit
import numpy as np
import soundfile as sf
from PIL import Image
from defusedxml import ElementTree as SafeET
from . import core, media, production as pr
from .editor_client_checks import client_check, client_checks

TARGETS={'otio':'OTIO','premiere':'Premiere Pro','resolve':'DaVinci Resolve','jianying':'剪映专业版'}
MAX_SIZE=50*1024**2


def _prepare_fcp_xml(path):
    """Premiere on Windows treats file:///C:/ as a UNC path; use localhost.

    Keep percent encoding intact (including Chinese, spaces and literal %).
    OTIO's XML writer also emits duplicate clip rates; retain one.
    """
    import xml.etree.ElementTree as ET
    root=SafeET.parse(path).getroot()
    for entry in root.findall('.//pathurl'):
        url=urlsplit(entry.text or '')
        if url.scheme=='file' and not url.netloc:
            entry.text='file://localhost'+url.path
    for clip in root.findall('.//clipitem'):
        for duplicate in clip.findall('rate')[1:]:clip.remove(duplicate)
    from .fcp_audio import stereo_export
    stereo_export(root)
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding='utf-8',xml_declaration=True)

def local_path(value,base):
    """Never download remote references or interpret a project as executable code."""
    if not isinstance(value,str) or not value or '\x00' in value:raise ValueError('素材路径为空或无效')
    if value.startswith('file:'):
        url=urlsplit(value)
        if url.query or url.fragment:raise ValueError('素材 URI 包含不支持的查询或片段')
        value=unquote(url.path)
        if url.netloc and url.netloc!='localhost':value='//'+url.netloc+value
        elif len(value)>3 and value[0]=='/' and value[2]==':':value=value[1:]
    elif '://' in value:raise ValueError('只接受本地素材，不会下载远程引用')
    if value.startswith(('\\\\.\\','\\\\?\\')):raise ValueError('不接受设备路径')
    path=Path(value)
    return str((path if path.is_absolute() else base/path).resolve())

def number(value,lo=0,hi=10800):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not lo<=value<=hi:raise ValueError('工程包含无效或超限数值')
    return float(value)

def read_file(path):
    if not path.is_file() or path.stat().st_size>MAX_SIZE:raise ValueError('工程文件不存在或超过 50 MB')
    return path.read_bytes()

def capabilities():
    return {'targets':TARGETS,'export_modes':['source','finished'],'audio_layouts':['mix','stems','original'],
        'imports':['Final Cut Pro 7 XML (.xml)','OpenTimelineIO (.otio)','剪映明文草稿 draft_content.json'],
        'preserved':['顺序剪点、原片入点、画面空隙','本地素材引用','音频剪点、固定音量和立体声路由；导入同时保存混音和可再交接的音频片段','工作台口播/BGM/音效/试听分轨（母带处理前），另附参考混音','SRT 字幕文字与时间'],
        'limits':['不直接读写 .prproj / .drp，也不把 XML 改扩展名伪装原生工程','不支持加密剪映草稿或保证所有剪映版本兼容','重叠视频、嵌套、转场和变速需先在原软件整理或渲染','原生效果需明确选择只取剪点，或使用保留成片画面交接','当前工作台导入接受整数帧率；非整数帧率不擅自重定时'],
        'application_verified':False, 'client_checks':client_checks(),
        'verification_scope':'版本实测使用独立短片；不代表每个导出工程都已在目标软件验收。'}

def _source_warnings(p):
    names=[]
    for s in p['scenes']:
        if any(s.get(k) for k in ('labels','title','finishing_grade','stabilize','mosaic','redactions','crop','denoise')) or s.get('exposure',0) or s.get('saturation',1)!=1:names.append(s['id'])
    if any(a.get('lut') for a in p['assets']):names.append('LUT')
    warnings=(['原片模式未转换标识、调色、LUT、增稳、裁剪或打码：'+str(len(names))+' 处；需保留外观请用成片画面模式。'] if names else [])
    overlays=sum(len(s.get('overlays') or []) for s in p['scenes'])
    if overlays:
        warnings.append(f'原片模式仅交接主视频轨，未转换 {overlays} 项画中画或透明叠层。要保留这些画面，请先完整导出，再选择“保留成片画面”交接。')
    return warnings

def export_project(pid,task,revision,target='otio',mode='source',audio_layout='mix'):
    import opentimelineio as otio
    from .project_transfer import source_handoff
    if target not in TARGETS or mode not in ('source','finished'):raise ValueError('交接软件或模式无效')
    p=core.get_project(pid)
    if p['revision']!=revision:raise ValueError('工程版本已变化')
    from . import editor_audio
    editor_audio.validate(p,audio_layout)
    from .production_build import input_paths
    inputs=input_paths(p)
    if p.get('production'):inputs.append(p['production']['plan']['audio'])
    input_stamps={path:pr.stamp(path) for path in inputs}
    assets={a['id']:a for a in p['assets']}
    if mode=='source' and any(assets[s['asset_id']]['kind']=='graphic' for s in p['scenes']):raise ValueError('时间线含代码图形，请先完整渲染并选择“保留成片画面”，避免交接为空画面')
    final=None
    if mode=='finished':
        final=next((e for e in reversed(p['exports']) if e.get('kind')=='完整成片' and e.get('revision')==revision),None)
        if not final or not Path(final['path']).is_file():raise ValueError('请先导出当前版本的完整成片，再保留成片画面交接')
        if not final.get('sha256') or pr.sha(final['path'])!=final['sha256']:raise ValueError('成片内容已变化，请重新渲染')
        final_stamp=pr.stamp(final['path'])
    result=source_handoff(pid,task,revision);folder=Path(result['folder']);timeline=otio.adapters.read_from_file(result['path'])
    fps=p['fps'];length=sum(s['frames'] for s in p['scenes']);pos=0;quantized=[]
    rt=otio.opentime.RationalTime;tr=otio.opentime.TimeRange
    timeline.global_start_time=rt(0,fps)
    for s,clip in zip(p['scenes'],timeline.tracks[0]):
        a=assets[s['asset_id']];path=final['path'] if final else a['path'];start=pos/fps if final else s['source_in'];duration=length/fps if final else max(a.get('duration',0),start+s['frames']/fps)
        clip.media_reference=otio.schema.ExternalReference(target_url=Path(path).resolve().as_uri(),available_range=tr(rt(0,fps),rt(math.ceil(duration*fps),fps)))
        if target in ('premiere','resolve'):
            snapped=round(start*fps)/fps
            if abs(snapped-start)>1e-7:quantized.append({'scene_id':s['id'],'requested':start,'actual':snapped})
            start=snapped
        clip.source_range=tr(rt(start*fps,fps),rt(s['frames'],fps));pos+=s['frames']
        clip.media_reference.metadata['fcp_xml']={'media':{'video':{'samplecharacteristics':{'width':str(p['width'] if final else a.get('width',p['width'])),'height':str(p['height'] if final else a.get('height',p['height']))}}}}
    mix=local_path(timeline.tracks[1][0].media_reference.target_url,folder)
    if final:
        mix=str(folder/'finished_mix.wav')
        media.run(['ffmpeg','-v','error','-y','-i',final['path'],'-vn','-t',length/fps,'-ar','48000','-ac','2','-c:a','pcm_s24le',mix],task,1800)
    audio_clip=timeline.tracks[1][0]
    audio_clip.media_reference=otio.schema.ExternalReference(target_url=Path(mix).resolve().as_uri(),available_range=tr(rt(0,fps),rt(length,fps)))
    audio_clip.media_reference.metadata['fcp_xml']={'media':{'audio':{'channelcount':'2','samplecharacteristics':{'depth':'24','samplerate':'48000'}}}}
    timeline.tracks.metadata['fcp_xml']={'media':{'video':{'format':{'samplecharacteristics':{'width':str(p['width']),'height':str(p['height']),'pixelaspectratio':'square','fielddominance':'none'}}}}}
    timeline.metadata['fcp_xml']=copy.deepcopy(dict(timeline.tracks.metadata['fcp_xml']))
    warnings=_source_warnings(p) if not final else ['调色、标识、打码、字幕和叠层已合成到画面，按原镜头剪点分段，不能作为原生效果单独修改。']
    if audio_layout=='mix':warnings+=['声音交接为完整混音，不是原软件的可编辑分轨。']
    else:
        rows,audio_warnings=editor_audio.track_rows(p,folder,task,audio_layout,target)
        editor_audio.replace_tracks(timeline,rows,fps,target)
        warnings+=audio_warnings
    if quantized:warnings.append(str(len(quantized))+' 个非整帧入点按 XML 序列帧率就近对齐（最多半帧），详见报告。')
    caps=folder/'captions.srt';caps.write_text(media.srt_text(p.get('captions',[])),encoding='utf-8-sig')
    otio.adapters.write_to_file(timeline,str(folder/'timeline.otio'))
    if target in ('premiere','resolve'):
        path=folder/'timeline.xml';otio.adapters.write_to_file(timeline,str(path),adapter_name='fcp_xml');_prepare_fcp_xml(path)
        _verify_xml_roundtrip(timeline,path)
    elif target=='jianying':
        path=_write_draft(p,timeline,folder,mode)
        check=_read_draft(path,read_file(path))
        expected=[(sum(s['frames'] for s in p['scenes'][:i])/fps,s['frames']/fps) for i,s in enumerate(p['scenes'])]
        if len(check['video'])!=len(expected) or any(abs(r['start']-a)>1e-5 or abs(r['duration']-b)>1e-5 for r,(a,b) in zip(check['video'],expected)):raise ValueError('剪映草稿剪点回读失败')
        for row in check['audio']:
            row['path']=local_path(row['path'],folder);row['track']-=1
        editor_audio.verify_rows(editor_audio.expected_rows(timeline,folder),check['audio'])
        warnings.append('已在剪映 11.8 用短片验证导入与渲染；该版本保存后会加密草稿，不能直接回导。其他版本需用副本核对。')
        if mode=='source' and p.get('captions'):warnings.append('剪映文字使用基础字幕样式，保留文字与时间，不保证字体排版与工作台一致。')
    else:path=folder/'timeline.otio';_verify_roundtrip(timeline,otio.adapters.read_from_file(str(path)))
    task.check()
    if core.get_project(pid)['revision']!=revision or (final and pr.stamp(final['path'])!=final_stamp):raise ValueError('交接期间工程或成片已变化，请重新导出')
    if any(pr.stamp(path)!=stamp for path,stamp in input_stamps.items()):raise ValueError('交接期间来源素材或声音已变化，请重新导出')
    editor_audio.validate(core.get_project(pid),audio_layout)
    audio_rows=editor_audio.expected_rows(timeline,folder)
    report={'target':target,'mode':mode,'audio_layout':audio_layout,'audio_tracks':len(timeline.tracks)-1,'audio_clips':len(audio_rows),'reference_mix':mix,'audio_stage':{'mix':'current_mix','stems':'pre_master_stems','original':'imported_edits'}[audio_layout],'mastering_applied_to_tracks':False if audio_layout=='stems' else None,'warnings':warnings,'roundtrip_verified':True,'application_verified':False,'client_check':client_check(target),'fps':fps,'frames':length,'caption_file':str(caps),'captions_baked':bool(final),'source_rounding':quantized}
    core.write_json(folder/'interchange-report.json',report)
    instructions=('Premiere：文件 → 导入 timeline.xml。达芬奇：导入时间线 → XML。字幕通过 captions.srt 单独导入。\n' if target in ('premiere','resolve') else '剪映：关闭客户端后，将 jianying_draft 文件夹复制到客户端设置中的草稿位置，并改为不重复的文件夹名称，再启动剪映。不要覆盖同名草稿。保留交接目录的明文原件；11.8 保存副本后会加密。\n' if target=='jianying' else '通过支持 OTIO 的软件导入 timeline.otio。\n')
    instructions+=client_check(target)['summary']+'\n参考混音（不要与分轨同时播放）：'+str(mix)+'\n'
    (folder/'说明.txt').write_text(instructions+'\n'+'\n'.join(warnings)+'\n素材仍引用本机原路径；换机器请连同素材迁移并重新连接。\n成片模式的 SRT 仅作备用，避免字幕再次叠加。\n本次自动检查文件结构和剪点，不代表已在目标软件验证。\n',encoding='utf8')
    return {**result,**report,'path':str(path),'scope':TARGETS[target]+' · '+('原片剪点' if mode=='source' else '保留成片画面')}

def _verify_roundtrip(a,b):
    if not hasattr(b,'tracks') or len(a.tracks)!=len(b.tracks):raise ValueError('交接轨道回读不一致')
    for at,bt in zip(a.tracks,b.tracks):
        if len(at)!=len(bt):raise ValueError('交接片段数量回读不一致')
        for x,y in zip(at,bt):
            if type(x)!=type(y):raise ValueError('交接片段类型回读不一致')
            for attr in ('start_time','duration'):
                if abs(getattr(x.source_range,attr).to_seconds()-getattr(y.source_range,attr).to_seconds())>1e-5:raise ValueError('交接入点或时长回读不一致')
            if hasattr(x,'media_reference') and local_path(x.media_reference.target_url,Path('.'))!=local_path(y.media_reference.target_url,Path('.')):raise ValueError('交接素材回读不一致')

def _verify_xml_roundtrip(timeline,path):
    check=_read_otio(path,read_file(path))
    if check['issues'] or len(check['video'])!=len(timeline.tracks[0]):
        raise ValueError('XML 画面或立体声轨道回读失败')
    for clips,rows in [(timeline.tracks[0],check['video'])]:
        for clip,row in zip(clips,rows):
            expected=(clip.range_in_parent().start_time.to_seconds(),clip.source_range.start_time.to_seconds(),clip.duration().to_seconds())
            if any(abs(row[key]-value)>1e-5 for key,value in zip(('start','source_in','duration'),expected)):
                raise ValueError('XML 剪点回读不一致')
            if local_path(clip.media_reference.target_url,path.parent)!=local_path(row['path'],path.parent):raise ValueError('XML 素材回读不一致')
    from .editor_audio import expected_rows,verify_rows
    for row in check['audio']:row['path']=local_path(row['path'],path.parent)
    verify_rows(expected_rows(timeline,path.parent),check['audio'],xml=True)

def _write_draft(p,timeline,folder,mode):
    import pyJianYingDraft as d
    import opentimelineio as otio
    draft=d.DraftFolder(str(folder)).create_draft('jianying_draft',p['width'],p['height'],p['fps'],maintrack_adsorb=False)
    for ti,track in enumerate(timeline.tracks):
        video=track.kind=='Video';name='画面' if video else f'A{ti} · {track.name}'
        draft.append_track(d.TrackSpec(d.TrackType.video if video else d.TrackType.audio,name=name))
        for clip in track:
            if isinstance(clip,otio.schema.Gap):continue
            pos=round(clip.range_in_parent().start_time.to_seconds()*1e6)
            start=round(clip.source_range.start_time.to_seconds()*1e6);duration=round(clip.duration().to_seconds()*1e6)
            path=local_path(clip.media_reference.target_url,folder)
            segment=(d.VideoSegment if video else d.AudioSegment)(path,d.Timerange(pos,duration),source_timerange=d.Timerange(start,duration),volume=0.0 if video else 1.0)
            draft.add_segment(segment,name)
    if mode=='source' and p.get('captions'):
        draft.append_track(d.TrackSpec(d.TrackType.text,name='字幕'))
        for c in p['captions']:
            draft.add_segment(d.TextSegment(c['text'],d.Timerange(round(c['start']*1e6),round((c['end']-c['start'])*1e6)),style=d.TextStyle(size=8,bold=True,align=1),clip_settings=d.ClipSettings(transform_y=-.8)),'字幕')
    draft.save();path=Path(draft.save_path)
    content=json.loads(path.read_text('utf8'))
    material_ids={m['id'] for items in content['materials'].values() if isinstance(items,list) for m in items if isinstance(m,dict) and 'id' in m}
    # Library 0.3.1 attaches an empty animation reference to plain text, without
    # registering a material. Remove only those dangling references we generated.
    for track in content['tracks']:
        for seg in track.get('segments',[]):seg['extra_material_refs']=[ref for ref in seg.get('extra_material_refs',[]) if ref in material_ids]
    core.write_json(path,content)
    meta_path=path.parent/'draft_meta_info.json';meta=json.loads(meta_path.read_text('utf8'))
    meta.update(draft_name=p['name']+' · 映序交接',draft_id=core.uid(),draft_fold_path=str(path.parent),draft_root_path=str(folder),draft_json_file=str(path),tm_draft_create=int(time.time()*1e6),tm_draft_modified=int(time.time()*1e6),tm_duration=round(sum(s['frames'] for s in p['scenes'])/p['fps']*1e6))
    core.write_json(meta_path,meta);return path

def _issue(result,code,message,blocking=True):
    row={'code':code,'message':message,'blocking':blocking}
    if row not in result['issues']:result['issues'].append(row)

def _base(name,fps,width=1920,height=1080):
    return {'name':str(name or '外部工程')[:200],'fps':fps,'width':width,'height':height,'duration':0,'video':[],'audio':[],'captions':[],'issues':[],'tracks':[],
        'warnings':['字幕导入保留文字与时间，字体、位置和样式使用工作台设置。','音频导入生成混音供工作台播放，同时保存可交接的分轨片段与剪点；原音量和声道路由已烘焙。','按文件名重新连接的素材仅核对可读性与时长，不代表与原素材内容相同。']}

def _read_draft(path,raw):
    try:data=json.loads(raw.decode('utf-8-sig'))
    except (UnicodeError,ValueError):raise ValueError('不是可读取的 JSON 草稿，可能已加密；剪映 11.8 保存后会加密，请使用保存前的明文副本，或导出视频后作为素材导入') from None
    if not isinstance(data,dict) or not isinstance(data.get('tracks'),list) or not isinstance(data.get('materials'),dict):raise ValueError('不是有效的剪映草稿')
    canvas=data.get('canvas_config') or {};r=_base(data.get('name') or path.parent.name,data.get('fps',30),canvas.get('width',1920),canvas.get('height',1080))
    r['duration']=number(data.get('duration',0)/1e6)
    materials={m['id']:(k,m) for k,items in data['materials'].items() if isinstance(items,list) for m in items if isinstance(m,dict) and m.get('id')}
    for ti,track in enumerate(data['tracks']):
        kind=track.get('type');segments=track.get('segments',[]);r['tracks'].append({'index':ti,'kind':kind,'clips':len(segments)})
        if kind not in ('video','audio','text') and segments:_issue(r,'track','剪映 '+str(kind)+' 轨道不能转换',False)
        if track.get('attribute',0):_issue(r,'track_state','剪映轨道包含隐藏/锁定等非默认状态，请先在源软件整理',True)
        for seg in segments:
            dst=seg.get('target_timerange') or {};start=number(dst.get('start',0)/1e6);duration=number(dst.get('duration',0)/1e6,.000001)
            r['duration']=max(r['duration'],start+duration);_,m=materials.get(seg.get('material_id'),('',{}))
            if kind=='text':
                try:content=json.loads(m.get('content','{}'));text=content['text']
                except (TypeError,ValueError,KeyError):_issue(r,'text','无法读取草稿中的字幕文字');continue
                r['captions'].append({'start':start,'end':start+duration,'text':text})
                text_refs=[materials.get(x,('',{})) for x in seg.get('extra_material_refs',[])]
                active_refs=[typ for typ,ref in text_refs if typ!='material_animations' or ref.get('animations')]
                if seg.get('common_keyframes') or seg.get('keyframe_refs') or active_refs:_issue(r,'text_effects','字幕含动画或关联效果，只能保留基础文字与时间',False)
                continue
            if kind not in ('video','audio'):continue
            src=seg.get('source_timerange') or {};source_in=number(src.get('start',0)/1e6);source_duration=number(src.get('duration',duration*1e6)/1e6)
            refs=[materials.get(x,('',{})) for x in seg.get('extra_material_refs',[])]
            speed=number(seg.get('speed',1),.01,100)
            if speed!=1 or abs(source_duration-duration)>.00001:_issue(r,'speed','存在变速片段，请先渲染该段或恢复正常速度')
            if seg.get('reverse'):_issue(r,'speed','存在倒放片段，请先渲染')
            clip=seg.get('clip') or {};defaults={'alpha':1,'rotation':0,'scale':{'x':1,'y':1},'transform':{'x':0,'y':0},'flip':{'horizontal':False,'vertical':False}}
            if any(clip.get(k,v)!=v for k,v in defaults.items()) or seg.get('common_keyframes') or seg.get('keyframe_refs'):_issue(r,'effects','存在裁剪、变换、透明度或关键帧，原生效果不会转换',False)
            for typ,ref in refs:
                if typ=='speeds' and (ref.get('speed',1)!=1 or ref.get('curve_speed')):_issue(r,'speed','存在曲线或固定变速，请先渲染')
                if typ=='transitions':_issue(r,'transition','存在转场，请先在源软件渲染或移除')
                if typ not in ('speeds','canvases','sound_channel_mappings','material_colors','vocal_separations','placeholder_infos'):_issue(r,'effects','存在 '+typ+'，不会转换原生效果',False)
                if typ=='sound_channel_mappings' and ref.get('audio_channel_mapping',0):_issue(r,'channels','非默认声道映射尚不能转换')
            if m.get('crop') and m['crop']!={'upper_left_x':0.0,'upper_left_y':0.0,'upper_right_x':1.0,'upper_right_y':0.0,'lower_left_x':0.0,'lower_left_y':1.0,'lower_right_x':1.0,'lower_right_y':1.0}:_issue(r,'effects','素材裁剪不会转换',False)
            row={'track':ti,'name':m.get('material_name') or seg.get('id','片段'),'path':m.get('path') or m.get('media_path') or '', 'start':start,'duration':duration,'source_in':source_in,'gain':number(seg.get('volume',1),0,100),'image':m.get('type')=='photo'}
            row['track_name']=track.get('name') or f'原音轨 {ti+1}'
            r['video' if kind=='video' else 'audio'].append(row)
            if kind=='video' and not row['image'] and row['gain']>0:r['audio'].append({**row,'optional_audio':True})
    return r

def _read_otio(path,raw):
    import opentimelineio as otio
    xml=path.suffix.lower()=='.xml';root=None
    if xml:
        # FCP7 exports may contain a harmless declaration without a subset.
        # All external/internal subsets and entities remain forbidden.
        raw=re.sub(br'<!DOCTYPE\s+xmeml\s*>',b'',raw,flags=re.I)
        root=SafeET.fromstring(raw,forbid_dtd=True)
        if root.tag!='xmeml':raise ValueError('需要 Final Cut Pro 7 XML（xmeml），不是 Final Cut Pro X 的 .fcpxml')
        full=[s for s in root.iter('sequence') if s.find('media') is not None]
        if len(full)!=1:raise ValueError('XML 含多个或嵌套序列，请在源软件只导出一个展开的序列')
        seq=full[0];fmt=seq.find('./media/video/format/samplecharacteristics')
        width=int(fmt.findtext('width','1920')) if fmt is not None else 1920;height=int(fmt.findtext('height','1080')) if fmt is not None else 1080
        rate=seq.find('rate');fps=float(rate.findtext('timebase','30')) if rate is not None else 30
        if rate is not None and rate.findtext('ntsc','FALSE').upper()=='TRUE':fps=fps*1000/1001
    else:width=1920;height=1080;fps=None
    try:timeline=otio.adapters.read_from_string(raw.decode('utf-8-sig'),adapter_name='fcp_xml' if xml else 'otio_json')
    except Exception as exc:raise ValueError('无法读取交换工程：'+str(exc)[:350]) from None
    if not isinstance(timeline,otio.schema.Timeline):raise ValueError('请导出单个时间线，不支持序列集合')
    if fps is None:
        fps=timeline.global_start_time.rate if timeline.global_start_time else timeline.duration().rate
        md=timeline.tracks.metadata.get('fcp_xml',{}).get('media',{}).get('video',{}).get('format',{}).get('samplecharacteristics',{})
        width=int(md.get('width',1920));height=int(md.get('height',1080))
    r=_base(timeline.name,fps,width,height);r['duration']=number(timeline.duration().to_seconds())
    if xml:r['duration']=max(r['duration'],number(float(seq.findtext('duration','0'))/fps))
    if xml:
        from .fcp_audio import fixed_level,read_audio
        if root.findall('.//transitionitem'):_issue(r,'transition','XML 含转场，请先渲染或移除')
        audio_levels={id(e) for e in seq.findall('./media/audio/track/clipitem/filter/effect') if fixed_level(e) is not None}
        if any(id(e) not in audio_levels for e in root.findall('.//filter/effect')):_issue(r,'effects','XML 含未支持的原生滤镜/音量或运动效果；只取剪点会舍弃这些效果',False)
        if root.findall('.//generatoritem'):_issue(r,'generator','XML 含标题/生成器，请先渲染成媒体')
        if any(e.text and e.text.upper()=='FALSE' for e in root.findall('.//enabled')):_issue(r,'disabled','XML 包含禁用片段或轨道，请先在源软件清理')
        if root.findall('.//filter/effect/[effectid="timeremap"]'):_issue(r,'speed','XML 包含变速，请先渲染')
    if timeline.tracks.effects:_issue(r,'effects','时间线有原生效果，不会转换',False)
    for ti,track in enumerate(timeline.tracks):
        if not isinstance(track,otio.schema.Track):_issue(r,'nested','不支持嵌套轨道');continue
        kind='video' if track.kind=='Video' else 'audio';r['tracks'].append({'index':ti,'kind':kind,'clips':len(track)})
        if not track.enabled:_issue(r,'disabled','有禁用轨道，请先在源软件清理')
        if track.effects or track.source_range:_issue(r,'track_effect','轨道裁剪或原生效果不能转换')
        if xml and kind=='audio':continue
        for child in track:
            if isinstance(child,otio.schema.Gap):continue
            if not isinstance(child,otio.schema.Clip):_issue(r,'nested','存在嵌套、转场或非媒体片段');continue
            if not child.enabled:_issue(r,'disabled','有禁用片段，请先在源软件清理')
            if child.effects:
                if any(isinstance(e,otio.schema.TimeEffect) or 'speed' in str(e.name).lower() or 'timeremap' in str(e.metadata).lower() for e in child.effects):_issue(r,'speed','存在变速效果，请先渲染')
                else:_issue(r,'effects','存在原生片段效果，不会转换',False)
            ref=child.media_reference
            if not isinstance(ref,otio.schema.ExternalReference):_issue(r,'reference','存在离线、生成器或非本地素材引用');continue
            source=child.trimmed_range();available=ref.available_range
            start=source.start_time.to_seconds()-(available.start_time.to_seconds() if available else 0)
            # FCP adapter preserves source timecode in available_range; imports use file-relative seconds.
            row={'track':ti,'name':child.name,'path':ref.target_url,'start':child.range_in_parent().start_time.to_seconds(),'duration':source.duration.to_seconds(),'source_in':start,'gain':1,'image':Path(unquote(ref.target_url)).suffix.lower() in media.IMAGE}
            row['track_name']=track.name or f'原音轨 {ti+1}'
            r[kind].append(row)
    if xml:r['audio']=read_audio(root,seq,fps,lambda *args:_issue(r,*args))
    return r

def inspect_import(args):
    try:return _inspect_import(args)
    except (ValueError,OSError):raise
    except Exception as exc:
        from defusedxml.common import DefusedXmlException
        import xml.etree.ElementTree as ET
        if isinstance(exc,(KeyError,TypeError,AttributeError,OverflowError,DefusedXmlException,ET.ParseError)):
            raise ValueError('工程结构无效或包含不支持内容：'+str(exc)[:250]) from None
        raise

def _inspect_import(args):
    path=Path(args.get('path','')).expanduser().resolve()
    if path.is_dir():path=path/'draft_content.json'
    suffix=path.suffix.lower()
    if suffix in ('.prproj','.drp','.dra'):raise ValueError('请先在 Premiere/达芬奇导出 Final Cut Pro 7 XML，再导入；不直接解析原生工程')
    if suffix not in ('.xml','.otio','.json'):raise ValueError('支持 XML、OTIO 或剪映 draft_content.json / 草稿目录')
    raw=read_file(path);r=_read_draft(path,raw) if suffix=='.json' else _read_otio(path,raw)
    if len(r['video'])+len(r['audio'])>5000:raise ValueError('一次最多导入 5000 个媒体片段')
    fps=number(r['fps'],1,120)
    if fps!=int(fps):_issue(r,'fps','当前工作台需整数帧率；原序列为 '+str(round(fps,6))+'，未自动转帧率')
    r['fps']=int(round(fps));r['width']=int(number(r['width'],2,7680));r['height']=int(number(r['height'],2,4320))
    if r['width']%2 or r['height']%2:_issue(r,'size','工程宽高必须为偶数')
    roots=args.get('search_roots',[])
    if len(roots)>10:raise ValueError('最多指定 10 个素材目录')
    index={}
    for root in roots:
        base=Path(root)
        if not base.is_absolute() or not base.is_dir():raise ValueError('素材搜索目录不存在或不是绝对路径')
        for folder,dirs,files in os.walk(base,followlinks=False):
            dirs[:]=[d for d in dirs if not Path(folder,d).is_symlink()]
            for name in files:
                if Path(name).suffix.lower() in media.VIDEO|media.AUDIO|media.IMAGE:index.setdefault(name.casefold(),set()).add(str(Path(folder,name).resolve()))
    r['files']=[];seen={};stamps={}
    for row in r['video']+r['audio']:
        number(row['gain'],0,100)
        for k in ('start','source_in'):number(row[k])
        number(row['duration'],.000001)
        if row['start']+row['duration']>10800:raise ValueError('时间线超过三小时')
        original=row['path']
        if original not in seen:
            try:resolved=local_path(original,path.parent)
            except ValueError as exc:resolved='';_issue(r,'path',str(exc))
            choices=[resolved] if resolved and Path(resolved).is_file() else sorted(index.get(Path(resolved).name.casefold(),[])) if resolved else []
            chosen=choices[0] if len(choices)==1 else None
            entry={'source':original,'path':chosen,'status':'found' if chosen else 'ambiguous' if len(choices)>1 else 'missing'}
            if not chosen:_issue(r,'media','素材'+('同名歧义' if choices else '缺失')+'：'+original)
            else:
                try:
                    stamp=pr.stamp(chosen);meta=media.probe(chosen)
                    if stamp!=pr.stamp(chosen):raise ValueError('素材检查期间发生变化')
                    stamps[chosen]=stamp;entry['metadata']=meta
                except (ValueError,OSError) as exc:_issue(r,'media','无法读取素材：'+str(exc)[:300]);entry['status']='unreadable'
            seen[original]=entry;r['files'].append(entry)
        entry=seen[original];row['path']=entry['path'];meta=entry.get('metadata',{})
        if row in r['video'] and not meta.get('width'):_issue(r,'media','画面片段没有视频或图片流')
        if not row['image'] and meta and row['source_in']+row['duration']>meta.get('duration',0)+.5/r['fps']:_issue(r,'bounds','素材时长不足：'+str(row['name']))
        if not row.get('optional_audio') and row in r['audio'] and meta and not meta.get('has_audio'):_issue(r,'audio','音频片段缺少实际音轨：'+str(row['name']))
        if 'source_channel' in row and row['source_channel']>=meta.get('audio_channels',0):_issue(r,'channels','音频引用了不存在的源声道')
    r['audio']=[a for a in r['audio'] if not a.get('optional_audio') or next((e for e in r['files'] if e['path']==a['path']),{}).get('metadata',{}).get('has_audio')]
    if any(e.get('metadata',{}).get('audio_channels',0)>2 for e in r['files']):_issue(r,'channels','包含多于两个声道的音频，请先在源软件导出立体声混音；不会擅自混缩')
    r['video'].sort(key=lambda v:(v['start'],v['track']));end=0
    for row in r['video']:
        start=round(row['start']*fps);stop=round((row['start']+row['duration'])*fps)
        if start<end:_issue(r,'overlap','存在重叠视频轨道，不能静默压平；请先渲染叠加部分')
        if stop<=start:_issue(r,'short','存在短于一帧的片段')
        end=max(end,stop)
    if not r['video']:_issue(r,'empty','未找到可导入的视频片段')
    r['duration']=number(r['duration'],.000001);r['frames']=round(r['duration']*fps)
    if r['frames']<end:_issue(r,'duration','时间线总时长小于片段结束位置')
    if any(row['start']+row['duration']>r['frames']/r['fps']+1/48000 for row in r['audio']):
        _issue(r,'audio_tail','音频尾端超出序列的最后一个整帧；请先在源工程延长序列到下一整帧，避免截掉尾音')
    caps=args.get('captions_path','');caption_digest=None
    if caps:
        cp=Path(caps).resolve();content=read_file(cp);r['captions']=media.parse_srt(content.decode('utf-8-sig'));caption_digest=hashlib.sha256(content).hexdigest()
        if not r['captions']:raise ValueError('字幕文件没有有效 SRT 条目')
    r['captions'].sort(key=lambda c:(c['start'],c['end']))
    for c in r['captions']:
        if not isinstance(c['text'],str) or not c['text'].strip():_issue(r,'captions','存在空字幕')
        if not 0<=number(c['start'])<number(c['end'])<=r['duration']+.001:_issue(r,'captions','字幕超出时间线或时长无效')
    r.update(source=str(path),source_sha256=hashlib.sha256(raw).hexdigest(),media_stamps=stamps,ignore_effects=bool(args.get('ignore_effects',False)))
    r['can_import']=not any(i['blocking'] or not r['ignore_effects'] for i in r['issues'])
    r['inspection_token']=pr.digest({'source':r['source'],'hash':r['source_sha256'],'stamps':stamps,'captions':caption_digest,'ignore_effects':r['ignore_effects'],'roots':roots,'plan':{k:r[k] for k in ('video','audio','captions','fps','frames','issues')}})
    return r

def public_inspection(r):
    return {k:r[k] for k in ('name','fps','width','height','duration','frames','tracks','files','issues','warnings','can_import','inspection_token','source','ignore_effects')}|{'video_clips':len(r['video']),'audio_clips':len(r['audio']),'captions':len(r['captions']),'audio_policy':'同时保存混音与可交接的分轨片段；原固定音量和声道路由已烘焙到片段','original_untouched':True}

def import_project(args,task):
    r=inspect_import(args)
    if not args.get('inspection_token') or args['inspection_token']!=r['inspection_token']:raise ValueError('检查后工程、素材或选项已变化，请重新检查再导入')
    if not r['can_import']:raise ValueError('工程尚不能导入：'+'；'.join(i['message'] for i in r['issues']))
    from .intelligence import make_scene
    # No database project is visible until audio decoding and all validation succeed.
    pid=core.uid();folder=core.project_dir(pid)/'interchange';folder.mkdir()
    shutil.copy2(r['source'],folder/('source'+Path(r['source']).suffix))
    core.write_json(folder/'import-plan.json',r)
    mixpath=folder/'import_mix.wav';count=round(r['frames']/r['fps']*48000)
    from . import editor_audio
    editable=[]
    mix=np.memmap(folder/'mix-buffer.f32',mode='w+',dtype='float32',shape=(count,2));mix[:]=0
    try:
        for i,row in enumerate(r['audio']):
            task.update(5+60*i/max(1,len(r['audio'])),'处理音频片段 '+str(i+1))
            out=folder/'audio-part.wav'
            routing=[]
            if 'source_channel' in row:
                src=row['source_channel'];dst=row['output_channel']
                routing=['-af',f'pan=stereo|c0={"c"+str(src) if dst==0 else "0*c0"}|c1={"c"+str(src) if dst==1 else "0*c0"}']
            media.run(['ffmpeg','-v','error','-y','-ss',row['source_in'],'-i',row['path'],'-t',row['duration'],'-vn',*routing,'-ar','48000','-ac','2','-c:a','pcm_f32le',out],task,1800)
            samples,_=sf.read(out,dtype='float32',always_2d=True);lo=round(row['start']*48000);hi=min(count,round((row['start']+row['duration'])*48000));needed=hi-lo
            if len(samples)<needed-2:raise ValueError('实际音频不足，未填充或循环：'+row['name'])
            if needed>0:
                contribution=np.pad(samples[:needed],((0,max(0,needed-len(samples))),(0,0)))*row['gain']
                mix[lo:hi]+=contribution
                editable.append(editor_audio.preserve_clip(folder,i,row,contribution))
        # Float WAV preserves the source sum; no unrequested normalization or limiter.
        peak=0.
        with sf.SoundFile(mixpath,'w',samplerate=48000,channels=2,subtype='FLOAT') as stream:
            for lo in range(0,count,48000*10):
                task.check();chunk=np.array(mix[lo:lo+48000*10]);peak=max(peak,float(np.max(np.abs(chunk))));stream.write(chunk)
        if peak>1:r['warnings'].append('导入音频叠加峰值超过 0 dBFS；已用浮点 WAV 保留，导出前需要调整音量，未自动限幅。')
    finally:
        mix.flush();del mix
        (folder/'mix-buffer.f32').unlink(missing_ok=True);(folder/'audio-part.wav').unlink(missing_ok=True)
    editable=editor_audio.coalesce_stereo(editable,folder,task)
    assets=[];asset_by_path={}
    for row in r['video']:
        if row['path'] in asset_by_path:continue
        meta=copy.deepcopy(next(e['metadata'] for e in r['files'] if e['path']==row['path']));a={'id':core.uid(),'path':row['path'],'name':Path(row['path']).name,'kind':'image' if row['image'] else 'video','fingerprint':core.fingerprint(row['path']),'tags':[],'description':'外部工程原素材','excluded':False,'lut':'','grade':'none',**meta}
        if a['kind']=='image':a['duration']=10800
        assets.append(a);asset_by_path[row['path']]=a
    black=None;scenes=[];pos=0
    def gap(frames):
        nonlocal black
        if frames<=0:return
        if black is None:
            file=folder/'gap.png';Image.new('RGB',(r['width'],r['height']),'black').save(file)
            black={'id':core.uid(),'path':str(file),'name':'原工程画面空隙','kind':'image','duration':10800,'width':r['width'],'height':r['height'],'tags':[],'fingerprint':core.fingerprint(file),'lut':'','grade':'none'};assets.append(black)
        scenes.append(make_scene({'frames':frames,'text':''},black['id'],0,note='保留原时间线空隙'))
    for row in r['video']:
        start=round(row['start']*r['fps']);end=round((row['start']+row['duration'])*r['fps']);gap(start-pos)
        scene=make_scene({'frames':end-start,'text':''},asset_by_path[row['path']]['id'],row['source_in'],note='导入原片剪点');scene['source_in']=row['source_in'];scenes.append(scene);pos=end
    gap(r['frames']-pos)
    for i,a in enumerate(assets):
        task.update(70+25*i/max(1,len(assets)),'整理导入素材缩略图');media.thumbnails(pid,a)
    task.check()
    if hashlib.sha256(read_file(Path(r['source']))).hexdigest()!=r['source_sha256'] or any(pr.stamp(k)!=v for k,v in r['media_stamps'].items()):raise ValueError('导入期间来源发生变化，没有提交新工程')
    binding=editor_audio.binding({'fps':r['fps'],'scenes':scenes,'audio_mode':'mixed','mix_path':str(mixpath)})
    p=core.create_project(r['name']+' · 导入副本',id=pid,status='已导入 · 请复核',fps=r['fps'],width=r['width'],height=r['height'],assets=assets,scenes=scenes,captions=r['captions'],voice_duration=r['frames']/r['fps'],audio_mode='mixed',mix_path=str(mixpath),auto_sfx=False,caption_size=55,
        interchange={'source':r['source'],'sha256':r['source_sha256'],'plan':str(folder/'import-plan.json'),'original_untouched':True,'losses':r['issues'],'editable_audio':{'binding':binding,'mix_sha256':pr.sha(mixpath),'clips':editable}},notes=['外部工程导入：请复核原片剪点与字幕；混音及可交接的音频片段已分别保存。'])
    return {**public_inspection(r),'project_id':p['id'],'folder':str(folder),'scope':'已创建独立导入副本，原工程未修改'}
