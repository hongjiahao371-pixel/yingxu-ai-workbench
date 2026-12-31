"""Camera source monitor: project-bound ISO BMFF media; no transcoding.

The packet index is built directly from MP4 sample tables, not by reading the
entire mdat. Entries remain in decoder order, with display and decode clocks
reported independently in microseconds (including negative decode preroll).
"""
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
import base64
import re
import sqlite3
import struct
import threading

import av
from . import core, layer_store, layer_rebuild
from .layer_access import media_response

_MAX_PACKETS=540000
_MAX_INDEX=48*1024*1024
_SUFFIX={'.mp4','.mov','.m4v'}
_invalid='不支持该媒体的索引结构，请使用兼容预览'


def _check(b, msg=_invalid):
    if not b:raise ValueError(msg)


def _path(pid,folder,ref):
    if ref.get('bundled'):
        root=core.DATA/'projects'/pid/'layers'
        _check(root.resolve()==root and Path(folder).name==folder and folder not in ('','.','..'),
               '归档工程目录无效')
        parent=(root/folder).resolve()
        p=(parent/ref['bundled']).resolve()
        _check(root.is_relative_to(core.DATA.resolve()) and parent.is_relative_to(root)
               and p.is_relative_to(parent),'归档源文件超出工程范围')
    else:
        p=Path(ref['original'])
        _check(p.is_absolute() and p.resolve()==p,'本地源文件位置已改变')
    _check(p.suffix.lower() in _SUFFIX,'不是相机视频')
    return p


def _fingerprint(path):
    s=path.stat()
    return (s.st_size,s.st_mtime_ns,s.st_dev,s.st_ino)


def _catalog(pid,row):
    grouped={}
    deny=set()
    doc=row['doc']
    used={i['source']for i in doc['items']if i['kind']=='video'and not i.get('hidden')}
    blocked={i['source']for i in doc['items']if i['kind']=='video' and i.get('protected')}
    for key,s in row.get('origins',{}).items():
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',key):continue
        if s['mode'] not in ('recipe','direct','scene'):continue
        master=s.get('master') or (row['files'].get(key) if s['mode']=='direct' else None)
        # Never surface material protected by a screen privacy recipe,
        # even if another timeline item happens to point to the same file.
        hidden=key in blocked or any(x.get('protected') for x in s.get('parts',{}).get('layers',[]))
        if s.get('recipe'):
            cfg=layer_rebuild.unpack(s.get('recipe')) or {}
            hidden|=bool(cfg.get('protected')) or any(l.get('protected') or l.get('screen',{}).get('private')
                        or l.get('mask')=='pixelate' for l in cfg.get('layers',[]))
        for index,ref in enumerate([master]+s.get('extra',[])):
            if not isinstance(ref,dict):continue
            try:
                path=_path(pid,row['directory'],ref)
                if hidden:
                    deny.add(path)
                    continue
                if key not in used:continue
                stamp=_fingerprint(path)
                if not path.is_file() or stamp[0]<=0:continue
                if ref.get('original') and stamp[:2]!=(ref.get('bytes'),ref.get('modified')):continue
                if ref.get('bundled') and stamp[0]!=ref.get('bytes'):continue
            except (KeyError,ValueError,TypeError,OSError):
                continue
            name=(s.get('names')or [])
            label=name[index]if index<len(name)else (s.get('source')if index==0 else path.name)
            item=grouped.setdefault(path,dict(name=Path(label or path.name).name,path=path,
                stamp=stamp,entries=[],fps=doc['fps']))
            item['entries'].append((key,index,s,doc['media'][key].get('frames',0)))
    entries={}
    for path,item in grouped.items():
        if path in deny:continue
        key,i,_,_=item['entries'][0]
        cid=f'{key}:{i}'
        keys=[k for k,_,_,_ in item['entries']]
        item['public']=dict(id=cid,name=item['name'],bytes=item['stamp'][0],keys=keys,
             supported=True,note='原始视频 · 不含时间线调色及包装',
             url=f'/api/projects/{pid}/layers/camera/{cid}/media')
        entries[cid]=item
    return entries


class CameraRegistry:
    """One read-only connection for comparing SQLite data_version per request."""
    def __init__(self):
        self.lock=threading.Lock()
        self.conn=None
        self.identity=None
        self.cache=OrderedDict()
        self.version=None

    def close(self):
        with self.lock:
            if self.conn is not None:self.conn.close()
            self.conn=None
            self.cache.clear()

    def get(self,pid):
        _check(isinstance(pid,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,64}',pid),'项目编号无效')
        db=core.DATA/'workbench.db'
        with self.lock:
            st=db.stat()
            identity=(db,st.st_dev,st.st_ino)
            if self.conn is None or self.identity!=identity:
                if self.conn:self.conn.close()
                self.conn=sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,isolation_level=None,check_same_thread=False)
                self.identity=identity;self.cache.clear()
            version=self.conn.execute('PRAGMA data_version').fetchone()[0]
            if version!=self.version:self.cache.clear();self.version=version
            if pid not in self.cache:
                self.conn.execute('BEGIN')
                try:
                    row=layer_store._read(self.conn,pid)
                    revision=layer_store._revision(self.conn,pid)
                finally:self.conn.rollback()
                _check(row and row.get('base')==revision,'请先准备当前版本的多轨工程')
                self.cache[pid]=_catalog(pid,row)
                if len(self.cache)>3:self.cache.popitem(last=False)
            self.cache.move_to_end(pid)
            return self.cache[pid]


_registry=CameraRegistry()


def sources(pid):
    return dict(sources=[item['public']for item in _registry.get(pid).values()])


def _lookup(pid,key):
    item=_registry.get(pid).get(key)
    _check(item,'不在工程的可用相机原片列表中')
    try:
        path=item['path']
        _check(path.resolve()==path and _fingerprint(path)==item['stamp'],'原片已变更，请重新导入')
    except OSError:
        raise ValueError('相机原片不可用') from None
    return item


def media(pid,key,request):
    return media_response(_lookup(pid,key)['path'],request)


def _boxes(view):
    pos=0
    while pos+8<=len(view):
        n,kind=struct.unpack_from('>I4s',view,pos)
        head=8
        if n==1:n=struct.unpack_from('>Q',view,pos+8)[0];head=16
        if n==0:n=len(view)-pos
        _check(head<=n<=len(view)-pos)
        yield kind,view[pos+head:pos+n]
        pos+=n


def _moov(file,size):
    data=[]
    meta=None
    pos=0
    with file.open('rb')as fp:
        for _ in range(1024):
            if pos+8>size:break
            fp.seek(pos)
            n,kind=struct.unpack('>I4s',fp.read(8))
            head=8
            if n==1:n=struct.unpack('>Q',fp.read(8))[0];head=16
            if n==0:n=size-pos
            _check(head<=n<=size-pos and kind!=b'moof')
            if kind==b'mdat':data.append((pos+head,pos+n))
            if kind==b'moov':
                _check(meta is None and n<=_MAX_INDEX)
                meta=memoryview(fp.read(n-head))
                _check(len(meta)==n-head)
            pos+=n
    _check(meta is not None and data and len(data)<=64)
    return meta,data


def _table(view,fmt):
    fmt='>'+fmt
    n=struct.unpack_from('>I',view,4)[0]
    _check(n<=_MAX_PACKETS and len(view)==8+n*struct.calcsize(fmt))
    return list(struct.iter_unpack(fmt,view[8:]))


def _codec(codec,tag,b):
    if codec=='h264':
        _check(len(b)>=7 and b[0]==1)
        return 'avc1.'+b[1:4].hex()
    _check(codec=='hevc'and len(b)>=23 and b[0]==1)
    profile=['','A','B','C'][b[1]>>6]+str(b[1]&31)
    flags=int(format(int.from_bytes(b[2:6]),'032b')[::-1],2)
    tier='H'if b[1]&32 else 'L'
    constraints=''.join(f'.{n:02X}'for n in b[6:12].rstrip(b'\0'))
    return f'{"hev1" if tag=="hev1" else "hvc1"}.{profile}.{flags:X}.{tier}{b[12]}{constraints}'


def _packets(stbl,scale,mdat):
    sizes=stbl[b'stsz']
    common,count=struct.unpack_from('>II',sizes,4)
    _check(0<count<=_MAX_PACKETS)
    if not common:_check(len(sizes)==12+count*4)
    ids={k-1 for k, in _table(stbl[b'stss'],'I')} if b'stss'in stbl else None
    _check(ids is None or (0 in ids and max(ids)<count))
    sections=_table(stbl[b'stsc'],'III')
    chunks=_table(stbl[b'co64'],'Q') if b'co64'in stbl else _table(stbl[b'stco'],'I')
    _check(0<len(sections)<=len(chunks)<=count and sections[0][0]==1)
    _check(all(a[0]<b[0]for a,b in zip(sections,sections[1:])))
    _check(sections[-1][0]<=len(chunks))
    delta=_table(stbl[b'stts'],'II')
    _check(all(n and d for n,d in delta) and sum(n for n,d in delta)==count)
    clock=(d for n,d in delta for _ in range(n))
    if b'ctts'in stbl:
        ctts=stbl[b'ctts']
        _check(ctts[0]in (0,1))
        offsets=_table(ctts,'Ii' if ctts[0]==1 else 'II')
        _check(sum(n for n,_ in offsets)==count)
        delay=(d for n,d in offsets for _ in range(n))
    else:delay=None
    packets=[]
    t=row=last_end=0
    for idx,(offset,) in enumerate(chunks,1):
        if row+1<len(sections) and sections[row+1][0]==idx:row+=1
        _,length,track=sections[row]
        _check(track==1 and length>0 and len(packets)+length<=count)
        _check(offset>=last_end)
        for _ in range(length):
            k=len(packets)
            size=common or struct.unpack_from('>I',sizes,12+k*4)[0]
            _check(0<size<=32*1024*1024)
            pts=t+(next(delay)if delay is not None else 0)
            packets.append([offset,size,pts,t,int(ids is None or k in ids)])
            offset+=size
            t+=next(clock)
        _check(any(a<=chunks[idx-1][0] and offset<=b for a,b in mdat))
        last_end=offset
    _check(len(packets)==count and t>0)
    zero=min(p[2]for p in packets)
    for p in packets:
        p[2]=round((p[2]-zero)*1000000/scale)
        p[3]=round((p[3]-zero)*1000000/scale)
    _check(packets[0][2]==0 and len({p[2]for p in packets})==count)
    return packets,t/scale


@lru_cache(maxsize=4)
def _index(path,stamp):
    meta,mdat=_moov(path,stamp[0])
    for kind,atom in _boxes(meta):
        if kind!=b'trak':continue
        track=dict(_boxes(atom))
        mdia=dict(_boxes(track[b'mdia']))
        if mdia[b'hdlr'][8:12]!=b'vide':continue
        if b'edts'in track:
            elst=dict(_boxes(track[b'edts'])).get(b'elst')
            if elst is not None:_check(struct.unpack_from('>I',elst,4)[0]==1)
        mdhd=mdia[b'mdhd']
        scale=struct.unpack_from('>I',mdhd,20 if mdhd[0] else 12)[0]
        _check(scale>0)
        stbl=dict(_boxes(dict(_boxes(mdia[b'minf']))[b'stbl']))
        packets,seconds=_packets(stbl,scale,mdat)
        break
    else:raise ValueError('未找到视频轨道')
    # Read just enough from the first GOP to verify the elementary stream
    # and check container clocks against FFmpeg's interpretation of edits.
    with av.open(str(path),options={'probesize':'1048576','analyzeduration':'250000'})as c:
        stream=c.streams.video[0]
        cc=stream.codec_context
        _check(cc.name in ('h264','hevc') and cc.extradata and stream.frames==len(packets))
        _check(stream.width>0 and stream.height>0 and stream.time_base.numerator==1 and stream.time_base.denominator==scale)
        if stream.duration:_check(abs(seconds-float(stream.time_base*stream.duration))<=.001)
        for j,p in enumerate(c.demux(stream)):
            if j>=6 or not p.size:break
            entry=packets[j]
            _check(p.pos==entry[0] and p.size==entry[1] and p.pts is not None)
            _check(entry[2]==round((p.pts-(stream.start_time or 0))*1000000/scale))
        _check(_fingerprint(path)==stamp)
        width,height=stream.width,stream.height
        if cc.format:depth=max(x.bits for x in cc.format.components)
        elif cc.name=='hevc':depth=8+(cc.extradata[17]&7)
        else:
            _check(cc.extradata[1] in (66,77,88,100))
            depth=8
        return dict(codec=_codec(cc.name,cc.codec_tag,cc.extradata),
                    description=base64.b64encode(cc.extradata).decode('ascii'),
                    width=width,height=height,depth=depth,
                    bFrames=bool(cc.has_b_frames),duration=seconds,frames=len(packets),
                    fps=float(stream.average_rate or len(packets)/seconds),packets=packets)



def _maps(item,index):
    mapping={}
    for key,part,spec,n in item['entries']:
        if not 0<n<=_MAX_PACKETS:continue
        recipe=layer_rebuild.unpack(spec.get('recipe')) or {}
        if spec['mode']=='direct':
            ids=[int(i*index['fps']/item['fps']+1e-7) for i in range(n)]
        elif 'ids' in recipe:
            ids=recipe['ids'][:n]
        else:
            ids=[None]*n
            for layer in recipe.get('layers',[]):
                if layer.get('src')!=part:continue
                start=layer.get('start',0)
                src_ids=(layer.get('subrecipe') or layer).get('ids',[])
                for i,v in enumerate(src_ids,start):
                    if i>=n:break
                    if i<0:continue
                    ids[i]=v
        mapping[key]=dict(ids=[v if type(v)==int and 0<=v<index['frames'] else None for v in ids])
    return mapping


def index(pid,key):
    item=_lookup(pid,key)
    public=dict(item['public'])
    try:
        meta=_index(item['path'],item['stamp'])
        public.update(meta,maps=_maps(item,meta))
    except (av.FFmpegError,ValueError,TypeError,KeyError,IndexError,AttributeError,
            OSError,ArithmeticError,struct.error):
        public.update(supported=False,note=_invalid,maps={})
    return public
