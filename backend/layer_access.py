"""Bounded read-only media index and short range responses for the monitor."""
import json
import mimetypes
import os
import re
import sqlite3
import stat
import threading
from collections import OrderedDict

from fastapi.responses import FileResponse, Response


def select_index(db,pid):
    # Do not retain the grade history, editable document or compound recipes.
    row=db.execute("""select json_extract(data,'$.directory'),
                          json_extract(data,'$.files')
                   from layer_edits where project_id=?""",(pid,)).fetchone()
    return (row[0],json.loads(row[1])) if row else (None,{})


class MediaIndex:
    """A data_version counter is only comparable on the same connection.

    This connection never writes or holds an open read transaction across calls.
    Other writers (including external ones) therefore invalidate the index on
    their next commit. Paths and on-disk fingerprints are checked on every use.
    """
    def __init__(self):
        self._lock=threading.Lock()
        self._db=None
        self._identity=None
        self._version=None
        self._entries=OrderedDict()

    def _reset(self):
        if self._db is not None:
            self._db.close()
        self._db=None
        self._identity=None
        self._entries.clear()

    def close(self):
        with self._lock:
            self._reset()

    def get(self,path,pid):
        with self._lock:
            st=path.stat()
            identity=(path,st.st_dev,st.st_ino)
            if identity!=self._identity:
                self._reset()
                self._db=sqlite3.connect(path.absolute().as_uri()+'?mode=ro',uri=True,
                                         check_same_thread=False,isolation_level=None)
                self._identity=identity
            try:
                version=self._db.execute('pragma data_version').fetchone()[0]
                if version!=self._version:
                    self._entries.clear()
                    self._version=version
                if pid in self._entries:
                    self._entries.move_to_end(pid)
                    return self._entries[pid]
                entry=select_index(self._db,pid)
                if entry[0] is not None:
                    self._entries[pid]=entry
                    if len(self._entries)>4:self._entries.popitem(last=False)
                return entry
            except sqlite3.Error:
                self._reset()
                raise


SHORT_RANGE=2*1024*1024


def media_response(file,request):
    """Called on FastAPI's sync worker. Bound reads and avoid event-loop I/O.

    Single short ranges are satisfied in the existing worker. Long transfers,
    conditional requests, suffix and multipart ranges retain FileResponse's
    streaming, backpressure and standard HTTP handling.
    """
    st=file.stat()
    if not stat.S_ISREG(st.st_mode):
        raise ValueError('本机分层素材不可用')
    mime=mimetypes.guess_type(str(file))[0] or 'application/octet-stream'
    response=FileResponse(file,media_type=mime,stat_result=st,
                          headers={'Cache-Control':'private, no-cache'})
    response.chunk_size=512*1024
    match=re.fullmatch(r'bytes=(\d{1,18})-(\d{0,18})',request.headers.get('range',''),re.I|re.ASCII)
    if (not match or request.method!='GET' or 'if-range' in request.headers or
            len(request.headers.getlist('range'))!=1):
        return response
    start=int(match[1])
    end=min(int(match[2])+1,st.st_size) if match[2] else st.st_size
    if not 0<end-start<=SHORT_RANGE:
        return response
    with file.open('rb',buffering=0) as fp:
        opened=os.fstat(fp.fileno())
        if not os.path.samestat(st,opened) or (st.st_size,st.st_mtime_ns)!=(opened.st_size,opened.st_mtime_ns):
            raise ValueError('媒体正在变更，请刷新重试')
        fp.seek(start)
        data=fp.read(end-start)
    if len(data)!=end-start:
        raise ValueError('媒体正在变更，请刷新重试')
    headers=dict(response.headers)
    headers['content-range']=f'bytes {start}-{end-1}/{st.st_size}'
    headers['content-length']=str(len(data))
    return Response(content=data,status_code=206,headers=headers)
