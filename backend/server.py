from __future__ import annotations
import re,copy,json,mimetypes,os,re,shutil,subprocess,zipfile
from pathlib import Path
from urllib.parse import urlparse
from fastapi import FastAPI,Request,UploadFile,File,HTTPException
from fastapi.responses import FileResponse,JSONResponse
from fastapi.staticfiles import StaticFiles
from .core import *
from .media import *
from .intelligence import create_plan,analyse_assets,revise,test_provider,remove_range
from .render import render_project
from . import concat_bridge
from .reference import analyse_reference,analyse_motion,apply_reference,current_profile
from .reference_deep import review_reference,valid_review
from .reference_audio import analyse_audio,current_audio
from .reference_tools import scan as scan_reference
from .audio_semantics import analyse_semantics,current_semantics
from .sound_design import generate_design,apply_design,synth_effect,KINDS
from . import editorial,agent_api,recipes,narration,agent_runner,production_build,runtime
from starlette.concurrency import run_in_threadpool

init();agent_runner.recover();app=FastAPI(title='映序 · AI 剪辑工作台',version=runtime.VERSION)

from . import layer_store, storage61
storage61.startup()

@app.get('/api/projects/{pid}/storage')
def disk_status(pid):
    return JSONResponse(storage61.status(pid),headers={'Cache-Control':'no-store'})

@app.post('/api/projects/{pid}/storage/cleanup')
async def storage_cleanup(pid,request:Request):
    from . import cleanup61
    runtime.ensure_current()
    data=await run_in_threadpool(cleanup61.execute,pid,await request.json())
    return JSONResponse(data,headers={'Cache-Control':'no-store'})

@app.post('/api/projects/{pid}/storage')
async def disk_action(pid,request:Request):
    runtime.ensure_current()
    return await run_in_threadpool(storage61.start,pid,await request.json())

@app.get('/api/projects/{pid}/layers')
def layer_status(pid):
    return layer_store.state(pid)

@app.post('/api/projects/{pid}/layers')
async def layer_action(pid,request:Request):
    runtime.ensure_current()
    return await run_in_threadpool(layer_store.change,pid,await request.json())

from .layer_access import MediaIndex, media_response
_layer_index=MediaIndex()

@app.api_route('/api/projects/{pid}/layers/files/{directory}/{key}',methods=['GET','HEAD'])
def layer_media(pid,directory,key,request:Request):
    file=layer_store.media_file(pid,directory,key,index=_layer_index)
    return media_response(file,request)

from . import layer_camera, layer_native

from fastapi.responses import Response,StreamingResponse

@app.get('/api/projects/{pid}/layers/files/color55/subject-{token}/frames/{index}')
def subject_plane(pid:str,token:str,index:int):
    from . import layer_live
    if not re.fullmatch('[A-Za-z0-9_-]{1,64}',pid) or not layer_live._token_ok(token) or not 0<=index<900:
        raise ValueError('蒙版编号无效')
    with connect() as db:layer_store._revision(db,pid)
    folder=layer_live._root(pid)
    z=folder/(token+'.zip')
    if not z.is_file() or z.is_symlink() or folder.is_symlink():raise ValueError('缺少主体蒙版')
    with zipfile.ZipFile(z) as pack:
        name='%05d.png'%index
        if name not in pack.namelist() or pack.getinfo(name).file_size>12*1024**2:raise ValueError('主体帧不存在')
        raw=pack.read(name)
    return Response(raw,media_type='image/png',headers={'Cache-Control':'no-store'})

def _live_body(frames):
    return StreamingResponse(frames,media_type='application/octet-stream',headers={'Cache-Control':'no-store, no-transform'})

@app.get('/api/projects/{pid}/layers/stream/{key}/{version}')
def live_plane(pid:str,key:str,version:int,begin:int,end:int):
    from . import layer_stream
    return _live_body(layer_stream.feed(pid,key,version,begin,end))

@app.get('/api/projects/{pid}/layers/art/{key}/{version}')
def art_plane(pid:str,key:str,version:int,begin:int,end:int):
    from . import layer_artplane
    import struct,zlib
    def run():
        last=None
        for n,x,y,w,h,raw in layer_artplane.frames(pid,key,version,begin,end):
            # Use a repeat marker only for the exact same plane and layout.
            # Per-frame timing is retained even for a long stationary title.
            if last is not None and raw is last[0] and last[1:]==(x,y,w,h):
                yield struct.pack('<6I',0xffffffff,n,x,y,w,h)
                continue
            data=zlib.compress(raw,1) if w*h else b''
            last=raw,x,y,w,h
            yield struct.pack('<6I',len(data),n,x,y,w,h)+data
    return _live_body(run())

@app.get('/api/projects/{pid}/layers/native')
def layer_native_sources(pid):
    return JSONResponse(layer_native.timeline_sources(pid),headers={'Cache-Control':'no-store'})

@app.get('/api/projects/{pid}/layers/native/{key}/index')
def layer_native_index(pid,key):
    return JSONResponse(layer_native.timeline_index(pid,key),headers={'Cache-Control':'no-store'})

@app.get('/api/projects/{pid}/layers/camera')
def camera_sources(pid):
    return JSONResponse(layer_camera.sources(pid),headers={'Cache-Control':'no-store'})

@app.get('/api/projects/{pid}/layers/camera/{key}/index')
def camera_index(pid,key):
    return JSONResponse(layer_camera.index(pid,key),headers={'Cache-Control':'no-store'})

@app.api_route('/api/projects/{pid}/layers/camera/{key}/media',methods=['GET','HEAD'])
def camera_media(pid,key,request:Request):
    return layer_camera.media(pid,key,request)

@app.post('/api/projects/{pid}/revision-review')
async def revision_review_action(pid,request:Request):
    from . import revision_review
    runtime.ensure_current()
    body=await request.json()
    p=get_project(pid)
    if not isinstance(body,dict) or body.get('expected_revision')!=p['revision']:raise ValueError('请刷新并重新选择当前版本')
    return await run_in_threadpool(revision_review.read,p)

@app.post('/api/projects/{pid}/revision-probe')
async def revision_probe_action(pid,request:Request):
    from . import revision_media
    runtime.ensure_current()
    return await run_in_threadpool(revision_media.probe_project,pid,await request.json())

@app.post('/api/projects/{pid}/director/{action}')
async def director_action(pid,action,request:Request):
    from . import director
    runtime.ensure_current()
    return await run_in_threadpool(director.execute,pid,action,await request.json())

@app.post('/api/projects/{pid}/visual/{action}')
async def visual_action(pid,action,request:Request):
    from . import visual_editor as visual
    runtime.ensure_current()
    body=await request.json()
    if not isinstance(body,dict):raise ValueError('画面编辑参数无效')
    if set(body)-{'scene_id','expected_revision','labels','frame'}:raise ValueError('画面编辑包含未知参数')
    if not isinstance(body.get('scene_id'),str):raise ValueError('请选择镜头')
    visual.revision(get_project(pid),body.get('expected_revision'))
    args={**body,'project_id':pid}
    if action=='layout':return await run_in_threadpool(visual.read,args,True)
    if action=='save':
        if 'labels' not in body:raise ValueError('缺少标识列表')
        return await run_in_threadpool(visual.edit,args,True)
    if action=='unlock':return visual.unlock(pid,body['scene_id'],body['expected_revision'])
    if action=='check':return await run_in_threadpool(visual.check,args)
    if action=='frame':
        scene=visual.scene_of(get_project(pid),body['scene_id'])
        pr_frame=body.get('frame',0)
        from .production import integer
        integer(pr_frame,0,scene['frames']-1,'画面帧号')
        return submit(pid,'准备标识编辑画面',lambda t:visual.frame_job(pid,body['scene_id'],body['expected_revision'],pr_frame,t))
    raise HTTPException(404)

@app.get('/api/projects/{pid}/visual/frames/{key}')
def visual_frame_file(pid,key):
    if not re.fullmatch(r'[a-f0-9]{16}',key):raise HTTPException(404)
    return analysis_file(pid,project_dir(pid)/'visual_frames'/(key+'.png'))
@app.middleware('http')
async def local_only(request:Request,call_next):
    host=request.url.hostname
    if host not in ['127.0.0.1','localhost','::1','testserver']:return JSONResponse({'detail':'工作台仅接受本机访问'},403)
    origin=request.headers.get('origin')
    if origin and urlparse(origin).hostname not in ['127.0.0.1','localhost','::1']:return JSONResponse({'detail':'拒绝外部网页请求'},403)
    if request.method in ['POST','PUT','PATCH','DELETE'] and request.headers.get('x-workbench')!='1':return JSONResponse({'detail':'请通过工作台操作'},403)
    return await call_next(request)
@app.exception_handler(ValueError)
async def value_error(request,e):return JSONResponse({'detail':str(e)},400)
@app.get('/api/health')
def health():
    from wb_port import instance_id
    return {'ok':True,'app':'yingxu-workbench','instance':instance_id(),**runtime.status()}
@app.get('/api/render-engine')
def render_engine_status(refresh:bool=False):
    from .render_engine import status
    return status({'refresh':refresh})
@app.get('/api/bootstrap')
def bootstrap():
    return {'runtime':runtime.status(),'projects':[{'id':p['id'],'name':p['name'],'status':p['status'],'updated':p['updated'],'asset_count':len(p['assets']),'scene_count':len(p['scenes'])} for p in list_projects()],'provider':provider_config(),'system':{'ffmpeg':bool(shutil.which('ffmpeg')),'ffprobe':bool(shutil.which('ffprobe')),'concat_installed':bool(concat_bridge.binary()),'concat_path':concat_bridge.binary(),'data_dir':str(DATA),'platform':'Windows'},'jobs':job_list()}
@app.get('/api/projects/{pid}')
def project(pid):return {'project':public_project(get_project(pid)),'jobs':job_list(pid),'events':events(pid),'agent_active':AGENT_PROJECTS.get(pid)}
@app.get('/api/projects/{pid}/picture-check')
def picture_report(pid,source:str,id:str):
    from . import picture_check
    return picture_check.read(pid,source,id)

@app.post('/api/projects/{pid}/edit-advice')
async def editorial_advice(pid,request:Request):
    from . import edit_advice
    return await run_in_threadpool(edit_advice.read,pid,await request.json())

@app.post('/api/projects/{pid}/visual-echo')
async def compare_appearance(pid,request:Request):
    from . import visual_echo
    return await run_in_threadpool(visual_echo.check,pid,await request.json())

@app.post('/api/projects/{pid}/score-mix')
async def apply_score_mix(pid,request:Request):
    from . import score_mix
    runtime.ensure_current()
    return await run_in_threadpool(score_mix.apply,pid,await request.json())

@app.get('/api/projects/{pid}/review-notes')
def read_review_notes(pid,source:str,id:str):
    from . import review_notes
    return review_notes.read(pid,source,id)

@app.post('/api/projects/{pid}/review-notes')
async def save_review_notes(pid,request:Request):
    from . import review_notes
    runtime.ensure_current()
    return await run_in_threadpool(review_notes.save,pid,await request.json())

@app.post('/api/projects/{pid}/review-sync')
async def sync_reference(pid,request:Request):
    from . import review_sync
    runtime.ensure_current()
    return await run_in_threadpool(review_sync.locate,pid,await request.json())

@app.post('/api/projects/{pid}/shot-polish')
async def polish_shot(pid,request:Request):
    from . import shot_polish
    runtime.ensure_current()
    return await run_in_threadpool(shot_polish.apply,pid,await request.json())

@app.get('/api/projects/{pid}/cut-review')
def review_cut(pid,offset:int=0,limit:int=100):
    from . import cut_safety
    if offset<0 or not 1<=limit<=500:raise ValueError('页码或数量超出范围')
    return cut_safety.report(get_project(pid),offset,limit)

@app.post('/api/projects/{pid}/cut-settings')
async def protect_cut(pid,request:Request):
    from . import cut_safety
    runtime.ensure_current()
    return await run_in_threadpool(cut_safety.configure,pid,await request.json())

@app.get('/api/projects/{pid}/timeline')
def timeline(pid,export_id:str=''):
    from .timeline_view import view,at_revision
    from .delivery import entry
    p=get_project(pid)
    return view(at_revision(p,entry(p,export_id)['revision']) if export_id else p)
@app.post('/api/projects/{pid}/review-agent')
async def review_agent(pid,request:Request):
    body=await request.json()
    from .timeline_view import repair_context
    p=get_project(pid)
    if body.get('expected_revision')!=p['revision']:raise ValueError('工程版本已变化')
    context=repair_context({'project_id':pid,'issue_id':body['issue_id']})
    if context['mapping']!='linked':raise ValueError('原镜头或口播选段已删除，请先人工重新定位')
    scope=body.get('scope','labels')
    instruction='处理用户登记的批注 '+body['issue_id']+'。先 review_context 读取绑定镜头、选段和问题原文。仅修改选定范围；完成后 revision_diff 对照起始版本并生成覆盖返修位置的预览，保留未通过复查的问题。'
    return agent_runner.start(pid,{'instruction':instruction,'scope':scope,'request_limit':body.get('request_limit',8),'allow_vision':True,'repair_issue_id':body['issue_id']},start_job)
@app.post('/api/projects')
async def new(request:Request):
    body=await request.json();return public_project(create_project(str(body.get('name','新的视频项目'))))
@app.patch('/api/projects/{pid}')
async def patch_project(pid,request:Request):
    ensure_idle(pid);body=await request.json();allowed={'name','script','instructions','roots','narration','music','lut_folder','reference','music_db','sfx_db','notes','caption_size','auto_sfx','style','audio_mode','mix_path'}
    if set(body)-allowed:raise ValueError('包含不能直接修改的字段')
    p=get_project(pid)
    for k,v in body.items():
        if k in ['music_db','sfx_db'] and not -60<=float(v)<=6:raise ValueError('音量应在 -60 到 +6 dB 之间')
        if k=='caption_size' and not 18<=int(v)<=100:raise ValueError('字幕字号应在 18 到 100 之间')
        if k=='roots' and (not isinstance(v,list) or len(v)>20):raise ValueError('最多支持 20 个素材目录')
        if k=='audio_mode' and v not in ['narration','mixed'] and not (v=='timeline' and p.get('audio_mode')=='timeline'):raise ValueError('声音模式无效')
    q=copy.deepcopy(p);q.update(body)
    if 'narration' in body and body['narration']!=p.get('narration'):
        duration=probe(body['narration'])['duration'] if body['narration'] else 0
        q['voice_duration']=duration;q['audio_ranges']=[[0,duration]] if duration else [];q['captions']=[];q['audio_mode']='narration';q['caption_suppression']=[]
        for key in ('voice_compilation','source_transcript','narration_draft','voice_takes','listening'):q.pop(key,None)
    commit_change(p,q,'更新项目设置');return public_project(q)
@app.post('/api/projects/{pid}/upload')
async def upload(pid,kind:str,file:UploadFile=File(...)):
    ensure_idle(pid);p=get_project(pid);filename=Path(file.filename or 'file').name
    from .cut_safety import require_unlocked
    require_unlocked(p,*{'narration':('dialogue','captions'),'captions':('captions',),'script':('script',)}.get(kind,()))
    allowed={'script':{'.docx','.txt','.md'},'captions':{'.srt','.vtt'},'narration':AUDIO|VIDEO,'music':AUDIO,'reference':VIDEO,'lut':{'.cube'}}
    if kind not in allowed or Path(filename).suffix.lower() not in allowed[kind]:raise ValueError('该位置不支持这个文件类型')
    from .media_reuse61 import store_upload
    folder=project_dir(pid)/'uploads'
    destination,reused=await run_in_threadpool(store_upload,folder,filename,file.file)
    if reused and kind in ('music','reference','narration') and p.get(kind)==str(destination):
        return public_project(p)
    snapshot(p,'导入'+kind)
    if kind=='script':p['script']=read_script(destination)
    elif kind=='captions':
        p['captions']=parse_srt(read_script(destination))
        if p.get('narration') and not p.get('voice_compilation') and p.get('audio_mode')!='mixed':p['source_transcript']=narration.source_record(p['narration'],p['captions'])
    elif kind=='lut':p['lut_folder']=str(folder)
    else:p[kind]=str(destination)
    if kind=='narration':
        p['voice_duration']=probe(destination)['duration'];p['audio_ranges']=[[0,p['voice_duration']]];p['audio_mode']='narration';p['captions']=[];p['caption_suppression']=[]
        for key in ('voice_compilation','source_transcript','narration_draft','voice_takes','listening'):p.pop(key,None)
    save_project(p);return public_project(p)
@app.post('/api/import-existing')
async def import_existing(request:Request):
    body=await request.json();folder=body.get('folder','')
    if not (Path(folder)/'timeline.json').is_file():raise ValueError('该目录里没有 timeline.json')
    # Import is queued because preparing real thumbnails can take a minute.
    holder=create_project(body.get('name') or '正在导入工程',status='导入中')
    def work(task):
        task.update(5,'读取工程、素材和字幕');p=import_edit_project(folder,body.get('name'));original=p['id']
        # Keep the placeholder ID stable so the UI can follow the same job.
        olddir=project_dir(original);newdir=project_dir(holder['id'])
        for a in p['assets']:
            for key in ['thumbnail']:
                if a.get(key):a[key]=str(newdir/Path(a[key]).relative_to(olddir))
            a['frames']=[str(newdir/Path(f).relative_to(olddir)) for f in a.get('frames',[])]
        for src in olddir.iterdir():shutil.move(str(src),str(newdir/src.name))
        p['id']=holder['id'];save_project(p)
        with connect() as c:c.execute('DELETE FROM projects WHERE id=?',(original,))
        return {'project_id':holder['id']}
    response=submit(holder['id'],'导入工程',work);response['project_id']=holder['id'];return response
@app.post('/api/projects/{pid}/jobs')
async def jobs(pid,request:Request):
    return start_job(pid,await request.json())
def start_job(pid,body):
    runtime.ensure_current()
    kind=body.get('kind');get_project(pid)
    if kind=='picture_check':
        from . import picture_check
        if set(body)-{'kind','id','source'}:
            raise ValueError('画面体检仅接受本工程的素材或导出编号')
        source,ident=body.get('source'),body.get('id')
        picture_check.target(get_project(pid),source,ident)
        return submit(pid,'画面体检',lambda t:picture_check.scan(pid,source,ident,t))
    if kind=='editor_import':
        from .editor_interchange import import_project
        from .agent_api import validate_arguments
        args={k:v for k,v in body.items() if k!='kind'};args['project_id']=pid
        validate_arguments('editor_import',args)
        if not args.get('inspection_token') or args.get('dry_run',True):raise ValueError('请先检查工程，再携带检查凭据导入')
        return submit(pid,'导入外部剪辑工程',lambda t:import_project(args,t))
    if kind in ('project_package','editor_handoff','timeline_preview'):
        p=get_project(pid);revision=body.get('expected_revision')
        if type(revision) is not int or revision!=p['revision']:raise ValueError('需要最新工程版本')
        from . import project_transfer,timeline_view
        if kind=='project_package':
            if type(body.get('include_media',True)) is not bool:raise ValueError('素材打包选项无效')
            return submit(pid,'整理可迁移工程',lambda t:project_transfer.package(pid,t,revision,body.get('include_media',True)))
        if kind=='editor_handoff':
            target=body.get('target','otio');mode=body.get('mode','source');audio_layout=body.get('audio_layout','mix')
            if target not in ('otio','premiere','resolve','jianying') or mode not in ('source','finished') or audio_layout not in ('mix','stems','original'):raise ValueError('交接软件或模式无效')
            return submit(pid,'导出剪辑软件交接工程',lambda t:project_transfer.handoff(pid,t,revision,target,mode,audio_layout))
        from .production import number
        start=number(body.get('start',0),0,10800,'预览起点');seconds=number(body.get('seconds',15),.1,60,'预览长度')
        if start>=sum(s['frames'] for s in p['scenes'])/p['fps']:raise ValueError('预览起点超出时间线')
        def preview_work(task):
            if get_project(pid)['revision']!=revision:raise ValueError('工程已变化')
            if not p.get('production') and not any(x.get('overlays') for x in p['scenes']):production_build.prepare(pid,task,revision)
            return render_project(pid,task,start,seconds)
        return submit(pid,'准备并预览实际混音',preview_work)
    if kind=='mix_check':
        from . import mix_verification
        return submit(pid,'检查实际混音分轨',lambda t:mix_verification.verify(pid,t))
    if kind=='export_scan':
        from . import export_scan,delivery
        delivery.entry(get_project(pid),body.get('export_id'))
        return submit(pid,'全片异常画面检查',lambda t:export_scan.scan(pid,body['export_id'],t))
    if kind=='narration_source_verify':
        from . import narration_local_review
        revision=body.get('expected_revision')
        if type(revision) is not int or revision!=get_project(pid)['revision']:raise ValueError('局部复核需要最新 expected_revision')
        start=narration.number(body.get('start'),0,10800,'局部复核起点')
        seconds=narration.number(body.get('seconds'),.2,30,'局部复核时长')
        return submit(pid,'复查局部原始口播',lambda t:narration_local_review.review(pid,t,start,seconds,revision))
    if kind=='narration_verify':
        from . import narration_verification
        return submit(pid,'复核实际精剪口播',lambda t:narration_verification.verify(pid,t))
    if kind=='production_prepare':
        revision=body.get('expected_revision')
        if isinstance(revision,bool) or not isinstance(revision,int) or revision!=get_project(pid)['revision']:raise ValueError('准备精剪需要最新 expected_revision')
        return submit(pid,'从当前时间线准备精剪',lambda t:production_build.prepare(pid,t,revision))
    if kind in ('preview','render'):
        rebuild=body.get('rebuild_bases',False)
        if type(rebuild) is not bool:raise ValueError('重做底片选项必须是布尔值')
        quality=body.get('quality')
        if quality is not None and quality not in ('draft','standard','high','master'):raise ValueError('导出画质档位仅支持 draft / standard / high / master')
        start=float(body.get('start',0)) if kind=='preview' else 0
        seconds=float(body.get('seconds',15)) if kind=='preview' else None
        if start<0 or (seconds is not None and not 0<seconds<=600):raise ValueError('预览时间范围无效')
        render_options={'rebuild_bases':rebuild}
        if quality is not None:
            render_options['quality']=quality
        return submit(pid,'生成精剪预览' if kind=='preview' else '导出成片',lambda t:render_project(pid,t,start,seconds,**render_options))
    if kind=='narration_compile':
        revision=body.get('expected_revision')
        if isinstance(revision,bool) or not isinstance(revision,int) or revision!=get_project(pid)['revision']:raise ValueError('口播精剪需要最新 expected_revision')
        return submit(pid,'执行口播精剪',lambda t:narration.compile_voice(pid,t,revision))
    actions={'scan':('扫描素材',lambda t:scan_project(pid,t)),'transcribe':('识别口播',lambda t:transcribe(pid,t)),'understand':('理解素材',lambda t:analyse_assets(pid,t)),'plan':('AI 剪辑方案',lambda t:create_plan(pid,t,True)),'roughcut':('规则试剪',lambda t:create_plan(pid,t,False)),'render':('导出成片',lambda t:render_project(pid,t,rebuild_bases=bool(body.get('rebuild_bases',False)))),'preview':('生成预览',lambda t:render_project(pid,t,float(body.get('start',0)),float(body.get('seconds',15)))),'revise':('AI 修改',lambda t:revise(pid,t,str(body.get('instruction','')))),'concat':('创建 Concat 工程',lambda t:concat_bridge.make_project(pid,t))}
    actions.update({'reference':('参考风格分析',lambda t:analyse_reference(pid,t)),'motion':('全片运动检测',lambda t:analyse_motion(pid,t,body.get('asset_id')))})
    actions['reference_scan']=('参考镜头本地扫描',lambda t:scan_reference(pid,t))
    actions.update({'reference_deep':('逐镜头参考分析',lambda t:review_reference(pid,t,body.get('max_batches',4))),'reference_audio':('参考声音分析',lambda t:analyse_audio(pid,t))})
    actions.update({'sound_semantics':('本地声音候选',lambda t:analyse_semantics(pid,t,body.get('max_segments',12))),'sound_design':('AI 声音设计',lambda t:generate_design(pid,t))})
    if kind not in actions:raise ValueError('任务类型无效')
    title,fn=actions[kind];return submit(pid,title,fn)

@app.get('/api/agent/tools')
def agent_tools(toolset:str='full'):
    if toolset=='core':
        from . import agent_v2
        return {'toolset':'core','tools':agent_v2.CORE_TOOLS,'config':agent_api.connection_config(),'profile':editorial.PROFILE}
    if toolset!='full':raise ValueError('toolset 仅支持 core 或 full')
    return {'toolset':'full','tools':agent_api.TOOLS,'config':agent_api.connection_config(),'profile':editorial.PROFILE}

@app.get('/api/projects/{pid}/agent-runs')
def agent_runs(pid):
    get_project(pid);return agent_runner.listing(pid)

@app.post('/api/projects/{pid}/agent-runs')
async def agent_start(pid,request:Request):
    return agent_runner.start(pid,await request.json(),start_job)

@app.post('/api/agent/runs/{rid}/stop')
def agent_stop(rid):return agent_runner.stop_run(rid)

@app.post('/api/agent/runs/{rid}/resume')
async def agent_resume(rid,request:Request):return agent_runner.resume(rid,await request.json(),start_job)

@app.get('/api/agent/runs/{rid}/images/{iid}')
def agent_image(rid,iid):
    agent_runner.read(rid)
    if not re.fullmatch('[a-f0-9]{16}',iid):raise ValueError('图片编号无效')
    p=agent_runner.folder()/(rid+'_'+iid+'.jpg')
    if not p.is_file():raise ValueError('抽帧不存在')
    return FileResponse(p)

@app.get('/api/agent/runs/{rid}/audio/{filename}')
def agent_audio(rid,filename):
    agent_runner.read(rid)
    if not re.fullmatch('[a-f0-9]{16}\\.(wav|mp3)',filename):raise ValueError('音频编号无效')
    p=agent_runner.folder()/(rid+'_'+filename)
    if not p.is_file():raise ValueError('试听文件不存在')
    return FileResponse(p,media_type='audio/wav' if filename.endswith('.wav') else 'audio/mpeg')

@app.get('/api/production-recipes')
def production_recipes():return recipes.listing()

@app.get('/api/projects/{pid}/narration')
def narration_state(pid):return narration.read({'project_id':pid})

@app.get('/api/projects/{pid}/narration/{kind}')
def narration_file(pid,kind,build:str=''):
    p=get_project(pid)
    if kind=='source':path=p.get('narration')
    elif kind=='compiled':
        compiled=p.get('voice_compilation') or {}
        if build and build!=compiled.get('id'):raise ValueError('口播版本已更新，请刷新播放器')
        path=narration.audio_path(p) if compiled else None
    else:raise ValueError('不支持的音频类型')
    if not path or not Path(path).is_file():raise ValueError('没有可播放的口播')
    return FileResponse(path)

@app.get('/api/production-recipes/{rid}/files/{fid}')
def recipe_file(rid,fid):
    path,entry=recipes.resource(rid,fid)
    return FileResponse(path,filename=path.name)

@app.post('/api/agent/call')
async def agent_call(request:Request):
    body=await request.json()
    name=body.get('name');args=body.get('arguments',{});toolset=body.get('toolset')
    from . import agent_v2
    use_v2=(toolset=='core' and name in agent_v2.CORE_TOOL_NAMES) or (toolset!='full' and name in agent_v2.CORE_TOOL_NAMES and name not in {t['name'] for t in agent_api.TOOLS})
    fn=agent_v2.execute if use_v2 else agent_api.execute
    return await run_in_threadpool(fn,name,args,start_job)

@app.get('/api/projects/{pid}/editorial')
def editorial_report(pid):return editorial.quality_report(get_project(pid))

@app.post('/api/projects/{pid}/editorial/profile')
async def editorial_profile(pid,request:Request):
    body=await request.json();return public_project(editorial.apply_profile(pid,body.get('expected_revision')))
@app.post('/api/jobs/{jid}/cancel')
def cancel(jid):return cancel_job(jid)
@app.post('/api/projects/{pid}/check')
def check(pid):
    ensure_idle(pid);p=get_project(pid);report=editorial.quality_report(p);p['issues']=report['issues'];save_project(p);return report
@app.patch('/api/projects/{pid}/scenes/{sid}')
async def patch_scene(pid,sid,request:Request):
    ensure_idle(pid);p=get_project(pid);q=copy.deepcopy(p);s=next((s for s in q['scenes'] if s['id']==sid),None)
    if not s:raise ValueError('镜头不存在')
    body=await request.json();allowed={'asset_id','source_in','title','labels','note','locked','exposure','saturation','denoise','stabilize','mosaic'}
    if set(body)-allowed:raise ValueError('不支持的镜头参数')
    if s.get('locked') and any(k!='locked' for k in body):raise ValueError('请先解锁镜头')
    if body.get('mosaic'):
        m=body['mosaic']
        if not all(k in m and isinstance(m[k],(int,float)) for k in ['x','y','w','h']):raise ValueError('遮挡范围无效')
        if not (0<=m['x']<1 and 0<=m['y']<1 and m['w']>0 and m['h']>0 and m['x']+m['w']<=1.001 and m['y']+m['h']<=1.001):raise ValueError('遮挡范围需要位于画面内')
    s.update(body);errors=[i for i in validate_plan(q) if i['severity']=='error']
    if errors:raise ValueError(errors[0]['text'])
    commit_change(p,q,'手动修改镜头');return public_project(q)
@app.patch('/api/projects/{pid}/assets/{aid}')
async def patch_asset(pid,aid,request:Request):
    ensure_idle(pid);p=get_project(pid);a=next((a for a in p['assets'] if a['id']==aid),None)
    if not a:raise ValueError('素材不存在')
    body=await request.json()
    if set(body)-{'description','tags','excluded','lut','log_profile','motion_start'}:raise ValueError('素材参数无效')
    if body.get('lut') and (not Path(body['lut']).is_file() or Path(body['lut']).suffix.lower()!='.cube'):raise ValueError('请选择存在的 .cube 文件')
    if 'motion_start' in body:
        start=float(body['motion_start'])
        if not math.isfinite(start) or not 0<=start<=a['duration']:raise ValueError('选片起点超出素材范围')
        if start!=a.get('motion_start',0):body['motion_start_manual']=True
    snapshot(p,'修改素材标记');a.update(body);save_project(p);return public_project(p)

@app.post('/api/projects/{pid}/reference/apply')
def apply_reference_style(pid):
    ensure_idle(pid);return public_project(apply_reference(pid))

@app.get('/api/projects/{pid}/reference/media')
def reference_media(pid):
    path=get_project(pid).get('reference','')
    if not path or not Path(path).is_file():raise HTTPException(404)
    return FileResponse(path,media_type=mimetypes.guess_type(path)[0] or 'video/mp4')

def analysis_file(pid,path,filename=None):
    file=Path(path or '').resolve();root=project_dir(pid).resolve()
    if not file.is_relative_to(root) or not file.is_file():raise HTTPException(404)
    return FileResponse(file,filename=filename)

@app.get('/api/projects/{pid}/reference/sheet/{index}')
def reference_sheet(pid,index:int,fp:str=''):
    profile=current_profile(get_project(pid))
    if not profile or (fp and fp!=profile['fingerprint']) or not 0<=index<len(profile['sheets']):raise HTTPException(404)
    return analysis_file(pid,profile['sheets'][index]['path'])

@app.get('/api/projects/{pid}/reference/metrics')
def reference_metrics(pid):
    profile=current_profile(get_project(pid))
    if not profile:raise HTTPException(404)
    return analysis_file(pid,profile['measured'].get('metrics_path'),'reference_frames.csv')

@app.get('/api/projects/{pid}/reference/review/sheet/{index}')
def review_sheet(pid,index:int,fp:str=''):
    p=get_project(pid);review=p.get('reference_review',{})
    if not valid_review(p) or (fp and fp!=review.get('fingerprint')) or not 0<=index<len(review.get('sheets',[])):raise HTTPException(404)
    return analysis_file(pid,review['sheets'][index]['path'])

@app.get('/api/projects/{pid}/reference/audio')
def reference_audio_preview(pid,fp:str=''):
    result=current_audio(get_project(pid))
    if not result or result.get('status')!='ready' or (fp and fp!=result.get('fingerprint')):raise HTTPException(404)
    return analysis_file(pid,result['preview_path'])

@app.get('/api/projects/{pid}/assets/{aid}/analysis.csv')
def motion_metrics(pid,aid):
    a=next((a for a in get_project(pid)['assets'] if a['id']==aid),None)
    result=a.get('motion_analysis') if a else None
    if not result or fingerprint(a['path'])!=result['fingerprint']:raise HTTPException(404)
    return analysis_file(pid,result.get('metrics_path'),'motion_frames.csv')

@app.get('/api/projects/{pid}/reference/sound/media')
def sound_evidence(pid,fp:str=''):
    result=current_semantics(get_project(pid))
    if not result or result.get('status')=='no_audio' or (fp and fp!=result['fingerprint']):raise HTTPException(404)
    return analysis_file(pid,result['preview_path'])

@app.get('/api/sound-effects/{kind}.wav')
def effect_audition(kind):
    if kind not in KINDS:raise HTTPException(404)
    import soundfile as sf,io
    from fastapi.responses import Response
    out=io.BytesIO();sf.write(out,synth_effect(kind)*.22,48000,format='WAV',subtype='PCM_16')
    return Response(out.getvalue(),media_type='audio/wav')

@app.post('/api/projects/{pid}/sound-design/apply')
def apply_sound(pid):
    ensure_idle(pid);return apply_design(pid)

@app.post('/api/projects/{pid}/sound-design/disable')
def disable_sound(pid):
    ensure_idle(pid);p=get_project(pid);q=copy.deepcopy(p)
    if p.get('production'):raise ValueError('精剪声音已锁定，请先返回源时间线再修改声音')
    q.pop('sound_design',None);q['auto_sfx']=False
    commit_change(p,q,'停用音效设计');return {'ok':True}
@app.post('/api/projects/{pid}/cut')
async def cut(pid,request:Request):
    ensure_idle(pid);p=get_project(pid);body=await request.json();snapshot(p,'删除指定时间段');remove_range(p,float(body['start']),float(body['end']));save_project(p);return public_project(p)
@app.post('/api/projects/{pid}/restore/{version}')
def restore(pid,version):
    ensure_idle(pid)
    if not re.fullmatch('[a-f0-9]{16}',version):raise ValueError('版本编号无效')
    p=get_project(pid);file=project_dir(pid)/'versions'/f'{version}.json'
    if not file.is_file():raise ValueError('找不到这个版本')
    from .cut_safety import preserve_locks
    old=json.loads(file.read_text(encoding='utf8'))
    preserve_locks(p,old)
    old['exports']=p['exports']
    commit_change(p,old,'恢复前自动备份',allow_visual=True)
    return public_project(old)
@app.get('/api/projects/{pid}/assets/{aid}/{kind}')
def asset_file(pid,aid,kind):
    p=get_project(pid);a=next((a for a in p['assets'] if a['id']==aid),None)
    if not a:raise HTTPException(404)
    path=a.get('thumbnail') if kind=='thumb' else a['path'] if kind=='media' else None
    if kind=='media' and a.get('kind')=='graphic':path=a.get('thumbnail')
    if not path or not Path(path).is_file():raise HTTPException(404)
    return FileResponse(path,media_type=mimetypes.guess_type(path)[0] or 'application/octet-stream')
@app.get('/api/projects/{pid}/exports/{eid}')
def exported(pid,eid,download:bool=False):
    p=get_project(pid);x=next((x for x in p['exports'] if x['id']==eid),None)
    if not x or not Path(x['path']).is_file():raise HTTPException(404)
    return FileResponse(x['path'],media_type='video/mp4',filename=x['name'] if download else None)
@app.get('/api/projects/{pid}/captions.srt')
def captions_file(pid):
    p=get_project(pid);dest=project_dir(pid)/'captions.srt';dest.write_text(srt_text(p['captions']),encoding='utf8');return FileResponse(dest,filename='captions.srt')
@app.get('/api/projects/{pid}/project.json')
def project_file(pid):
    p=get_project(pid);dest=project_dir(pid)/'project.json';write_json(dest,p);return FileResponse(dest,filename='project.json')
@app.post('/api/browse')
async def browse(request:Request):
    body=await request.json();path=body.get('path','');mode=body.get('mode','folder')
    if not path:
        roots=[f'{chr(x)}:/' for x in range(65,91) if Path(f'{chr(x)}:/').is_dir()];return {'path':'','parent':'','items':[{'name':x,'path':x,'directory':True} for x in roots]}
    root=Path(path)
    if not root.is_dir():raise ValueError('该文件夹不可访问，请检查路径或 NAS 连接')
    items=[]
    try:
        for f in sorted(root.iterdir(),key=lambda x:(not x.is_dir(),x.name.lower())):
            if f.name.startswith('.') or f.name in ['$RECYCLE.BIN','System Volume Information']:continue
            if f.is_dir() or mode!='folder':items.append({'name':f.name,'path':str(f),'directory':f.is_dir()})
            if len(items)>=500:break
    except PermissionError:raise ValueError('没有权限访问这个文件夹')
    return {'path':str(root),'parent':str(root.parent) if root.parent!=root else '', 'items':items}
@app.get('/api/provider')
def provider():return provider_config()
@app.put('/api/provider')
async def provider_save(request:Request):
    body=await request.json();key=body.pop('api_key','');body.pop('has_key',None)
    allowed={'base_url','model','vision_model','vision','max_tokens','timeout','json_mode','max_assets_per_run','agent_reasoning_effort'}
    if set(body)-allowed:raise ValueError('未知模型设置')
    config=provider_config();config.pop('has_key',None);config.update(body)
    if not re.match(r'^https?://[^\s]+$',config['base_url']):raise ValueError('请输入有效的 API 地址')
    if not 256<=int(config['max_tokens'])<=64000:raise ValueError('输出预算应在 256 到 64000 之间')
    if not 10<=float(config['timeout'])<=600:raise ValueError('超时时间应在 10 到 600 秒之间')
    if not 1<=int(config['max_assets_per_run'])<=500:raise ValueError('单次素材数量应在 1 到 500 之间')
    if config.get('agent_reasoning_effort','') not in ('','low','high','max'):raise ValueError('Agent 推理强度无效')
    store_key(key);set_setting('provider',config);return provider_config()
@app.post('/api/provider/test')
def provider_test():return test_provider()
@app.post('/api/provider/edit-check')
async def provider_edit_check(request:Request):
    from . import model_trial
    runtime.ensure_current()
    return await run_in_threadpool(model_trial.run,await request.json())
@app.get('/api/concat')
def concat_status():return concat_bridge.status()
@app.put('/api/concat')
async def concat_save(request:Request):
    body=await request.json();path=body.get('path','')
    if not Path(path).is_file():raise ValueError('找不到这个 Concat 程序')
    set_setting('concat_path',path);return {'ok':True}
@app.post('/api/projects/{pid}/open-concat')
def open_concat(pid):
    p=get_project(pid);path=p.get('concat_project')
    if not path or not Path(path).is_dir():raise ValueError('请先创建 Concat 工程')
    exe=concat_bridge.binary()
    if not exe:raise ValueError('请先在设置中选择 Concat 程序')
    subprocess.Popen([exe,'--project',path],creationflags=0);return {'ok':True}
@app.get('/')
def index():return FileResponse(APP/'web/index.html')
if (APP/'web/assets').exists():app.mount('/assets',StaticFiles(directory=str(APP/'web/assets')),name='assets')
