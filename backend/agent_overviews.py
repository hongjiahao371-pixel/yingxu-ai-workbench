"""Bounded searchable indices. Full evidence remains available by original index."""
from pathlib import Path
import unicodedata
from . import core,narration,narration_local_review as local


def normalized(text):return unicodedata.normalize('NFKC',str(text)).casefold()


def query(args):
    value=args.get('query','')
    if not isinstance(value,str) or len(value)>300:raise ValueError('搜索词最多300字')
    return normalized(value.strip())


def page(p,args,rows,detail_section):
    start=args.get('offset',0);limit=args.get('limit',40)
    base={'project_id':p['id'],'revision':p['revision'],'total':len(rows),'offset':start,
          'query':args.get('query',''),'items':[],'next_offset':None,
          'scope':'只读索引，不代表已审阅或选用。offset是筛选后分页位置；每项index是原始完整列表位置。',
          'detail':{'section':detail_section,'offset':'item.index','limit':1}}
    for item in rows[start:start+limit]:
        if base['items'] and len(core.dump(base|{'items':base['items']+[item]}))>14000:break
        base['items'].append(item)
    end=start+len(base['items']);base['next_offset']=end if end<len(rows) else None
    return base


def assets(p,args):
    term=query(args);kind=args.get('kind');rows=[]
    if kind is not None and kind not in ('audio','video','image','graphic'):raise ValueError('素材类型无效')
    if 'has_observations' in args and type(args['has_observations']) is not bool:raise ValueError('has_observations需要布尔值')
    from . import storyboard
    observed=storyboard.observations(p)
    for i,a in enumerate(p['assets']):
        if kind and a['kind']!=kind:continue
        samples=[]
        if observed:
            try:fp=core.fingerprint(a['path'])
            except OSError:fp=None
            samples=storyboard.latest_views([x for x in observed if x['asset_id']==a['id'] and x['fingerprint']==fp])
        legacy_count=sum(not x.get('structured') for x in samples)
        samples=[x for x in samples if (x.get('structured') or {}).get('status')=='structured_candidate']
        if 'has_observations' in args and bool(samples)!=args['has_observations']:continue
        searchable=' '.join(str(a.get(k,'')) for k in ('id','name','path','description','tags'))+' '+' '.join(x['text'] for x in samples)
        if term and term not in normalized(searchable):continue
        row={'index':i,**{k:a.get(k) for k in ('id','name','kind','duration')},
             'folder':Path(a.get('path','')).parent.name,
             'description':str(a.get('description',''))[:600],
             'tags':a.get('tags',[])[:20],'excluded':bool(a.get('excluded'))}
        for k in ('width','height','fps','has_audio','log_profile','motion_start'):
            if k in a:row[k]=a[k]
        row['lut_ready']=bool(a.get('lut'))
        row['observation_count']=len(samples)
        row['legacy_observation_count']=legacy_count
        row['observation_scope']='结构化单帧候选，未经独立验证；旧版自由文字不参与检索，需重新观察'
        row['last_observation']=({'seconds':samples[-1]['seconds'],'text':samples[-1]['text'][:900]} if samples else None)
        rows.append(row)
    return page(p,args,rows,'assets')


def takes(p,args):
    draft=p.get('narration_draft')
    if not narration.draft_current(p,draft):raise ValueError('没有当前来源的口播草案')
    term=query(args);_,fp,caps=narration.source_state(p);rows=[]
    for i,t in enumerate(draft['takes']):
        row={'index':i,**{k:t[k] for k in ('take_id','sentence_id','source_start','source_end')}}
        try:
            evidence,_=local.for_take(p,t,caps)
            selected,_=narration.mapped_captions(t,evidence,0)
            row['text']=''.join(c['text'] for c in selected)
        except (ValueError,OSError) as exc:
            row['text']='';row['evidence_error']=str(exc)
        searchable=' '.join(str(v) for v in [*row.values(),t.get('reason','')])
        if term and term not in normalized(searchable):continue
        row['gap_after']=t.get('gap_after',.12)
        row['insert_count']=sum(x['after_take_id']==t['take_id'] for x in draft['inserts'])
        rows.append(row)
    return page(p,args,rows,'draft_takes')|{'draft_id':draft['id'],'source_fingerprint':fp,
        'text_scope':'文字来自已选段对应识别或显式字幕，不是重新听审；仅定位段尾和字幕，不据此擅自改变原音。'}
