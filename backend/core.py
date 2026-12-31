from __future__ import annotations
import base64,copy,ctypes,hashlib,json,os,re,sqlite3,threading,time,uuid
from pathlib import Path
from typing import Any

APP=Path(__file__).resolve().parent.parent
DATA=Path(os.environ.get('AICUT_DATA_DIR',APP/'data')).resolve()
DATA.mkdir(parents=True,exist_ok=True)
LOCK=threading.RLock()
AGENT_PROJECTS={}
AGENT_CONTEXT=threading.local()

def uid():return uuid.uuid4().hex[:16]
def now():return time.strftime('%Y-%m-%d %H:%M:%S')
def dump(x):return json.dumps(x,ensure_ascii=False,allow_nan=False)
def write_json(p:Path,value):
    p.parent.mkdir(parents=True,exist_ok=True)
    # Serialize before touching disk; each writer owns its temporary file.
    text=json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)
    temp=p.with_name(p.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with temp.open('x',encoding='utf8') as stream:stream.write(text)
        for attempt in range(9):
            try:
                os.replace(temp,p)
                return
            except PermissionError as exc:
                # Windows readers/AV can momentarily withhold DELETE sharing.
                # Retry only this local atomic replacement, never a model call.
                if getattr(exc,'winerror',None) not in (5,32,33) or attempt==8:raise
                time.sleep(.025*(attempt+1))
    finally:
        # Never remove another writer's file or the last committed destination.
        try:temp.unlink(missing_ok=True)
        except OSError:pass
def connect():
    c=sqlite3.connect(DATA/'workbench.db',timeout=30);c.row_factory=sqlite3.Row;return c
def init():
    with connect() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.execute('CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,name TEXT,updated TEXT,data TEXT)')
        c.execute('CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,project_id TEXT,kind TEXT,status TEXT,progress REAL,message TEXT,created TEXT,updated TEXT,result TEXT)')
        c.execute('CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT,project_id TEXT,job_id TEXT,time TEXT,message TEXT)')
        c.execute('CREATE TABLE IF NOT EXISTS layer_edits(project_id TEXT PRIMARY KEY,data TEXT NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT)')
        c.execute("UPDATE jobs SET status='interrupted',message='程序已重启，可重新运行任务',updated=? WHERE status IN ('running','queued')",(now(),))
def save_project(p,allow_visual=False,*,manual_locks=False):
    p['updated']=now()
    with LOCK,connect() as c:
        old=c.execute('SELECT data FROM projects WHERE id=?',(p['id'],)).fetchone()
        if old:
            from . import cut_safety
            stored=json.loads(old['data'])
            cut_safety.guard(stored,p,manual=manual_locks)
            if not allow_visual:
                from .visual_editor import guard
                guard(stored,p)
        c.execute('INSERT OR REPLACE INTO projects VALUES(?,?,?,?)',(p['id'],p['name'],p['updated'],dump(p)))
    return p
def get_project(pid):
    with connect() as c:r=c.execute('SELECT data FROM projects WHERE id=?',(pid,)).fetchone()
    if not r:raise ValueError('项目不存在')
    return json.loads(r['data'])
def list_projects():
    with connect() as c:rows=c.execute('SELECT data FROM projects ORDER BY updated DESC').fetchall()
    return [json.loads(r['data']) for r in rows]
def project_dir(pid):
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',pid):raise ValueError('项目编号无效')
    p=DATA/'projects'/pid;p.mkdir(parents=True,exist_ok=True);return p
def create_project(name,**extra):
    p={'id':uid(),'name':name.strip() or '未命名项目','created':now(),'updated':now(),'status':'待导入','script':'','instructions':'','roots':[],'narration':'','music':'','lut_folder':'','reference':'','assets':[],'captions':[],'scenes':[],'fps':30,'width':1920,'height':1080,'fit_mode':'contain','voice_duration':0,'audio_mode':'narration','mix_path':'','music_db':-25,'sfx_db':-16,'notes':[],'chat':[],'exports':[],'versions':[],'caption_size':48,'auto_sfx':True,'style':'数码评测 · 清爽动效','revision':0}
    p.update(extra);return save_project(p)
def snapshot(p,reason):
    version=uid();saved=copy.deepcopy(p)
    write_json(project_dir(p['id'])/'versions'/f'{version}.json',saved)
    p.setdefault('versions',[]).append({'id':version,'time':now(),'reason':reason,'revision':p.get('revision',0)})
    p['revision']=p.get('revision',0)+1
    return version

def commit_change(before,after,reason,allow_visual=False,*,manual_locks=False):
    with LOCK:
        current=get_project(before['id'])
        if current.get('revision',0)!=before.get('revision',0):raise ValueError('工程已被其他操作更新，请刷新后重试')
        from . import cut_safety
        cut_safety.guard(current,after,manual=manual_locks)
        if not allow_visual:
            from .visual_editor import guard
            guard(current,after)
        snapshot(before,reason)
        after['versions']=before['versions'];after['revision']=before['revision']
        return save_project(after,allow_visual=allow_visual,manual_locks=manual_locks)
def setting(key,default=None):
    with connect() as c:r=c.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
    return json.loads(r['value']) if r else default
def set_setting(key,value):
    with LOCK,connect() as c:c.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,dump(value)))
def event(pid,message,job_id=None):
    with LOCK,connect() as c:c.execute('INSERT INTO events(project_id,job_id,time,message) VALUES(?,?,?,?)',(pid,job_id,now(),message))
def events(pid):
    with connect() as c:r=c.execute('SELECT * FROM events WHERE project_id=? ORDER BY id DESC LIMIT 70',(pid,)).fetchall()
    return [dict(x) for x in r][::-1]
def fingerprint(path):
    p=Path(path);s=p.stat();return hashlib.sha256(f'{p.resolve()}|{s.st_size}|{s.st_mtime_ns}'.encode()).hexdigest()[:20]
def read_script(path):
    p=Path(path)
    if p.suffix.lower()=='.docx':
        import zipfile,xml.etree.ElementTree as ET
        with zipfile.ZipFile(p) as z:root=ET.fromstring(z.read('word/document.xml'))
        ns={'w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
        return '\n'.join(''.join(t.text or '' for t in para.findall('.//w:t',ns)) for para in root.findall('.//w:p',ns))
    if p.suffix.lower() not in ['.txt','.md','.srt','.vtt','.json']:raise ValueError('支持 DOCX、TXT、MD、SRT、VTT')
    try:return p.read_text(encoding='utf-8-sig')
    except UnicodeDecodeError:return p.read_text(encoding='gb18030')

# Windows DPAPI keeps an entered provider key bound to this Windows account.
class Blob(ctypes.Structure):_fields_=[('cbData',ctypes.c_ulong),('pbData',ctypes.POINTER(ctypes.c_ubyte))]
def protect(value:bytes,decrypt=False):
    if os.name!='nt':raise ValueError('此版本的密钥存储使用 Windows 系统加密')
    buf=ctypes.create_string_buffer(value);source=Blob(len(value),ctypes.cast(buf,ctypes.POINTER(ctypes.c_ubyte)));target=Blob()
    fn=ctypes.windll.crypt32.CryptUnprotectData if decrypt else ctypes.windll.crypt32.CryptProtectData
    if not fn(ctypes.byref(source),None,None,None,None,1,ctypes.byref(target)):raise ValueError('系统密钥加密失败')
    try:return ctypes.string_at(target.pbData,target.cbData)
    finally:ctypes.windll.kernel32.LocalFree(target.pbData)
def key_path():return DATA/'provider.key'
def store_key(key):
    if key=='__DELETE__':key_path().unlink(missing_ok=True)
    elif key:key_path().write_bytes(protect(key.encode()))
def api_key():return protect(key_path().read_bytes(),True).decode() if key_path().exists() else ''
def provider_config():
    p=setting('provider',{'base_url':'https://api.openai.com/v1','model':'','vision_model':'','vision':True,'max_tokens':6000,'timeout':120,'json_mode':False,'max_assets_per_run':60})
    p['has_key']=key_path().exists();return p
def public_project(p):
    q=copy.deepcopy(p)
    from .reference import current_profile
    from .reference_deep import valid_review
    from .reference_audio import current_audio
    from .audio_semantics import current_semantics,engine_status
    from .sound_design import current_design,current_draft
    from .analysis import ALGORITHM_VERSION
    q['reference_profile_valid']=bool(current_profile(p))
    q['reference_review_valid']=valid_review(p)
    q['reference_audio_valid']=bool(current_audio(p))
    q['reference_sound_valid']=bool(current_semantics(p))
    q['audio_engine_ready']=engine_status()['ready']
    q['sound_design_valid']=bool(current_design(p)) and p.get('audio_mode')!='mixed'
    q['sound_design_draft_valid']=bool(current_draft(p))
    for a in q['assets']:
        a['thumbnail_url']=f'/api/projects/{p["id"]}/assets/{a["id"]}/thumb' if a.get('thumbnail') else None
        a['media_url']=f'/api/projects/{p["id"]}/assets/{a["id"]}/media'
        try:a['motion_analysis_valid']=bool(a.get('motion_analysis') and a['motion_analysis']['fingerprint']==fingerprint(a['path']) and a['motion_analysis'].get('algorithm_version')==ALGORITHM_VERSION)
        except OSError:a['motion_analysis_valid']=False
    q['duration']=sum(s['frames'] for s in q['scenes'])/q['fps']
    return q

class Cancelled(Exception):pass
class Task:
    def __init__(self,pid,kind):self.id=uid();self.pid=pid;self.kind=kind;self.cancelled=threading.Event();self.process=None
    def check(self):
        if self.cancelled.is_set():raise Cancelled('任务已取消')
    def update(self,progress,message):
        self.check()
        with LOCK,connect() as c:c.execute('UPDATE jobs SET progress=?,message=?,updated=? WHERE id=?',(max(0,min(100,progress)),message,now(),self.id))
        event(self.pid,message,self.id)
TASKS={};PROJECT_TASKS={};TASK_LOCK=threading.RLock()  # A new draft may enqueue its own render under the edit lock.
def job_list(pid=None):
    with connect() as c:
        rows=c.execute('SELECT * FROM jobs WHERE project_id=? ORDER BY created DESC LIMIT 30',(pid,)).fetchall() if pid else c.execute('SELECT * FROM jobs ORDER BY created DESC LIMIT 30').fetchall()
    return [dict(r) for r in rows]
def submit(pid,kind,fn):
    with TASK_LOCK:
        ensure_idle(pid)
        task=Task(pid,kind);TASKS[task.id]=task;PROJECT_TASKS[pid]=task.id
        owner=getattr(AGENT_CONTEXT,'owner',None)
    with connect() as c:c.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?)',(task.id,pid,kind,'queued',0,'等待开始',now(),now(),'{}'))
    def work():
        AGENT_CONTEXT.owner=owner
        try:
            with connect() as c:c.execute("UPDATE jobs SET status='running' WHERE id=?",(task.id,))
            result=fn(task) or {};task.check()
            with connect() as c:c.execute("UPDATE jobs SET status='done',progress=100,message='已完成',updated=?,result=? WHERE id=?",(now(),dump(result),task.id))
            event(pid,f'{kind}已完成',task.id)
        except Cancelled:
            with connect() as c:c.execute("UPDATE jobs SET status='cancelled',message='已取消',updated=? WHERE id=?",(now(),task.id))
            event(pid,f'{kind}已取消',task.id)
        except Exception as e:
            message=str(e)
            if api_key():message=message.replace(api_key(),'[已隐藏]')
            with connect() as c:c.execute("UPDATE jobs SET status='error',message=?,updated=? WHERE id=?",(message[:1500],now(),task.id))
            event(pid,f'{kind}失败：{message[:500]}',task.id)
        finally:
            with TASK_LOCK:PROJECT_TASKS.pop(pid,None);TASKS.pop(task.id,None)
            AGENT_CONTEXT.owner=None
    threading.Thread(target=work,daemon=True).start();return {'job_id':task.id}
def ensure_idle(pid):
    if pid in AGENT_PROJECTS and AGENT_PROJECTS[pid]!=getattr(AGENT_CONTEXT,'owner',None):raise ValueError('Agent 正在操作此项目，请先停止 Agent 再手动修改')
    if pid in PROJECT_TASKS:raise ValueError('任务正在处理这个项目，完成后可继续修改')
def cancel_job(jid):
    if jid in TASKS:
        t=TASKS[jid];t.cancelled.set()
        if t.process and t.process.poll() is None:t.process.terminate()
    return {'ok':True}
