"""Bounded, declarative editorial graphics; never executes project code."""
from __future__ import annotations
import copy,json,math
from functools import lru_cache
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw,ImageFont
from . import core,production as pr

VERSION=1
FONT='C:/Windows/Fonts/msyhbd.ttc'
REG='C:/Windows/Fonts/msyh.ttc'

def text(v,n=40):
    if not isinstance(v,str) or not v.strip() or len(v)>n or any(ord(c)<32 for c in v):raise ValueError('示意文字须为非空单行文字，且不超过 '+str(n)+' 字')
    return v

def validate(spec):
    if isinstance(spec,dict) and spec.get('template') in ('product_compare','signal_split','report_focus','eq_adjust'):
        from .graphic_templates import validate as component_validate
        return component_validate(spec)
    if not isinstance(spec,dict) or set(spec)-{'template','heading','theme','frames','columns','note'}:raise ValueError('示意画面字段无效')
    if spec.get('template') not in ('comparison','signal_flow'):raise ValueError('请选择 comparison 或 signal_flow 模板')
    if spec.get('theme','dark') not in ('dark','light'):raise ValueError('示意画面配色无效')
    pr.integer(spec.get('frames'),30,1800,'示意画面帧数')
    if spec.get('heading'):text(spec['heading'],36)
    if spec.get('note'):text(spec['note'],60)
    cols=spec.get('columns')
    if not isinstance(cols,list) or not 2<=len(cols)<=4:raise ValueError('示意画面需要 2–4 列')
    counts=[]
    for c in cols:
        if not isinstance(c,dict) or set(c)-{'title','rows','nodes','accent'}:raise ValueError('示意列字段无效')
        text(c.get('title'),24)
        if type(c.get('accent',False)) is not bool:raise ValueError('强调选项无效')
        if spec['template']=='comparison':
            rows=c.get('rows');counts.append(len(rows) if isinstance(rows,list) else 0)
            if not isinstance(rows,list) or not 1<=len(rows)<=4 or 'nodes' in c:raise ValueError('每列需要 1–4 项参数')
            for r in rows:
                if not isinstance(r,dict) or set(r)!={'label','value'}:raise ValueError('参数须包含 label 和 value')
                text(r['label'],20);text(r['value'],32)
        else:
            nodes=c.get('nodes')
            if not isinstance(nodes,list) or not 2<=len(nodes)<=4 or 'rows' in c:raise ValueError('每列流程需要 2–4 个节点')
            for n in nodes:text(n,28)
    if counts and len(set(counts))!=1:raise ValueError('对比列的参数行数需要一致，以保持对应对齐')
    return spec

def load(path):
    if Path(path).stat().st_size>20000:raise ValueError('示意资料超过大小限制')
    return validate(json.loads(Path(path).read_text('utf8')))

@lru_cache(maxsize=96)
def font(size,bold=True):return ImageFont.truetype(FONT if bold else REG,size)

def typography(words,size,max_width,bold=True):
    # One rasterization, then alpha only: no per-frame glyph resizing or jitter.
    words=str(words)
    while size>22 and font(size,bold).getlength(words)>max_width:size-=1
    if font(size,bold).getlength(words)>max_width:raise ValueError('示意文字过长，请缩短后再生成')
    f=font(size,bold);bounds=f.getbbox(words);return f,bounds

class Renderer:
    def __new__(cls,spec):
        if isinstance(spec,dict) and spec.get('template') in ('product_compare','signal_split','report_focus','eq_adjust'):
            from .graphic_templates import Renderer as ComponentRenderer
            return ComponentRenderer(spec)
        return super().__new__(cls)
    def __init__(self,spec):
        self.spec=validate(spec);dark=spec.get('theme','dark')=='dark'
        self.bg=(18,25,35) if dark else (242,245,249)
        self.fg=(244,247,252) if dark else (33,45,61)
        self.muted=(169,184,204) if dark else (91,106,125)
        self.accent=(136,177,246) if dark else (46,101,190)
        self.line=(55,70,91) if dark else (196,207,221)
        self.layers=[];self.paths=[];n=len(spec['columns']);width=1680/n
        if spec.get('heading'):self.label(spec['heading'],960,95,54,1700,self.fg,0)
        for i,c in enumerate(spec['columns']):
            x=120+width*(i+.5);col=self.accent if c.get('accent') else self.fg
            self.label(c['title'],x,245,42,width-50,col,.08*i)
            if spec['template']=='comparison':
                rowh=560/len(c['rows'])
                for j,r in enumerate(c['rows']):
                    y=365+j*rowh;delay=.18+.08*i+.08*j
                    self.label(r['label'],x,y,27,width-50,self.muted,delay)
                    self.label(r['value'],x,y+52,54 if n<4 else 44,width-50,col,delay+.10)
            else:
                step=480/(len(c['nodes'])-1)
                for j,node in enumerate(c['nodes']):
                    y=375+j*step;self.label(node,x,y,34,width-70,col,.12+.12*j+.05*i)
                    if j<len(c['nodes'])-1:self.paths.append((int(x),int(y+64),int(y+step-26),.12+.12*j+.05*i))
        note=spec.get('note') or ('信号流程示意' if spec['template']=='signal_flow' else '参数对比示意')
        self.label(note,960,1000,24,1720,self.muted,.12,False)

    def label(self,words,x,y,size,width,color,delay,bold=True):
        f,b=typography(words,size,width,bold);im=Image.new('RGBA',(b[2]-b[0]+12,b[3]-b[1]+12))
        ImageDraw.Draw(im).text((6-b[0],6-b[1]),words,font=f,fill=(*color,255))
        self.layers.append((im,(round(x-im.width/2),round(y)),delay))

    def frame(self,fi):
        t=fi/30;im=Image.new('RGB',(1920,1080),self.bg);d=ImageDraw.Draw(im)
        for x,y1,y2,delay in self.paths:
            alpha=min(1,max(0,(t-delay)/.3));end=round(y1+(y2-y1)*alpha)
            if end>y1:
                d.line((x,y1,x,end),fill=self.line,width=3)
                pulse=(max(0,t-delay)*.55)%1;cy=round(y1+(end-y1)*pulse)
                d.ellipse((x-4,cy-4,x+4,cy+4),fill=self.accent)
        for glyph,xy,delay in self.layers:
            a=min(1,max(0,(t-delay)/.28));a=a*a*(3-2*a)
            if a:
                layer=glyph if a==1 else glyph.copy()
                if a!=1:layer.putalpha(glyph.getchannel('A').point(lambda v:round(v*a)))
                im.paste(layer,xy,layer)
        return np.asarray(im)

def create(args):
    if isinstance(args.get('spec'),dict) and args['spec'].get('template') in ('product_compare','signal_split','report_focus','eq_adjust'):
        from .graphic_templates import create as component_create
        return component_create(args)
    spec=copy.deepcopy(validate(args['spec']));name=text(args['name'],80)
    renderer=Renderer(spec)  # validate actual glyph fit before writing anything
    with core.TASK_LOCK,core.LOCK:
        pid=args['project_id'];core.ensure_idle(pid);p=core.get_project(pid)
        if p['revision']!=args['expected_revision']:raise ValueError('工程版本冲突，请重新读取')
        if p.get('production'):raise ValueError('先返回源时间线编辑，再创建示意素材')
        if args.get('dry_run'):return {'can_apply':True,'dry_run':True,'revision':p['revision'],'spec':spec}
        aid=core.uid();folder=core.project_dir(pid)/'graphics'/aid;folder.mkdir(parents=True)
        path=folder/'spec.json';core.write_json(path,spec)
        thumb=folder/'thumbnail.jpg';Image.fromarray(renderer.frame(min(45,spec['frames']-1))).resize((640,360)).save(thumb,quality=92)
        a=dict(id=aid,name=name,kind='graphic',path=str(path),width=1920,height=1080,duration=spec['frames']/30,fps=30,
               fingerprint=core.fingerprint(path),thumbnail=str(thumb),description='代码渲染示意 · '+spec.get('heading',name),tags=['示意'],
               generated_by='workbench',graphic_version=VERSION,graphic_spec=spec,excluded=False,log_profile='standard',lut='')
        q=copy.deepcopy(p);q['assets'].append(a);core.commit_change(p,q,'创建可编辑示意素材')
        return {'asset_id':aid,'revision':q['revision'],'spec':spec,'thumbnail_url':f'/api/projects/{pid}/assets/{aid}/thumb','edit_workflow':'修改 spec 后重新 graphic_create 创建新版本，再替换镜头 asset_id；旧素材与恢复版本保留'}
