from __future__ import annotations
import json,os,queue,shutil,subprocess,threading,time
from pathlib import Path
from .core import *
from .media import FLAGS

def binary():
    configured=setting('concat_path','')
    candidates=[configured,str(Path(os.environ.get('LOCALAPPDATA',''))/'Programs/Concat/concat.exe'),'C:/Program Files/Concat/concat.exe',shutil.which('concat') or '']
    return next((x for x in candidates if x and Path(x).is_file()),'')
class Concat:
    def __init__(self,root=None):
        exe=binary()
        if not exe:raise ValueError('尚未找到 Concat，请在设置中选择 concat.exe')
        env=os.environ.copy();env['CONCAT_MCP_ROOTS']=str((root or DATA).resolve())
        self.proc=subprocess.Popen([exe,'--mcp','headless'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=env,creationflags=FLAGS)
        self.lines=queue.Queue();self.counter=0
        def reader():
            for line in iter(self.proc.stdout.readline,b''):
                try:self.lines.put(json.loads(line.decode('utf8')))
                except (UnicodeDecodeError,json.JSONDecodeError):continue
            self.lines.put(None)
        threading.Thread(target=reader,daemon=True).start()
        self.request('initialize',{'protocolVersion':'2025-06-18','capabilities':{},'clientInfo':{'name':'yingxu-workbench','version':'0.1.0'}})
        self.send({'jsonrpc':'2.0','method':'notifications/initialized'})
    def send(self,message):self.proc.stdin.write((json.dumps(message,ensure_ascii=False)+'\n').encode());self.proc.stdin.flush()
    def request(self,method,params,timeout=120):
        self.counter+=1;identity=self.counter;self.send({'jsonrpc':'2.0','id':identity,'method':method,'params':params});deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            try:r=self.lines.get(timeout=max(.1,deadline-time.monotonic()))
            except queue.Empty:raise ValueError('Concat 响应超时')
            if r is None:raise ValueError('Concat 意外退出，请检查安装与显卡环境')
            if r.get('id')==identity:
                if 'error' in r:raise ValueError('Concat：'+str(r['error']))
                return r.get('result',{})
        raise ValueError('Concat 响应超时')
    def call(self,name,args):
        result=self.request('tools/call',{'name':name,'arguments':args})
        if result.get('isError'):raise ValueError('Concat：'+' '.join(x.get('text','') for x in result.get('content',[]))[:1200])
        structured=result.get('structuredContent')
        if structured is not None:return structured
        content='\n'.join(x.get('text','') for x in result.get('content',[]) if x.get('type')=='text')
        try:return json.loads(content)
        except json.JSONDecodeError:return {'text':content}
    def close(self):
        try:self.proc.stdin.close();self.proc.wait(timeout=10)
        except Exception:self.proc.kill();self.proc.wait()
    def __enter__(self):return self
    def __exit__(self,*args):self.close()
def pick_lanes(c,native,summary):
    tracks=sorted(summary.get('timeline',{}).get('tracks',[]),key=lambda t:t.get('index',0))
    ids=list(dict.fromkeys(t['id'] for t in tracks if t.get('id')))
    while len(ids)<2:
        created=c.call('track_add',{'path':native}).get('createdId')
        if not created or created in ids:raise ValueError('Concat 未能创建独立轨道')
        ids.append(created)
    return ids[1],ids[0]

def status():
    if not binary():return {'installed':False,'ready':False}
    with Concat() as c:
        version=c.call('concat_version',{});tools=c.request('tools/list',{})
    return {'installed':True,'ready':True,'binary':binary(),'version':version,'tool_count':len(tools.get('tools',[]))}
def make_project(pid,task):
    from .render import scene_cache,audio_mix
    from .media import validate_plan
    p=get_project(pid)
    if any(s.get('overlays') for s in p['scenes']):raise ValueError('Concat 暂不转换画中画或透明叠层，请从普通时间线直接预览或导出')
    if any(a['kind']=='graphic' and any(s['asset_id']==a['id'] for s in p['scenes']) for a in p['assets']) or any(s.get('redactions') for s in p['scenes']):raise ValueError('此工程有工作台示意动画或处理后遮挡，请使用精剪导出；Concat 尚不转换这些效果')
    errors=[i for i in validate_plan(p) if i['severity']=='error']
    if errors:raise ValueError(errors[0]['text'])
    if any(s.get('mosaic') for s in p['scenes']):raise ValueError('当前新增的跟踪马赛克请使用工作台导出；Concat 工程暂不转换这种遮罩。已烘焙的打码素材可正常导入。')
    folder=project_dir(pid)/'concat';folder.mkdir(exist_ok=True)
    native_name=f'edit_r{p["revision"]}_{uid()[:6]}'
    with Concat(DATA) as c:
        result=c.call('project_create',{'location':str(folder),'name':native_name,'video':{'width':p['width'],'height':p['height'],'rateNum':p['fps'],'rateDen':1}})
        native=str(folder/native_name)
        # The API owns the generated path; use it whenever returned.
        if isinstance(result,dict):native=result.get('path',native)
        summary=c.call('timeline_read',{'path':native})
        write_json(folder/'initial_summary.json',summary)
        video_track,audio_track=pick_lanes(c,native,summary)
        pos=0;native_clips=[]
        for i,s in enumerate(p['scenes']):
            task.update(i/len(p['scenes'])*75,f'写入 Concat 镜头 {i+1}/{len(p["scenes"])}')
            from .render import editorial_scene_cache
            from .editorial import enabled
            if s.get('mosaic'):raise ValueError('此镜头包含打码，请使用工作台导出；当前 Concat 桥接尚不输出打码遮罩')
            source=editorial_scene_cache(p,s,task)
            imported=c.call('media_import',{'path':native,'file':str(source)})
            media_id=imported.get('createdId')
            if not media_id:raise ValueError('Concat 未返回导入素材的编号')
            added=c.call('clip_add',{'path':native,'trackId':video_track,'mediaId':media_id,'start':pos})
            cid=added.get('createdId')
            if cid:c.call('clip_update',{'path':native,'clipId':cid,'patch':{'muted':True}})
            if s.get('title') and not s.get('labels') and not enabled(p):c.call('title_add',{'path':native,'start':pos,'duration':s['frames']/p['fps'],'above':True,'style':{'content':s['title'],'fontSize':.043,'color':'#f5f7f8','fontFamily':'Microsoft YaHei'},'offsetY':-.34})
            native_clips.append({'scene_id':s['id'],'clip_id':cid});pos+=s['frames']/p['fps']
        task.update(78,'写入字幕和声音轨道')
        captions=[]
        for q in p['captions']:
            pieces=[(q['start'],q['end'])]
            for x,y in p.get('caption_suppression',[]):
                parts=[]
                for a,b in pieces:
                    if b<=x or a>=y:parts.append((a,b))
                    else:
                        if a<x:parts.append((a,x))
                        if b>y:parts.append((y,b))
                pieces=parts
            captions.extend({'start':a,'end':b,'text':q['text']} for a,b in pieces if b-a>.02)
        if captions:c.call('captions_add',{'path':native,'captions':captions,'style':{'fontSize':.044,'color':'#fafafb','fontFamily':'Microsoft YaHei'},'offsetY':.40})
        # Each native project owns its audio; later exports must not overwrite it.
        audio_folder=Path(native)/'workbench_audio';audio_folder.mkdir(exist_ok=True)
        mix=audio_mix(p,task,audio_folder)
        imported=c.call('media_import',{'path':native,'file':str(mix)})
        c.call('clip_add',{'path':native,'trackId':audio_track,'mediaId':imported['createdId'],'start':0})
        c.call('project_save',{'path':native});c.call('project_close',{'path':native,'save':True})
    p['concat_project']=native;p['concat_revision']=p['revision'];save_project(p)
    write_json(folder/'mapping.json',{'project':native,'clips':native_clips,'revision':p['revision'],'structured_labels':'baked into footage; edit source labels in workbench'})
    write_json(folder/'workbench-source.json',p)
    write_json(Path(native)/'workbench-source.json',p)
    return {'path':native,'clips':len(native_clips)}
