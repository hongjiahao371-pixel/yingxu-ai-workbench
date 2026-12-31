"""Configure ZCode without replacing unrelated settings; no model calls."""
from __future__ import annotations
import argparse,copy,datetime,json,os,subprocess,sys,uuid
from pathlib import Path

SERVER='yingxu-workbench'

def read_object(path):
    try:
        value=json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {}
    except (UnicodeError,json.JSONDecodeError):
        raise ValueError('配置文件不是有效的 UTF-8 JSON，未修改文件') from None
    if not isinstance(value,dict):raise ValueError('配置文件必须是 JSON 对象，未修改文件')
    return value

def server_config(app_dir,python,toolset='core'):
    app_dir=Path(app_dir).resolve();python=Path(python).resolve()
    if not python.is_file():raise ValueError('Python 程序路径不存在')
    bridge=app_dir/'agent_mcp.py'
    if not bridge.is_file():raise ValueError('所选工作台目录没有 agent_mcp.py')
    if toolset not in ('core','full'):raise ValueError('toolset 仅支持 core 或 full')
    return {'type':'stdio','command':str(python),'args':['-X','utf8',str(bridge),'--toolset',toolset],
            'env':{'PYTHONUTF8':'1'},'enabled':True,'timeoutMs':120000}

def configure(config_path,entry,*,apply=False,replace=False,fallback_path=None):
    path=Path(config_path)
    original=path.read_bytes() if path.exists() else None
    config=read_object(path);changed=copy.deepcopy(config)
    mcp=changed.setdefault('mcp',{})
    if not isinstance(mcp,dict):raise ValueError('已有 mcp 字段格式无效，未修改文件')
    servers=mcp.setdefault('servers',{})
    if not isinstance(servers,dict):raise ValueError('已有 mcp.servers 字段格式无效，未修改文件')
    # Adding the first native server disables ZCode's entire compatibility fallback.
    if not servers and fallback_path and Path(fallback_path).exists():
        fallback=read_object(Path(fallback_path)).get('mcpServers',{})
        if fallback:raise ValueError('已有 .agents/mcp.json 兼容配置；新增原生配置会使它失效。请先在 ZCode 中迁移已有连接，未修改文件')
    previous=servers.get(SERVER)
    if previous is not None and previous!=entry and not replace:
        raise ValueError('已有同名工作台连接且内容不同；核对安装路径后使用 --replace，未修改文件')
    servers[SERVER]=entry
    result={'config':str(path),'server':SERVER,'changed':changed!=config,'applied':False}
    if not apply or not result['changed']:return result
    path.parent.mkdir(parents=True,exist_ok=True)
    backup=None;temp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with temp.open('x',encoding='utf-8') as stream:
            json.dump(changed,stream,ensure_ascii=False,indent=2);stream.write('\n')
        if (path.read_bytes() if path.exists() else None)!=original:
            raise ValueError('配置在操作期间被其他程序修改，请重新检查后重试')
        if original is not None:
            stamp=datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
            backup=path.with_name(path.name+'.before-yingxu-'+stamp+'-'+uuid.uuid4().hex[:8]+'.bak')
            with backup.open('xb') as stream:stream.write(original)
        os.replace(temp,path)
    finally:
        temp.unlink(missing_ok=True)
    return {**result,'applied':True,'backup':str(backup) if backup else None}

def check_bridge(entry):
    """Use the real stdio transport, not a backend import or a model request."""
    messages=[{'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-06-18','capabilities':{},'clientInfo':{'name':'yingxu-connection-check','version':'1'}}},
              {'jsonrpc':'2.0','method':'notifications/initialized'},
              {'jsonrpc':'2.0','id':2,'method':'tools/list'},
              {'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'workbench_status','arguments':{}}}]
    env={**os.environ,**entry['env']}
    try:
        run=subprocess.run([entry['command'],*entry['args']],input=''.join(json.dumps(m)+'\n' for m in messages),
                           capture_output=True,text=True,encoding='utf-8',env=env,timeout=90,
                           creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    except (OSError,subprocess.TimeoutExpired):raise ValueError('工作台连接检查未完成；请检查程序路径和本地服务') from None
    try:
        replies={row['id']:row for row in (json.loads(line) for line in run.stdout.splitlines())}
        if run.returncode or any(replies[i].get('error') for i in (1,2,3)):raise ValueError()
        tools=replies[2]['result']['tools'];result=replies[3]['result']
        if result.get('isError'):raise ValueError()
        status=json.loads(next(c['text'] for c in result['content'] if c['type']=='text'))
        if not isinstance(tools,list) or not tools or status.get('restart_required'):raise ValueError()
        return {'connected':True,'version':status['version'],'tool_count':len(tools)}
    except (KeyError,ValueError,TypeError,StopIteration):
        # Do not echo arbitrary server output, project data or environment secrets.
        raise ValueError('工作台未通过握手和工具调用检查；请启动或更新工作台后重试') from None

def main(argv=None):
    parser=argparse.ArgumentParser(description='将映序工作台接入 ZCode；默认只检查计划，不写入配置。')
    parser.add_argument('--app-dir',type=Path,default=Path(__file__).resolve().parent)
    parser.add_argument('--python',type=Path,default=Path(sys.executable))
    parser.add_argument('--config',type=Path,default=Path.home()/'.zcode/cli/config.json')
    parser.add_argument('--toolset',choices=('core','full'),default='core',help='MCP 工具集：core=15 项通用精简核心工具（推荐），full=全部 89 项传统工具')
    parser.add_argument('--apply',action='store_true',help='写入连接，保留其他设置并创建备份')
    parser.add_argument('--replace',action='store_true',help='允许更新已有同名连接')
    parser.add_argument('--check',action='store_true',help='实际检查本机桥接，不调用模型；不代表宿主会话已经重载')
    args=parser.parse_args(argv)
    try:
        entry=server_config(args.app_dir,args.python,toolset=args.toolset)
        result=configure(args.config,entry,apply=args.apply,replace=args.replace,
                         fallback_path=Path.home()/'.agents/mcp.json' if args.config==Path.home()/'.zcode/cli/config.json' else None)
        if args.check:result['bridge']=check_bridge(entry)
        result['next']='在 ZCode 设置 → MCP 服务器确认 yingxu-workbench；新会话中调用 workbench_status。'
        print(json.dumps(result,ensure_ascii=False,indent=2));return 0
    except ValueError as exc:
        print(str(exc),file=sys.stderr);return 1

if __name__=='__main__':raise SystemExit(main())
