"""Start the local workbench and open its browser interface."""
import json,os,subprocess,sys,time,urllib.request,webbrowser
from pathlib import Path

import wb_port
DIRECT=urllib.request.build_opener(urllib.request.ProxyHandler({}))

ROOT=Path(__file__).resolve().parent
START_TIMEOUT=90

def healthy(port):
    try:
        with DIRECT.open('http://127.0.0.1:%d/api/health'%port,timeout=1) as r:
            resp=json.load(r)
            return resp.get('app')=='yingxu-workbench' and resp.get('instance')==wb_port.instance_id()
    except Exception:return False

def port_is_taken(port):
    import socket
    with socket.socket() as probe:
        return probe.connect_ex(('127.0.0.1',port))==0

def stop_process(proc):
    """Never leave a half-started server behind. An orphan keeps the port and
    makes the next launch start a rival instance on another port."""
    try:
        subprocess.run(['taskkill','/PID',str(proc.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=20)
    except Exception:
        try:proc.terminate()
        except Exception:pass

def wait_healthy(port,deadline):
    while time.monotonic()<deadline:
        if healthy(port):return True
        time.sleep(.25)
    return False

def main():
    port=wb_port.resolve_port()
    URL='http://127.0.0.1:%d'%port
    if not healthy(port):
        if port_is_taken(port):
            # This port is already held. If it is this workbench still starting
            # up, wait for it instead of starting a second instance.
            if not (wb_port.service_is_running(port) or wb_port.own_instance_is_running()):
                raise RuntimeError('Port %d is used by another program. Please close that program and try again.'%port)
            if not wait_healthy(port,time.monotonic()+START_TIMEOUT):
                raise RuntimeError('The workbench did not respond in time. See data/server.stderr.log.')
        else:
            if not (ROOT/'web/index.html').is_file():raise RuntimeError('The web interface is missing. Please restore the complete application folder.')
            data=wb_port.DATA;data.mkdir(parents=True,exist_ok=True)
            env=os.environ.copy();env['NO_PROXY']='127.0.0.1,localhost';env['no_proxy']='127.0.0.1,localhost';env.update(PYTHONUTF8='1')
            env.update(AICUT_DATA_DIR=str(data),PYTHONDONTWRITEBYTECODE='1')
            with (data/'server.stdout.log').open('ab') as out,(data/'server.stderr.log').open('ab') as err:
                proc=subprocess.Popen([sys.executable,'-X','utf8','-m','uvicorn','backend.server:app','--host','127.0.0.1','--port',str(port),'--no-access-log'],cwd=ROOT,env=env,stdout=out,stderr=err,stdin=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW|subprocess.CREATE_NEW_PROCESS_GROUP)
            (data/'server.pid').write_text(str(proc.pid))
            deadline=time.monotonic()+START_TIMEOUT
            started=False
            while time.monotonic()<deadline:
                if healthy(port):started=True;break
                if proc.poll() is not None:
                    raise RuntimeError('The workbench failed to start. See data/server.stderr.log for details.')
                time.sleep(.25)
            if not started:
                stop_process(proc)
                raise RuntimeError('The workbench did not respond in time. See data/server.stderr.log.')
    wb_port.write_port_file(port)
    if '--no-browser' not in sys.argv:webbrowser.open(URL + ('/#layers' if (wb_port.DATA/'prefer-layers').exists() else ''))
    print(URL)

if __name__=='__main__':
    try:main()
    except Exception as e:
        if os.name=='nt':
            import ctypes
            # Only an interactive start may block on a dialog. An automated start
            # (--no-browser, used by the MCP bridge) reports through stderr.
            if '--no-browser' not in sys.argv:ctypes.windll.user32.MessageBoxW(None,str(e),'AI Workbench - startup error',0x10)
        raise
