"""Identify the running backend, including unversioned local hotfixes."""
import hashlib
from pathlib import Path

VERSION='0.19.16'
def source_hash():
    h=hashlib.sha256()
    for p in sorted(Path(__file__).parent.glob('*.py')):
        h.update(p.name.encode());h.update(p.read_bytes())
    return h.hexdigest()[:16]

BUILD_ID=source_hash()

def status():return {'version':VERSION,'build_id':BUILD_ID,'restart_required':source_hash()!=BUILD_ID}

def ensure_current():
    if source_hash()!=BUILD_ID:raise ValueError('工作台程序已更新，后台需要重新启动；未开始新任务，已有任务与文件保留')
