"""Searchable pinned CC0 catalog; downloads only explicit selections, no project upload."""
from __future__ import annotations
import copy,json,re,threading,urllib.request
from functools import lru_cache
from pathlib import Path
from . import core,media,production as pr

LOCK=threading.Lock()
CATALOG=core.APP/'presets/openfilm-audio.json'

@lru_cache(maxsize=1)
def catalog():return json.loads(CATALOG.read_text('utf8'))

def item(ident):
    row=next((r for r in catalog()['items'] if r['id']==ident),None)
    if not row:raise ValueError('声音不在固定素材目录内')
    if not re.fullmatch(r'audio/(music|sfx)/[a-zA-Z0-9_-]+\.(mp3|wav)',row['id']):raise ValueError('声音路径无效')
    return row

def local(row):return core.DATA/'sound_library'/pr.digest(row['id'])[:24]/Path(row['id']).name

def search(args):
    terms=re.findall(r'\w+',args.get('query','').casefold());kind=args.get('kind','all');rows=[]
    for row in catalog()['items']:
        if kind!='all' and row['kind']!=kind:continue
        if args.get('max_seconds') is not None and row['seconds']>args['max_seconds']:continue
        if args.get('min_seconds') is not None and row['seconds']<args['min_seconds']:continue
        if args.get('energy') is not None and row.get('energy')!=args['energy']:continue
        hay=' '.join([row['name'],row.get('name_en',''),row['group'],*row['tags']]).casefold()
        score=sum(3 if t in row['name'].casefold() else 1 for t in terms if t in hay)
        if terms and not score:continue
        if args.get('bpm') is not None:score-=abs(args['bpm']-row.get('bpm',args['bpm']))/20
        rows.append({**row,'cached':local(row).is_file(),'score':round(score,2)})
    rows.sort(key=lambda r:(-r['score'],r['id']));offset=args.get('offset',0);end=offset+args.get('limit',20)
    return {'total':len(rows),'items':rows[offset:end],'next_offset':end if end<len(rows) else None,
            'source':catalog()['source'],'license':'CC0-1.0','scope':'名称、标签与 BPM 来自固定目录；搜索排序不代表实际听感。预听或加入时才下载该条音频，不发送工程内容。'}

def fetch(ident):
    row=item(ident);target=local(row);receipt=target.with_suffix('.json')
    with LOCK:
        if target.is_file() and receipt.is_file():
            r=json.loads(receipt.read_text('utf8'))
            if r.get('sha256')==pr.sha(target):return target,row,r
        target.parent.mkdir(parents=True,exist_ok=True);temp=target.with_suffix('.pending.mp3')
        # The host and catalog entry are fixed. No project path, token or prompt leaves this machine.
        url='https://openfilm.dev/library/'+row['id']
        try:
            request=urllib.request.Request(url,headers={'User-Agent':'Yingxu/0.18'})
            with urllib.request.urlopen(request,timeout=35) as response,temp.open('wb') as dst:
                total=0
                while True:
                    data=response.read(65536)
                    if not data:break
                    total+=len(data)
                    if total>24*1024*1024:raise ValueError('声音素材超过 24 MB 限制')
                    dst.write(data)
            info=media.probe(temp)
            if not info.get('has_audio') or not .01<info['duration']<=600:raise ValueError('下载文件不是有效声音素材')
            r={'id':ident,'sha256':pr.sha(temp),'url':url,'license':'CC0-1.0','catalog_source':catalog()['source'],'duration':info['duration']}
            temp.replace(target);core.write_json(receipt,r);return target,row,r
        except Exception:
            temp.unlink(missing_ok=True);raise

def use(args):
    pid=args['project_id'];p=core.get_project(pid);row=item(args['library_id'])
    if p['revision']!=args['expected_revision']:raise ValueError('工程版本冲突，请重新读取')
    if args.get('dry_run'):return {'can_apply':True,'revision':p['revision'],'item':row,'downloads':False}
    target,row,receipt=fetch(args['library_id'])
    with core.TASK_LOCK,core.LOCK:
        core.ensure_idle(pid);p=core.get_project(pid)
        if p['revision']!=args['expected_revision']:raise ValueError('工程版本冲突，请重新读取')
        existing=next((a for a in p['assets'] if a.get('library_id')==row['id'] and a.get('library_sha256')==receipt['sha256'] and Path(a['path']).is_file() and pr.sha(a['path'])==receipt['sha256']),None)
        if existing:return {'asset_id':existing['id'],'revision':p['revision'],'already_added':True}
        aid=core.uid();dest=core.project_dir(pid)/'library_audio'/(aid+target.suffix);dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes(target.read_bytes());q=copy.deepcopy(p)
        q['assets'].append({'id':aid,'name':row['name'],'kind':'audio','path':str(dest),'duration':receipt['duration'],
            'has_audio':True,'width':0,'height':0,'fps':0,'tags':row['tags'],'description':row['name_en'],
            'fingerprint':core.fingerprint(dest),'generated_by':'library','library_id':row['id'],
            'library_sha256':receipt['sha256'],'license':receipt,'excluded':False})
        core.commit_change(p,q,'加入声音库素材')
        return {'asset_id':aid,'revision':q['revision'],'license':receipt,'next':'music 用 sound_plan.music.segments；音效用 type=asset、asset_id、source_in、seconds。加入不会自动改动混音。'}

def audition(args):
    from .sound_tools import audition as listen
    # Reuse the evidence path without changing the project or its revisions.
    target,row,receipt=fetch(args['library_id'])
    return listen({**args,'source':'library','library_path':str(target),'library_identity':receipt})
