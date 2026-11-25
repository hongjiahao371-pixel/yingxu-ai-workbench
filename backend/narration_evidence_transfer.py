"""Move referenced source-ASR evidence with verified media, never review approvals."""
import copy,re,shutil
from pathlib import Path
from . import core,narration,narration_local_review as local,production


def references(p):
    draft=p.get('narration_draft') or {};compiled=p.get('voice_compilation') or {}
    takes=[*p.get('voice_takes',[]),*draft.get('takes',[]),*draft.get('mapping',[]),*compiled.get('mapping',[])]
    ids=[t['source_review_id'] for t in takes if t.get('source_review_id')]
    if any(not isinstance(rid,str) or not re.fullmatch('[a-f0-9]{16}',rid) for rid in ids):
        raise ValueError('原音复查编号无效，不能迁移')
    return sorted(set(ids))


def capture(p):
    rows=[]
    for rid in references(p):
        report=local.load(p,rid)
        rows.append({'id':rid,'report':copy.deepcopy(report),'report_digest':narration.digest(report),
                     'audio_source':str(local.folder(p['id'])/(rid+'.wav'))})
    return rows


def prepare(data,q,mapping):
    """Validate every dependency before creating a destination or modifying q."""
    from .project_transfer import transform
    refs=references(data['project']);rows=data.get('source_reviews',[])
    if not isinstance(rows,list) or len(rows)!=len(refs):raise ValueError('工程包缺少引用的原音复查证据，请从原工程重新打包')
    if any(not isinstance(r,dict) or not isinstance(r.get('id'),str) or not isinstance(r.get('report'),dict) for r in rows):
        raise ValueError('工程包原音复查记录格式无效')
    if {r.get('id') for r in rows}!=set(refs):raise ValueError('工程包原音复查证据与选段引用不一致')
    files={f['source']:f for f in data['files']};replacements=dict(mapping)
    for source,target in mapping.items():
        if source in files:replacements[files[source]['fingerprint']]=core.fingerprint(target)
    current=local.binding(q) if refs else None;result=[]
    for row in rows:
        rid=row['id'];report=row.get('report',{});source=row.get('audio_source')
        if (report.get('id')!=rid or report.get('project_id')!=data['project']['id']
                or narration.digest(report)!=row.get('report_digest')):raise ValueError('原音复查报告身份或摘要不一致')
        if source not in files or source not in mapping:raise ValueError('原音复查录音未经过素材校验')
        f=files[source];audio=Path(mapping[source])
        if report.get('audio_fingerprint')!=f['fingerprint'] or production.sha(audio)!=f['sha256']:
            raise ValueError('原音复查录音内容已变化')
        binding=transform(report.get('binding'),replacements)
        if binding!=current:raise ValueError('原音复查依据已过期，不能在迁移时变成有效证据')
        local.validate_caps(report['captions'],report['start'],report['end'])
        migrated=copy.deepcopy(report)
        migrated.update(project_id=q['id'],binding=current,
                        migration={'source_project_id':data['project']['id'],'source_report_digest':row['report_digest']})
        result.append((rid,migrated,audio,f['sha256']))
    return result


def materialize(q,prepared):
    """Copy only named evidence; refresh draft identity after identical evidence moves."""
    if not prepared:return q
    old_plan=(q.get('narration_draft') or {}).get('id')
    for rid,report,audio,sha in prepared:
        dst=local.folder(q['id'])/(rid+'.wav');dst.parent.mkdir(parents=True,exist_ok=True)
        if dst.exists() or dst.with_suffix('.json').exists():raise ValueError('目标原音复查记录已存在，不覆盖')
        shutil.copy2(audio,dst)
        if production.sha(dst)!=sha:raise ValueError('原音复查复制校验失败')
        report=copy.deepcopy(report);report['audio_fingerprint']=core.fingerprint(dst)
        core.write_json(dst.with_suffix('.json'),report)
        local.load(q,rid)
    draft=q.get('narration_draft')
    if draft:
        for rid,_,_,_ in prepared:
            if rid in draft.get('source_reviews',{}):
                report=local.load(q,rid)
                draft['source_reviews'][rid]={'review_id':rid,'digest':narration.digest(report),'binding':report['binding']}
        # Keep every existing draft choice, including partial draft metadata.
        draft['id']=narration.digest({k:v for k,v in draft.items() if k!='id'})[:24]
        compiled=q.get('voice_compilation')
        if compiled and compiled.get('plan_id')==old_plan:compiled['plan_id']=draft['id']
    return q
