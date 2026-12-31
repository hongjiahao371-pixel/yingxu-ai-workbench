"""Compact project navigation; rich evidence stays in explicit paged tools."""
from . import core,production,narration

PAGE_CHARS=14000

def summary(p):
    keys=('id','name','revision','status','width','height','fps','editing_profile',
          'audio_mode','narration','music','reference','music_db','sfx_db','auto_sfx',
          'caption_size','caption_style','cut_locks','voice_duration','mix_path','created','updated')
    out={k:p[k] for k in keys if k in p}
    out['project_id']=p['id']
    out['counts']={k:len(p.get(k) or []) for k in ('assets','scenes','captions','voice_takes','listening','versions','exports')}
    out['timeline_duration']=sum(s['frames'] for s in p.get('scenes',[]))/p['fps']
    draft=p.get('narration_draft')
    out['narration_draft']=narration.draft_summary(draft)
    compiled=p.get('voice_compilation') or {}
    out['voice_compilation']={k:compiled.get(k) for k in ('id','plan_id','duration','total_frames','created')} if compiled else None
    out['source_transcript']={k:(p.get('source_transcript') or {}).get(k) for k in ('duration','fingerprint')}
    out['production']=production.status(p) if p.get('production') else None
    out['sound_design_present']=bool(p.get('sound_design'))
    out['sound_design_suspended']=bool(p.get('suspended_sound_design'))
    out['script_characters']=len(p.get('script',''))
    out['latest_exports']=[{k:x.get(k) for k in ('id','revision','kind','duration','path')} for x in p.get('exports',[])[-3:]]
    out['details']={
        'script':'project_read(section=script) 按行读取完整文稿',
        'cut_review':'project_read(section=cut_review) 定位稿件、字幕和标注疑点，需回听确认。遵守 cut_locks，不自行解锁。',
        'scenes':'project_read(section=scene_overview,query=关键词或真实ID) 查索引；scenes(offset=index,limit=1)取全字段',
        'captions':'project_read(section=caption_overview) 逐页检查显示字幕，每批核对后立即保存；captions(offset=index,limit=1)仅在需要逐字证据时读取',
        'narration':'narration_read(summary/transcript_overview/draft_overview/mapping) 分页读原音、选段和时间映射',
        'sound':'sound_read(summary) 查看完整活动/暂存声音方案',
        'diagnostics':'diagnostic_read(status=actionable/deferred) 查看当前问题及逐项处理依据；旧判断不代替改后复查',
        'storyboard':'storyboard_read(summary) 查看镜头编排进度',
        'reference':'reference_read(summary) 查看参考片证据',
        'versions':'project_read(section=versions) 分页读取恢复编号'}
    return out

def bounded_page(p,args,rows):
    start=args.get('offset',0);limit=args.get('limit',30);items=[]
    out={'project_id':p['id'],'revision':p['revision'],'total':len(rows),'offset':start,'items':items,'next_offset':None}
    for row in rows[start:start+limit]:
        if items and len(core.dump(out|{'items':items+[row]}))>PAGE_CHARS:break
        items.append(row)
    stop=start+len(items);out['next_offset']=stop if stop<len(rows) else None
    return out

def scene_overview(p,args):
    from .agent_overviews import query,normalized
    term=query(args);rows=[];at=0
    for index,s in enumerate(p.get('scenes',[])):
        start=at/p['fps'];at+=s['frames']
        end=at/p['fps']
        # Display captions can be corrected without touching the audio or the
        # original storyboard notes. Never present that stale note as current.
        captions=[(i,c) for i,c in enumerate(p.get('captions',[])) if c['start']<end-1e-6 and c['end']>start+1e-6]
        text=' '.join(c['text'] for _,c in captions) if captions else s.get('subtitle','')
        searchable=' '.join([text,*(str(s.get(k,'')) for k in ('id','asset_id','note','title'))])
        if term and term not in normalized(searchable):continue
        rows.append({'index':index,**{k:s.get(k) for k in ('id','asset_id','source_in','frames')},
                     'start':start,'end':end,'text':text[:400],
                     'text_source':'current_captions' if captions else 'scene_subtitle',
                     'caption_indices':[i for i,_ in captions],
                     'text_truncated':len(text)>400,'label_count':len(s.get('labels',[])),
                     'stabilize':bool(s.get('stabilize'))})
    return bounded_page(p,args,rows)|{'scope':'只读镜头索引；index是完整时间线索引，offset是筛选后位置。详情用scenes(offset=index,limit=1)。'}

def script(p,args):
    return bounded_page(p,args,[{'index':i,'text':line} for i,line in enumerate(p.get('script','').splitlines())])

def caption_overview(p,args):
    from .agent_overviews import query,normalized
    term=query(args);mapping=(p.get('voice_compilation') or {}).get('mapping',[]);rows=[]
    for index,c in enumerate(p.get('captions',[])):
        if term and term not in normalized(c.get('text','')):continue
        rows.append({'index':index,**{k:c[k] for k in ('start','end','text')},
            'take_ids':[t['take_id'] for t in mapping if t['start']<c['end'] and t['end']>c['start']]})
    return bounded_page(p,args,rows)|{'scope':'当前完整显示文字；index是字幕原始索引，offset是筛选后位置。无逐字数组，不是原音听审。每页核对后小批captions_refine(reflow=false)，再继续下一页，不能只反复读取。'}
