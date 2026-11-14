"""Start the local workbench and open its browser interface."""
import json,os,subprocess,sys,time,urllib.request,webbrowser
from pathlib import Path

ROOT=Path(__file__).resolve().parent
URL='http://127.0.0.1:8767'
def healthy():
    try:
        with urllib.request.urlopen(URL+'/api/health',timeout=1) as r:
            return json.load(r).get('app')=='yingxu-workbench'
    except Exception:return False

def main():
    if not healthy():
        import socket
        with socket.socket() as probe:
            if probe.connect_ex(('127.0.0.1',8767))==0:
                raise RuntimeError('Port 8767 is used by another program. Please close that program and try again.')
        if not (ROOT/'web/index.html').is_file():raise RuntimeError('The web interface is missing. Please restore the complete application folder.')
        data=ROOT/'data';data.mkdir(exist_ok=True)
        env=os.environ.copy();env['PYTHONUTF8']='1'
        with (data/'server.stdout.log').open('ab') as out,(data/'server.stderr.log').open('ab') as err:
            proc=subprocess.Popen([sys.executable,'-X','utf8','-m','uvicorn','backend.server:app','--host','127.0.0.1','--port','8767','--no-access-log'],cwd=ROOT,env=env,stdout=out,stderr=err,stdin=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW|subprocess.CREATE_NEW_PROCESS_GROUP)
        (data/'server.pid').write_text(str(proc.pid))
        deadline=time.monotonic()+45
        while time.monotonic()<deadline:
            if healthy():break
            if proc.poll() is not None:raise RuntimeError('The workbench failed to start. See data/server.stderr.log for details.')
            time.sleep(.25)
        else:raise RuntimeError('The workbench did not respond in time. See data/server.stderr.log.')
    if '--no-browser' not in sys.argv:webbrowser.open(URL)
    print(URL)

if __name__=='__main__':
    try:main()
    except Exception as e:
        if os.name=='nt':
            import ctypes
            ctypes.windll.user32.MessageBoxW(None,str(e),'AI Workbench - startup error',0x10)
        raise
