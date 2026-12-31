"""Execute explicit original-source takes and listening insertions at sample precision."""
from __future__ import annotations
import base64,copy,hashlib,json,math,re
from pathlib import Path
from difflib import SequenceMatcher
import numpy as np
import soundfile as sf
from . import core,media
from . import narration_checks

SR=48000

def digest(value):return hashlib.sha256(core.dump(value).encode()).hexdigest()
def number(value,lo,hi,label):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not lo<=value<=hi:
        raise ValueError(label+' 超出范围')
    return float(value)

def source_state(p):
    path=p.get('narration','')
    if not path or not Path(path).is_file():raise ValueError('先设置可访问的原始口播文件')
    fp=core.fingerprint(path)
    record=p.get('source_transcript') or {}
    if record.get('fingerprint')==fp:
        return path,fp,record.get('captions',[])
    return path,fp,[]

def source_record(path,captions):
    if not isinstance(captions,list) or len(captions)>20000:raise ValueError('原始字幕格式无效')
    duration=media.probe(path)['duration']
    for cap in captions:
        a=number(cap.get('start'),0,duration,'原始字幕入点');b=number(cap.get('end'),0,duration,'原始字幕出点')
        if b<=a or not isinstance(cap.get('text'),str):raise ValueError('原始字幕时间或文字无效')
        for word in cap.get('words',[]):
            x=number(word.get('start'),a,b,'字音入点');y=number(word.get('end'),a,b,'字音出点')
            if y<x or not isinstance(word.get('text'),str):raise ValueError('逐字时间无效')
    return {'path':str(path),'fingerprint':core.fingerprint(path),'duration':duration,
            'captions':[dict(copy.deepcopy(c),id=f'c{i:05}') for i,c in enumerate(captions)]}

def duplicate_candidates(captions):
    rows=[]
    clean=lambda text:re.sub(r'[^\w\u4e00-\u9fff]','',text).lower()
    # Local alternatives only: a similarity report, never an automatic delete list.
    for i,a in enumerate(captions):
        aa=clean(a['text'])
        if len(aa)<5:continue
        for b in captions[i+1:i+9]:
            bb=clean(b['text']);ratio=SequenceMatcher(None,aa,bb).ratio()
            if min(len(aa),len(bb))>=5 and ratio>=.78:
                rows.append({'first':a['id'],'second':b['id'],'similarity':round(ratio,3),
                             'first_text':a['text'],'second_text':b['text'],'decision':'待核对，未自动删除'})
    return rows

def draft_summary(draft):
    if not draft:return None
    return {k:draft.get(k) for k in ('id','duration','total_frames','source_selected_seconds','reset_timeline')}|{
        'take_count':len(draft['takes']),'insert_count':len(draft['inserts']),
        'warning_count':len(draft['warnings']),'ready_to_compile':draft.get('ready_to_compile',True),
        'source_bound_take_count':len(draft.get('source_selections',{}))}

def draft_current(p,draft):
    if not draft:return False
    try:
        _,fp,caps=source_state(p)
        return fp==draft['source_fingerprint'] and digest(caps)==draft['transcript_signature']
    except (ValueError,OSError,KeyError):return False

def read(args,compact=False):
    p=core.get_project(args['project_id']);section=args.get('section','summary')
    if section=='draft_overview':
        from . import agent_overviews
        return agent_overviews.takes(p,args)
    if 'query' in args:raise ValueError('口播关键词搜索仅用于draft_overview')
    if section=='take_context':
        from . import narration_focus
        return narration_focus.read(args)
    if section=='source_reviews':
        from . import narration_local_review
        return narration_local_review.read(args)
    if section.startswith('verification'):
        from . import narration_verification
        return narration_verification.read(args)
    if section=='audit':return narration_checks.audit(p,args)
    try:path,fp,caps=source_state(p)
    except ValueError:path,fp,caps=p.get('narration',''),'',[]
    compiled=p.get('voice_compilation');draft=p.get('narration_draft')
    base={'project_id':p['id'],'revision':p['revision'],'source':path,'source_fingerprint':fp,
          'source_duration':(p.get('source_transcript') or {}).get('duration') or (p.get('narration_draft') or {}).get('source_duration'),
          'transcript_count':len(caps),'draft':draft_summary(draft) if compact else draft,
          'draft_current':draft_current(p,draft),'compiled':({k:compiled.get(k) for k in ('id','plan_id','duration','total_frames','created')}|{
              'mapping_count':len(compiled.get('mapping',[])),'cut_review_count':len(compiled.get('cut_reviews',[]))}) if compact and compiled else compiled,
          'compiled_current':not compilation_issues(p) if compiled else False,
          'source_url':f'/api/projects/{p["id"]}/narration/source' if fp else None,
          'compiled_url':f'/api/projects/{p["id"]}/narration/compiled?build={compiled["id"]}' if compiled else None,
          'scope':'按明确选段执行，不自动判断哪遍说得最好；字幕与音频需核对。'}
    if section=='summary':return base
    if section=='transcript_overview':
        # Complete text, bounded rows. Detailed word clocks remain available by
        # the same index through transcript; no source records are altered.
        offset=args.get('offset',0);limit=args.get('limit',50);items=[]
        page={'project_id':p['id'],'revision':p['revision'],'source_fingerprint':fp,
              'transcript_signature':digest(caps),'total':len(caps),'offset':offset,
              'items':items,'next_offset':None,
              'scope':'原始句段概览，未选择或删除。index 对应 transcript 的 offset；局部剪点用 transcript(offset=index,limit=1) 取逐字时间。按 next_offset 继续，每批核对后先保存选段，不反复载入全篇逐字数据。'}
        for index in range(offset,min(len(caps),offset+limit)):
            cap=caps[index]
            item={'index':index,**{key:cap[key] for key in ('id','start','end','text')}}
            candidate={**page,'items':[*items,item],'next_offset':index+1}
            if items and len(core.dump(candidate))>14000:break
            items.append(item)
        end=offset+len(items);page['next_offset']=end if end<len(caps) else None
        return page
    rows={'transcript':caps,'mapping':(compiled or {}).get('mapping',[]),
          'draft_takes':(draft or {}).get('takes',[]),'draft_inserts':(draft or {}).get('inserts',[]),
          'draft_sources':[dict(take_id=t['take_id'],**draft['source_selections'][t['take_id']])
                           for t in (draft or {}).get('takes',[]) if t['take_id'] in (draft or {}).get('source_selections',{})],
          'draft_warnings':(draft or {}).get('warnings',[]),'cut_reviews':(compiled or {}).get('cut_reviews',[])}.get(section)
    if section=='duplicates':rows=duplicate_candidates(caps)
    if rows is None:raise ValueError('未知口播分页类型')
    offset=args.get('offset',0);end=offset+args.get('limit',50)
    return {'project_id':p['id'],'revision':p['revision'],'total':len(rows),'items':rows[offset:end],'next_offset':end if end<len(rows) else None}

def mapped_captions(take,caps,start):
    a,b=take['source_start'],take['source_end'];selected=[];warnings=[]
    for cap in caps:
        if cap['end']<=a or cap['start']>=b:continue
        words=cap.get('words') or []
        for word in words:
            if any(word['start']+.002<edge<word['end']-.002 for edge in (a,b)):
                clock='局部复核 '+take['source_review_id'] if take.get('source_review_id') else '原始识别'
                raise ValueError(f'{take["take_id"]} 剪点落在已识别字音中：{word["text"]}；该字音区间 {word["start"]:.6f}–{word["end"]:.6f} 秒（{clock}），提交选段 {a:.6f}–{b:.6f} 秒。请读取该来源的完整字音，保留完整尾字，不猜测或反复微调时间')
        if take.get('text'):continue
        if cap['start']>=a-.002 and cap['end']<=b+.002:
            chosen=copy.deepcopy(cap);chosen.pop('id',None)
        elif words:
            whole=[w for w in words if w['start']>=a-.002 and w['end']<=b+.002]
            if not whole:continue
            chosen={'start':whole[0]['start'],'end':whole[-1]['end'],
                    'text':''.join(w['text'] for w in whole),'words':copy.deepcopy(whole)}
        else:
            raise ValueError(f'{take["take_id"]} 截断了没有逐字时间的字幕；调整选段或提供核对过的 text')
        chosen['start']=max(start,start+chosen['start']-a);chosen['end']=min(start+b-a,start+chosen['end']-a)
        for w in chosen.get('words',[]):w['start']=start+w['start']-a;w['end']=start+w['end']-a
        selected.append(chosen)
    if take.get('text'):
        selected=[{'start':start,'end':start+b-a,'text':take['text']}]
        warnings.append({'code':'caption_override','take_id':take['take_id'],'text':'字幕使用提供的文字，仍需与实录核对。'})
    if not selected:raise ValueError(f'{take["take_id"]} 没有对应的原始字幕，请先识别原口播或提供核对过的 text')
    if not any(c.get('words') for c in caps if c['start']<b and c['end']>a):
        warnings.append({'code':'unverified_word_edges','take_id':take['take_id'],'text':'此选段缺少逐字时间；需回听剪点和尾字。'})
    warnings.extend(narration_checks.boundary_evidence(take,caps))
    return selected,warnings

def build_plan(p,body):
    if p.get('audio_mode')=='mixed':raise ValueError('完整混音不能用于原始口播精剪，请先选择独立原始口播')
    path,fp,caps=source_state(p);meta=media.probe(path)
    if not meta['has_audio']:raise ValueError('原始口播没有音轨')
    duration=meta['duration'];takes=copy.deepcopy(body.get('takes',[]));inserts=copy.deepcopy(body.get('inserts',[]))
    if not 1<=len(takes)<=2000 or len(inserts)>200:raise ValueError('需要 1–2000 个口播选段，试听插入最多 200 个')
    seen=set();sentences=set();spans=[]
    for take in takes:
        if set(take)-{'take_id','sentence_id','source_start','source_end','text','gap_after','intentional_repeat','reason','source_review_id'}:
            raise ValueError('选段包含不支持的字段')
        for key in ('take_id','sentence_id'):
            if not isinstance(take.get(key),str) or not 1<=len(take[key])<=100:raise ValueError('选段缺少 '+key)
        if take['take_id'] in seen:raise ValueError('take_id 重复')
        seen.add(take['take_id'])
        deliberate=take.get('intentional_repeat') is True
        if deliberate and not (isinstance(take.get('reason'),str) and take['reason'].strip()):
            raise ValueError('有意重复需要填写保留理由 reason')
        if take['sentence_id'] in sentences and not deliberate:
            raise ValueError('同一句口播保留了多遍：'+take['sentence_id'])
        sentences.add(take['sentence_id'])
        a=number(take.get('source_start'),0,duration,'口播入点');b=number(take.get('source_end'),0,duration,'口播出点')
        a=round(a*SR)/SR;b=round(b*SR)/SR
        if b-a<.04:raise ValueError('口播选段太短')
        conflict=next(((x,y,tid) for x,y,tid in spans if a<y-.00001 and b>x+.00001),None)
        if conflict:
            x,y,tid=conflict
            raise ValueError(f'原始口播选段重叠，会重复播放同一段声音：{tid} [{x:.6f}, {y:.6f}] 与 {take["take_id"]} [{a:.6f}, {b:.6f}] 秒。请核对对应原始字音，不能靠改字幕消除重叠')
        spans.append((a,b,take['take_id']));take.update(source_start=a,source_end=b,gap_after=round(number(take.get('gap_after',.12),0,5,'句后停顿')*SR)/SR)
        if 'text' in take and (not isinstance(take['text'],str) or len(take['text'])>2000):raise ValueError('字幕文字无效')
    assets={a['id']:a for a in p['assets']};recordings={}
    for item in inserts:
        if set(item)-{'after_take_id','asset_id','source_in','duration','product','group','gain_db'}:raise ValueError('试听包含不支持的字段')
        if item.get('after_take_id') not in seen:raise ValueError('试听插入位置不存在')
        asset=assets.get(item.get('asset_id'))
        if not asset or not Path(asset['path']).is_file():raise ValueError('试听录音不存在')
        aid=asset['id']
        if aid not in recordings:recordings[aid]=media.probe(asset['path'])
        info=recordings[aid]
        if not info['has_audio']:raise ValueError('试听素材没有声音')
        length=number(item.get('duration',10),1,60,'试听长度');src=number(item.get('source_in',0),0,info['duration'],'试听入点')
        if src+length>info['duration']+.001:raise ValueError('试听录音不足所选长度')
        gain=number(item.get('gain_db',0),-30,12,'试听增益')
        if not isinstance(item.get('product'),str) or not item['product'].strip():raise ValueError('试听需要产品名称')
        item.update(duration=round(length*SR)/SR,source_in=src,gain_db=gain,source_fingerprint=core.fingerprint(asset['path']))
    cursor=0;mapping=[];captions=[];tests=[];warnings=[];source_reviews={}
    from . import narration_local_review
    for take in takes:
        n=round((take['source_end']-take['source_start'])*SR);start=cursor/SR
        row=dict(take,start=start,end=(cursor+n)/SR,speed=1)
        take_caps,review_binding=narration_local_review.for_take(p,take,caps)
        if review_binding:source_reviews[take['source_review_id']]=review_binding
        cs,ws=mapped_captions(take,take_caps,start);captions+=cs;warnings+=ws;mapping.append(row)
        cursor+=n+round(take['gap_after']*SR)
        for item in [i for i in inserts if i['after_take_id']==take['take_id']]:
            # Advance only silence to the next video-frame boundary. Keeping a
            # sample-accurate but off-frame test start created a one-frame tail
            # scene after the last recording; never shorten the spoken take.
            cursor=round(((cursor*p['fps']+SR-1)//SR)*SR/p['fps'])
            n=round(item['duration']*SR)
            tests.append({k:item[k] for k in ('asset_id','source_in','gain_db','product')}
                         |{'group':item.get('group',''),'start':cursor/SR,'end':(cursor+n)/SR,'target_seconds':item['duration']})
            cursor+=n
    for previous,current in zip(takes,takes[1:]):
        if current['source_start']<previous['source_start']:
            warnings.append({'code':'source_order_reversal','take_id':current['take_id'],
                'previous_take_id':previous['take_id'],'previous_source_start':previous['source_start'],
                'source_start':current['source_start'],
                'text':'原始时间回跳；可能是补句误追加，也可能有意调序。请对照文稿核对插入位置，未自动重新排序。'})
    repeats=narration_checks.repeated_selections(narration_checks.selected_rows(mapping,captions))
    duplicate=next((x for x in repeats if not x['intentional']),None)
    if duplicate:raise ValueError(f'保留选段文字重复：{duplicate["first_take_id"]} 与 {duplicate["take_id"]}。请核对并保留正确一遍；有意重复需 intentional_repeat=true 并说明 reason')
    total_frames=(cursor*p['fps']+SR-1)//SR;total_samples=round(total_frames*SR/p['fps'])
    if total_samples>3*3600*SR:raise ValueError('精剪时长超过当前 3 小时上限，请分项目处理')
    if p['scenes']:
        if not body.get('reset_timeline'):raise ValueError('现有画面时间线需要重排；请明确设置 reset_timeline=true，旧版会保留')
        if any(s.get('locked') for s in p['scenes']):raise ValueError('存在锁定镜头，先解锁再进行整条口播重排')
    return {'source':path,'source_fingerprint':fp,'source_duration':duration,'takes':takes,'inserts':inserts,
            'mapping':mapping,'captions':captions,'listening':tests,'warnings':warnings,
            'total_frames':total_frames,'total_samples':total_samples,'duration':total_samples/SR,
          'source_selected_seconds':sum(b-a for a,b,_ in spans),'reset_timeline':bool(body.get('reset_timeline')),
            **({'source_reviews':source_reviews} if source_reviews else {}),
            'transcript_signature':digest(caps),'scope':'实际裁切计划，按提供的选段保留；未自动听辨正确版本。'}

def save_plan(args):
    pid=args['project_id']
    with core.TASK_LOCK,core.LOCK:
        core.ensure_idle(pid);p=core.get_project(pid)
        if p['revision']!=args['expected_revision']:raise ValueError('工程版本冲突，请重新读取')
        if p.get('production'):raise ValueError('先 production_release 返回源时间线，再修改口播')
        from .cut_safety import require_unlocked
        require_unlocked(p,'dialogue')
        plan=build_plan(p,args);plan['id']=digest(plan)[:24]
        if args.get('dry_run'):return {'dry_run':True,'revision':p['revision'],'plan':plan}
        q=copy.deepcopy(p);q['narration_draft']=plan;core.commit_change(p,q,'保存口播精剪选段')
        return {'revision':q['revision'],'plan':plan}

def take_from_source(op,caps,fp,signature):
    """Resolve whole source segments without accepting model-written clocks."""
    ids=op['segment_ids'];positions={c['id']:i for i,c in enumerate(caps)}
    if len(positions)!=len(caps):raise ValueError('原始识别片段编号重复，请重新识别后核对')
    if not ids or any(cid not in positions for cid in ids):raise ValueError('原始片段编号不存在；从当前概览原样复制 segment_ids')
    indices=[positions[cid] for cid in ids]
    if indices!=list(range(indices[0],indices[0]+len(indices))):
        raise ValueError('同一选段的 segment_ids 必须按原序连续；跳过重录请保存为不同选段')
    chosen=[caps[i] for i in indices];raw=''.join(c['text'] for c in chosen)
    if 'text' in op and not (isinstance(op.get('reason'),str) and op['reason'].strip()):
        raise ValueError('改写字幕需填写 reason；字幕不会改变实际选中的音频')
    take={key:op[key] for key in ('take_id','sentence_id','text','gap_after','intentional_repeat','reason') if key in op}
    take.update(source_start=chosen[0]['start'],source_end=chosen[-1]['end'])
    evidence={'segment_ids':ids,'source_fingerprint':fp,'transcript_signature':signature,
              'source_start':take['source_start'],'source_end':take['source_end'],'raw_text':raw,
              'scope':'时间来自原始识别片段；不证明识别准确、此遍最佳或已听审。'}
    return take,evidence


def patch_plan(args):
    """Apply a batch to a private copy; incomplete drafts cannot be compiled."""
    pid=args['project_id']
    with core.TASK_LOCK,core.LOCK:
        core.ensure_idle(pid);p=core.get_project(pid)
        if p['revision']!=args['expected_revision']:raise ValueError('工程版本冲突，请重新读取')
        if p.get('production'):raise ValueError('先 production_release 返回源时间线，再修改口播')
        from .cut_safety import require_unlocked
        require_unlocked(p,'dialogue')
        draft=p.get('narration_draft')
        if draft and not draft_current(p,draft):raise ValueError('原始口播或字幕已变化，不能续接旧草案；请用 narration_plan 重新建立选段')
        takes=copy.deepcopy((draft or {}).get('takes',[]))
        bindings=copy.deepcopy((draft or {}).get('source_selections',{}))
        if any(op['op']=='upsert_source_take' for op in args['operations']):
            _,fp,caps=source_state(p);signature=digest(caps)
            if not caps or args.get('source_fingerprint')!=fp or args.get('transcript_signature')!=signature:
                raise ValueError('原始片段来源凭据缺失或过期；先读当前 transcript_overview，再原样传 source_fingerprint 和 transcript_signature')
        inserts=[{k:v for k,v in row.items() if k!='source_fingerprint'} for row in (draft or {}).get('inserts',[])]
        changed=[]
        for op in args['operations']:
            kind=op['op'];ids=[t['take_id'] for t in takes]
            if kind in ('upsert_take','upsert_source_take'):
                if kind=='upsert_source_take':
                    take,evidence=take_from_source(op,caps,fp,signature);tid=take['take_id'];bindings[tid]=evidence
                else:
                    take=copy.deepcopy(op['take']);tid=take['take_id'];bindings.pop(tid,None)
                if tid in ids and 'after_take_id' in op:
                    previous=ids[ids.index(tid)-1] if ids.index(tid)>0 else ''
                    if op['after_take_id']!=previous:
                        raise ValueError(f'更新既有选段 {tid} 不能同时改变顺序；当前前一句为 {previous or "（片头）"}。upsert_take 修改剪点请省略 after_take_id；upsert_source_take 请沿用当前前一句。确需移动请单独使用 move_take，再修改选段。整批未保存。')
                if tid in ids:takes[ids.index(tid)]=take
                else:takes.append(take)
                if 'after_take_id' in op:
                    after=op['after_take_id']
                    if after==tid or (after and after not in ids):raise ValueError('选段插入位置不存在或指向自身')
                    takes=[t for t in takes if t['take_id']!=tid]
                    at=next((i+1 for i,t in enumerate(takes) if t['take_id']==after),0)
                    takes.insert(at,take)
                changed.append(tid)
            elif kind=='move_take':
                tid=op['take_id'];after=op['after_take_id']
                if tid not in ids:raise ValueError('要移动的选段不存在：'+tid)
                if after==tid or (after and after not in ids):raise ValueError('选段插入位置不存在或指向自身')
                take=next(t for t in takes if t['take_id']==tid)
                takes=[t for t in takes if t['take_id']!=tid]
                at=next((i+1 for i,t in enumerate(takes) if t['take_id']==after),0)
                takes.insert(at,take);changed.append(tid)
            elif kind=='set_take_text':
                tid=op['take_id']
                if tid not in ids:raise ValueError('要校正字幕的选段不存在：'+tid)
                if not isinstance(op['text'],str) or not op['text'].strip():raise ValueError('字幕不能为空')
                if not isinstance(op['reason'],str) or not op['reason'].strip():raise ValueError('请说明字幕核对依据')
                take=next(t for t in takes if t['take_id']==tid)
                take['text']=op['text'];take['reason']=op['reason'];changed.append(tid)
            elif kind=='remove_take':
                tid=op['take_id']
                if tid not in ids:raise ValueError('要移除的选段不存在：'+tid)
                takes=[t for t in takes if t['take_id']!=tid];bindings.pop(tid,None)
                inserts=[row for row in inserts if row['after_take_id']!=tid];changed.append(tid)
            elif kind=='set_inserts':
                tid=op['after_take_id']
                if tid not in ids:raise ValueError('试听插入位置不存在：'+tid)
                inserts=[row for row in inserts if row['after_take_id']!=tid]
                inserts.extend(dict(copy.deepcopy(row),after_take_id=tid) for row in op['items']);changed.append(tid)
            elif kind=='reorder_takes':
                order=op['take_ids']
                if len(order)!=len(ids) or set(order)!=set(ids):raise ValueError('排序必须恰好包含当前全部 take_id，各一次')
                by_id={t['take_id']:t for t in takes};takes=[by_id[tid] for tid in order];changed.extend(order)
            else:raise ValueError('未知选段操作')
        body={'takes':takes,'inserts':inserts,'reset_timeline':args.get('reset_timeline',(draft or {}).get('reset_timeline',False))}
        plan=build_plan(p,body)
        if bindings:plan['source_selections']=bindings
        plan['id']=digest(plan)[:24]
        plan['ready_to_compile']=args.get('finalize',False)
        # Finalize is an explicit completion signal, not proof of hearing or coverage.
        result={'dry_run':bool(args.get('dry_run')),'revision':p['revision'],'draft':draft_summary(plan),
                'changed_take_ids':list(dict.fromkeys(changed)), 'warnings':plan['warnings'][:20],
                'warning_next_offset':20 if len(plan['warnings'])>20 else None,
                'next_step':'先分页核对 draft_takes、draft_warnings 与 audit；完成所有选段后 finalize=true，再执行 narration_compile。'}
        if not args.get('dry_run'):
            q=copy.deepcopy(p);q['narration_draft']=plan;core.commit_change(p,q,'分批保存口播选段' if not plan['ready_to_compile'] else '确认完整口播选段')
            result['revision']=q['revision']
        return result

def compilation_issues(p):
    c=p.get('voice_compilation')
    if not c:return []
    try:
        valid=(core.fingerprint(p['narration'])==c['source_fingerprint'] and
               core.fingerprint(c['path'])==c['output_fingerprint'] and
               digest(p.get('audio_ranges',[]))==c['ranges_signature'] and
               digest(p.get('listening',[]))==c['listening_signature'] and
               digest(p.get('voice_takes',[]))==c['takes_signature'] and
               abs(p['voice_duration']-c['duration'])<.0001)
    except (KeyError,OSError):valid=False
    if valid:
        assets={a['id']:a for a in p['assets']}
        for aid,fp in c.get('recording_fingerprints',{}).items():
            try:valid=valid and core.fingerprint(assets[aid]['path'])==fp
            except (KeyError,OSError):valid=False
    return [] if valid else [{'severity':'error','code':'voice_compilation_stale','text':'原始口播、试听录音、精剪音轨或时间映射已改变，请重新生成口播精剪。'}]

def audio_path(p):
    errors=compilation_issues(p)
    if errors:raise ValueError(errors[0]['text'])
    return p['voice_compilation']['path'] if p.get('voice_compilation') else p.get('narration')

def audition(args):
    p=core.get_project(args['project_id']);compiled=args.get('source','original')=='compiled'
    if compiled and not p.get('voice_compilation'):raise ValueError('尚未生成精剪口播')
    path=audio_path(p) if compiled else source_state(p)[0]
    duration=media.probe(path)['duration'];start=args['start'];length=args.get('seconds',5)
    if start>=duration:raise ValueError('试听起点超出音频')
    length=min(length,duration-start)
    raw=media.run(['ffmpeg','-v','error','-ss',start,'-i',path,'-t',length,'-vn','-c:a','libmp3lame','-b:a','192k','-f','mp3','-'],timeout=90)
    return {'audio':{'type':'audio','mimeType':'audio/mpeg','data':base64.b64encode(raw).decode()},
            'source':'compiled' if compiled else 'original','start':start,'seconds':length,
            'scope':'实际片段；是否能听辨取决于调用方音频能力，不等于已完成人工听审。'}

def compile_voice(pid,task,revision):
    p=core.get_project(pid)
    if p['revision']!=revision:raise ValueError('工程版本冲突，未开始裁切')
    from .cut_safety import require_unlocked
    require_unlocked(p,'dialogue','captions')
    draft=p.get('narration_draft')
    if not draft:raise ValueError('请先保存口播精剪选段')
    if p.get('production'):raise ValueError('先 production_release 返回源时间线，再生成口播')
    if draft.get('ready_to_compile') is False:raise ValueError('口播草案尚未完成；核对全部选段后 narration_patch(finalize=true)，再生成精剪口播')
    body={k:draft[k] for k in ('takes','reset_timeline')}
    body['inserts']=[{k:v for k,v in i.items() if k!='source_fingerprint'} for i in draft['inserts']]
    plan=build_plan(p,body)
    if draft.get('source_selections'):
        _,fp,caps=source_state(p);signature=digest(caps);by_id={t['take_id']:t for t in plan['takes']};bindings={}
        for tid,old in draft['source_selections'].items():
            if tid not in by_id:raise ValueError('原始片段凭据找不到对应选段，请重新保存计划')
            t=by_id[tid]
            resolved,evidence=take_from_source({'segment_ids':old['segment_ids'],'take_id':tid,'sentence_id':t['sentence_id']},caps,fp,signature)
            if old!=evidence or any(abs(t[k]-resolved[k])>1/SR for k in ('source_start','source_end')):
                raise ValueError('原始片段凭据或时间发生变化，请重新保存计划')
            bindings[tid]=evidence
        plan['source_selections']=bindings
    if digest(plan)[:24]!=draft['id']:raise ValueError('口播或试听来源/字幕发生变化，请重新保存计划')
    folder=core.project_dir(pid)/'narration'/core.uid();folder.mkdir(parents=True)
    task.update(5,'解码原始口播；保留原文件')
    mono=media.probe(plan['source'])['audio_channels']==1
    media.run(['ffmpeg','-v','error','-n','-i',plan['source'],*(['-af','pan=stereo|c0=c0|c1=c0'] if mono else []),
               '-ar',SR,'-ac','2','-c:a','pcm_f32le',folder/'source.wav'],task,1800)
    output=folder/'voice_timeline.wav';edits=[]
    with sf.SoundFile(folder/'source.wav') as source,sf.SoundFile(output,'w',samplerate=SR,channels=2,subtype='FLOAT') as target:
        def silence(n):
            while n>0:task.check();size=min(n,65536);target.write(np.zeros((size,2),np.float32));n-=size
        for i,take in enumerate(plan['mapping']):
            task.update(12+75*i/len(plan['mapping']),f'保留完整口播 {i+1}/{len(plan["mapping"])}')
            silence(round(take['start']*SR)-target.tell());source.seek(round(take['source_start']*SR))
            remaining=round(take['source_end']*SR)-round(take['source_start']*SR);selected_samples=remaining
            edges={}
            for name,at in [('head',round(take['source_start']*SR)),('tail',round(take['source_end']*SR)-min(480,remaining))]:
                source.seek(at);edge=source.read(min(480,remaining),dtype='float32',always_2d=True)
                rms=float(np.sqrt(np.mean(edge*edge))) if len(edge) else 1
                peak=float(np.max(np.abs(edge))) if len(edge) else 1
                edges[name]={'rms_dbfs':round(20*math.log10(max(rms,1e-9)),2),'quiet':rms<.0056 and peak<.012}
            source.seek(round(take['source_start']*SR))
            # Fade only demonstrably quiet edge samples, never time-compress a take.
            while remaining:
                task.check();chunk=source.read(min(remaining,65536),dtype='float32',always_2d=True)
                if not len(chunk):raise ValueError('实际解码口播不足选段长度，未更改工程')
                fade=min(144,len(chunk)//2)
                if fade and remaining==selected_samples and edges['head']['quiet']:chunk[:fade]*=np.linspace(0,1,fade)[:,None]
                if fade and remaining==len(chunk) and edges['tail']['quiet']:chunk[-fade:]*=np.linspace(1,0,fade)[:,None]
                target.write(chunk);remaining-=len(chunk)
            edits.append({'take_id':take['take_id'],'head':take['start'],'tail':take['end'],'edge_metrics':edges,
                          'quiet_edge_fade_ms':3,'review':'需回听，未自动判定尾字完整或无接缝噪声'})
        silence(plan['total_samples']-target.tell())
    task.check();ranges=[[0,plan['duration']]]
    compiled={'id':folder.name,'path':str(output),'source':plan['source'],'source_fingerprint':plan['source_fingerprint'],
              'output_fingerprint':core.fingerprint(output),'duration':plan['duration'],'total_frames':plan['total_frames'],
              'plan_id':draft['id'],'mapping':plan['mapping'],'cut_reviews':edits,'created':core.now(),
              'ranges_signature':digest(ranges),'listening_signature':digest(plan['listening']),
              'recording_fingerprints':{i['asset_id']:i['source_fingerprint'] for i in plan['inserts']},
              'takes_signature':digest(plan['mapping']),'actual_listening_review':False,'speed':1}
    core.write_json(folder/'source_to_final.json',plan);(folder/'captions.srt').write_text(media.srt_text(plan['captions']),encoding='utf8')
    core.write_json(folder/'compilation.json',compiled)
    q=copy.deepcopy(p);q.update(voice_compilation=compiled,voice_takes=plan['mapping'],captions=plan['captions'],
        listening=plan['listening'],audio_ranges=ranges,voice_duration=plan['duration'],caption_suppression=[],scenes=[],
        audio_mode='narration',status='口播已精剪 · 待安排画面',timing_estimated=False)
    for key in ('audio_scene_basis','sound_design','sound_design_draft'):q.pop(key,None)
    # Recheck source stat after decoding; a concurrent file replacement is not a valid compile.
    if core.fingerprint(plan['source'])!=plan['source_fingerprint']:raise ValueError('处理期间原始口播改变，未保存结果')
    assets={a['id']:a for a in p['assets']}
    if any(core.fingerprint(assets[i['asset_id']]['path'])!=i['source_fingerprint'] for i in plan['inserts']):raise ValueError('处理期间试听录音改变，未保存结果')
    task.check();core.commit_change(p,q,'执行口播精剪与试听插入')
    core.event(pid,f'口播精剪完成：{len(plan["mapping"])} 个选段，{len(plan["listening"])} 段试听；字幕已顺延',task.id)
    return {'revision':q['revision'],'duration':plan['duration'],'total_frames':plan['total_frames'],
            'retained_takes':len(plan['mapping']),'listening_count':len(plan['listening']),
            'compiled_id':compiled['id'],'audio_url':f'/api/projects/{pid}/narration/compiled?build={compiled["id"]}',
            'next':'查看剪点并回听，再生成画面时间线；原文件与旧版本保留。'}
