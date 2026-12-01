"""Reusable editorial components; fixed glyph rasters, seek-safe motion, frozen pictures."""
from __future__ import annotations
import copy,io,base64
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw,ImageOps
from . import core,media,production as pr

NAMES={'product_compare':'产品图文对比','signal_split':'分频与独立驱动','report_focus':'报告重点放大','eq_adjust':'EQ 调节原理示意'}

def catalog():
    common={'frames':150,'theme':'light','animation':'reveal','accent':'#5B8DEF'}
    return {'templates':[
        {'id':'eq_adjust','name':NAMES['eq_adjust'],'description':'示意低中高频相对调整；固定显示非 APP 实录、非实测频响，不能作为产品功能的实证。','spec':{**common,'template':'eq_adjust','heading':'自定义 EQ','product':'产品型号'},'sound_hint':'保留原配音；示意不处理试听声音'},
        {'id':'product_compare','name':NAMES['product_compare'],'description':'真实产品图、型号和参数按列对齐，逐行显现。','spec':{**common,'template':'product_compare','heading':'核心差异','columns':[{'title':'产品 A','rows':[{'label':'参数名称','value':'填写数值'}]},{'title':'产品 B','rows':[{'label':'参数名称','value':'填写数值'}]}]},'images':'每列 image={asset_id,seconds}，图片或实拍视频帧；须填写真实素材。','sound_hint':'轻点击或短柔和提示音，避开口播重音'},
        {'id':'signal_split','name':NAMES['signal_split'],'description':'处理、驱动与高低音分支分层展开，沿路径显示信号脉冲。','spec':{**common,'template':'signal_split','heading':'信号如何到达单元','columns':[{'title':'方案 A','nodes':['功放','感容分频','高音单元','中低音单元']},{'title':'方案 B','nodes':['数字处理','独立功放','高音单元','中低音单元']}]},'sound_hint':'节点轻点，整组揭示用短确认音'},
        {'id':'report_focus','name':NAMES['report_focus'],'description':'真实报告自底部进入，放大指定区域，再用荧光笔突出原文。','spec':{**common,'template':'report_focus','heading':'报告中的关键数据','focus':[.1,.2,.8,.4],'highlights':[[.15,.25,.6,.08]],'source_label':'请填写报告名称与页码'},'images':'image={asset_id,seconds} 只能选择已导入的真实报告图片，不生成或伪造报告。','sound_hint':'纸张移动配短摩擦声，划重点配轻落点'}],
        'controls':{'theme':['light','dark'],'animation':['reveal','fade','none'],'accent':'#RRGGBB','frames':'60–1800','note':'可选单行说明'},'fps':30,'width':1920,'height':1080}

def picture(value):
    if not isinstance(value,dict):raise ValueError('图片引用必须是对象')
    if 'path' in value:
        if set(value)!={'path','sha256'} or not Path(value['path']).is_absolute() or not isinstance(value['sha256'],str) or len(value['sha256'])!=64:raise ValueError('图片快照无效')
    elif set(value)-{'asset_id','seconds'} or not isinstance(value.get('asset_id'),str):raise ValueError('请选择真实图片素材编号')
    else:pr.number(value.get('seconds',0),0,10800,'图片取帧时间')

def rect(value):
    if not isinstance(value,list) or len(value)!=4:raise ValueError('区域须为 [x,y,w,h] 比例')
    x,y,w,h=[pr.number(v,0,1,'区域') for v in value]
    if w<=0 or h<=0 or x+w>1.000001 or y+h>1.000001:raise ValueError('区域越界')

def validate(s):
    if isinstance(s,dict) and s.get('template')=='eq_adjust':
        from .eq_graphic import validate as eq_validate
        return eq_validate(s)
    from .generated_graphics import text
    allowed={'template','frames','theme','animation','accent','heading','note'}
    t=s.get('template');allowed|={'image','focus','highlights','source_label'} if t=='report_focus' else {'columns'}
    if set(s)-allowed or t not in NAMES:raise ValueError('组件字段或类型无效')
    pr.integer(s.get('frames'),60,1800,'组件帧数')
    if s.get('theme','light') not in ('light','dark') or s.get('animation','reveal') not in ('fade','reveal','none'):raise ValueError('组件风格无效')
    import re
    if not re.fullmatch('#[0-9A-Fa-f]{6}',s.get('accent','#5B8DEF')):raise ValueError('强调色须为十六进制颜色')
    for k,n in [('heading',36),('note',60),('source_label',70)]:
        if k in s:text(s[k],n)
    if t=='report_focus':
        if 'image' in s:picture(s['image'])
        rect(s.get('focus',[0,0,1,1]));highlights=s.get('highlights',[])
        if not isinstance(highlights,list) or not 1<=len(highlights)<=6:raise ValueError('报告需 1–6 处重点区域')
        for h in highlights:
            rect(h);x,y,w,hh=s.get('focus',[0,0,1,1])
            if h[0]<x or h[1]<y or h[0]+h[2]>x+w+.000001 or h[1]+h[3]>y+hh+.000001:raise ValueError('重点必须落在放大区域内')
    else:
        cols=s.get('columns')
        if not isinstance(cols,list) or not 2<=len(cols)<=3:raise ValueError('产品组件需要 2–3 列')
        for c in cols:
            if not isinstance(c,dict) or set(c)-({'title','image','rows'} if t=='product_compare' else {'title','nodes'}):raise ValueError('组件列字段无效')
            text(c.get('title'),24)
            if t=='product_compare':
                if 'image' in c:picture(c['image'])
                rows=c.get('rows')
                if not isinstance(rows,list) or not 1<=len(rows)<=3:raise ValueError('产品组件需要 1–3 行参数')
                for r in rows:
                    if not isinstance(r,dict) or set(r)!={'label','value'}:raise ValueError('参数字段无效')
                    text(r['label'],18);text(r['value'],28)
            else:
                if not isinstance(c.get('nodes'),list) or len(c['nodes'])!=4:raise ValueError('分频组件需要处理、分频/驱动、高音、低音四个节点')
                for v in c['nodes']:text(v,20)
        if t=='product_compare' and len({len(c['rows']) for c in cols})!=1:raise ValueError('产品参数行数必须相等')
    return s

def images(spec):
    return [spec] if spec['template']=='report_focus' else spec.get('columns',[]) if spec['template']=='product_compare' else []

def freeze(spec,p,folder):
    s=copy.deepcopy(validate(spec));folder.mkdir(parents=True,exist_ok=True)
    for i,c in enumerate(images(s)):
        ref=c.get('image')
        if not ref or 'path' in ref:raise ValueError('请用已导入素材的 asset_id 指定图片，不接受任意路径')
        a=next((a for a in p['assets'] if a['id']==ref['asset_id'] and a['kind'] in ('image','video') and not a.get('excluded')),None)
        if not a:raise ValueError('找不到组件使用的真实素材')
        seconds=ref.get('seconds',0)
        if a['kind']=='video' and not seconds<a['duration']:raise ValueError('组件取帧时间越界')
        if a['kind']=='image' and seconds:raise ValueError('图片素材取帧时间应为零')
        if a['kind']=='video' and a.get('log_profile','unknown') not in ('standard','unknown'):raise ValueError('Log 实拍请先导出调色后的静帧，再用于图文组件')
        before=pr.stamp(a['path']);target=folder/f'image-{i}.png'
        if a['kind']=='image':
            with Image.open(a['path']) as im:
                im=ImageOps.exif_transpose(im).convert('RGBA');im.thumbnail((1920,1080));im.save(target)
        else:Image.fromarray(media.read_frame(a['path'],seconds,1920)).save(target)
        if pr.stamp(a['path'])!=before:raise ValueError('取帧期间素材发生变化')
        c['image']={'path':str(target.resolve()),'sha256':pr.sha(target)}
    return s

def dependencies(spec):return [c['image']['path'] for c in images(spec) if c.get('image') and 'path' in c['image']]

class Renderer:
    def __new__(cls,spec):
        if isinstance(spec,dict) and spec.get('template')=='eq_adjust':
            from .eq_graphic import Renderer as EQRenderer
            return EQRenderer(spec)
        return super().__new__(cls)
    def __init__(self,spec):
        from .generated_graphics import typography
        self.s=validate(spec);self.dark=spec.get('theme','light')=='dark';self.bg=(16,23,34) if self.dark else (244,246,250)
        self.fg=(243,246,251) if self.dark else (30,40,56);self.muted=(158,175,196) if self.dark else (91,106,128)
        self.accent=tuple(bytes.fromhex(spec.get('accent','#5B8DEF')[1:]));self.layers=[];self.pictures={};self.typo=typography
        for c in images(spec):
            ref=c.get('image')
            if not ref or 'path' not in ref:continue
            if pr.sha(ref['path'])!=ref['sha256']:raise ValueError('组件图片已变化，请重新创建组件')
            with Image.open(ref['path']) as im:self.pictures[id(c)]=im.convert('RGBA')
        self.label(spec.get('heading',''),960,72,46,1650,self.fg,0)
        self.label(spec.get('note',spec.get('source_label','')),960,994,23,1720,self.muted,.1)
        if spec['template']!='report_focus':
            n=len(spec['columns']);cw=1680/n
            for i,c in enumerate(spec['columns']):
                x=120+cw*(i+.5);self.label(c['title'],x,176,40,cw-60,self.fg,.12*i)
                if spec['template']=='product_compare':
                    for j,r in enumerate(c['rows']):
                        y=660+j*100;self.label(r['label'],x,y,23,cw-70,self.muted,.45+j*.15)
                        self.label(r['value'],x,y+32,34,cw-70,self.accent,.5+j*.15)
                else:
                    for j,v in enumerate(c['nodes']):
                        nx=x+(-cw*.23 if j==2 else cw*.23 if j==3 else 0)
                        self.label(v,nx,337 if j==0 else 532 if j==1 else 804,29,cw*.42 if j>=2 else cw*.75,self.fg,.15+j*.18)

    def label(self,words,x,y,size,width,color,delay):
        if not words:return
        f,b=self.typo(words,size,width);im=Image.new('RGBA',(b[2]-b[0]+12,b[3]-b[1]+12))
        ImageDraw.Draw(im).text((6-b[0],6-b[1]),words,font=f,fill=(*color,255))
        self.layers.append((im,(round(x-im.width/2),round(y)),delay))

    def ease(self,t,delay=0,duration=.45):
        if self.s.get('animation')=='none':return 1
        v=min(1,max(0,(t-delay)/duration));return 1-(1-v)**3

    def frame(self,fi):
        fi=pr.integer(fi,0,self.s['frames']-1,'组件帧号');t=fi/30;im=Image.new('RGB',(1920,1080),self.bg);d=ImageDraw.Draw(im)
        if self.s['template']=='report_focus':
            source=self.pictures.get(id(self.s))
            if source:
                full=ImageOps.contain(source,(1560,750));fx,fy,fw,fh=self.s.get('focus',[0,0,1,1]);zoom=self.ease(t,.85,.6)
                # One source rectangle interpolated; text overlays stay fixed at output resolution.
                box=(source.width*fx*zoom,source.height*fy*zoom,source.width*(1-(1-fx-fw)*zoom),source.height*(1-(1-fy-fh)*zoom))
                crop=source.crop(tuple(round(v) for v in box));pic=ImageOps.contain(crop,(1560,750))
                xy=(round((1920-pic.width)/2),round(180+70*(1-self.ease(t))))
                im.paste(pic,xy,pic)
                if zoom==1:
                    overlay=Image.new('RGBA',im.size);draw=ImageDraw.Draw(overlay)
                    for j,(x,y,w,h) in enumerate(self.s['highlights']):
                        a=self.ease(t,1.5+j*.18,.4);x0=xy[0]+(x-fx)/fw*pic.width;y0=xy[1]+(y-fy)/fh*pic.height
                        if a:draw.rectangle((round(x0),round(y0),round(x0+w/fw*pic.width*a),round(y0+h/fh*pic.height)),fill=(255,215,50,75),outline=(238,188,25,230),width=3)
                    im=Image.alpha_composite(im.convert('RGBA'),overlay).convert('RGB')
        else:
            cw=1680/len(self.s['columns']);d=ImageDraw.Draw(im)
            for i,c in enumerate(self.s['columns']):
                x=120+cw*(i+.5)
                if self.s['template']=='product_compare':
                    source=self.pictures.get(id(c))
                    if source:
                        pic=ImageOps.contain(source,(int(cw-100),380));a=self.ease(t,.15*i)
                        pic=pic.copy();pic.putalpha(pic.getchannel('A').point(lambda v:round(v*a)))
                        im.paste(pic,(round(x-pic.width/2),round(250+(380-pic.height)/2)),pic)
                    for j in range(len(c['rows'])):d.line((round(x-cw*.34),648+j*100,round(x+cw*.34),648+j*100),fill=(65,79,99) if self.dark else (213,220,232),width=1)
                else:
                    for j in range(4):
                        nx=x+(-cw*.23 if j==2 else cw*.23 if j==3 else 0);y=322 if j==0 else 517 if j==1 else 789;ww=cw*.42 if j>=2 else cw*.67
                        d.rounded_rectangle((round(nx-ww/2),y,round(nx+ww/2),y+77),radius=18,fill=(28,39,56) if self.dark else (228,235,246))
                    for j,(ax,ay,bx,by) in enumerate([(x,401,x,512),(x,596,x-cw*.23,783),(x,596,x+cw*.23,783)]):
                        a=self.ease(t,.4+j*.18)
                        if a:
                            ex=ax+(bx-ax)*a;ey=ay+(by-ay)*a;d.line((round(ax),ay,round(ex),round(ey)),fill=self.accent,width=3)
                            pulse=((t-.4)*.65)%1;px=ax+(ex-ax)*pulse;py=ay+(ey-ay)*pulse;d.ellipse((px-4,py-4,px+4,py+4),fill=self.accent)
        for glyph,xy,delay in self.layers:
            a=self.ease(t,delay)
            if not a:continue
            layer=glyph.copy()
            if self.s.get('animation','reveal')=='reveal':
                layer=layer.crop((0,0,max(1,round(layer.width*a)),layer.height))
            elif a<1:layer.putalpha(layer.getchannel('A').point(lambda v:round(v*a)))
            im.paste(layer,xy,layer)
        return np.asarray(im)

def preview(args):
    import tempfile
    p=core.get_project(args['project_id'])
    with tempfile.TemporaryDirectory(prefix='yingxu_component_') as folder:
        spec=freeze(args['spec'],p,Path(folder));r=Renderer(spec)
        at=args.get('frame',min(spec['frames']-1,75));buf=io.BytesIO();Image.fromarray(r.frame(at)).resize((1280,720)).save(buf,format='PNG')
        return {'frame':{'type':'image','mimeType':'image/png','data':base64.b64encode(buf.getvalue()).decode()},'frame_number':at,'scope':'与最终渲染共用组件；此结果是一帧，不代表已检查完整动画'}

def create(args):
    import tempfile
    from .generated_graphics import text,VERSION
    name=text(args['name'],80)
    with core.TASK_LOCK,core.LOCK:
        pid=args['project_id'];core.ensure_idle(pid);p=core.get_project(pid)
        if p['revision']!=args['expected_revision']:raise ValueError('工程版本冲突，请重新读取')
        if p.get('production'):raise ValueError('先返回源时间线编辑，再创建示意素材')
        if args.get('dry_run'):
            with tempfile.TemporaryDirectory(prefix='yingxu_component_') as tmp:
                r=Renderer(freeze(args['spec'],p,Path(tmp)));r.frame(min(75,args['spec']['frames']-1))
            return {'can_apply':True,'dry_run':True,'revision':p['revision']}
        aid=core.uid();folder=core.project_dir(pid)/'graphics'/aid
        spec=freeze(args['spec'],p,folder);renderer=Renderer(spec);path=folder/'spec.json'
        core.write_json(path,spec);thumb=folder/'thumbnail.jpg';Image.fromarray(renderer.frame(min(75,spec['frames']-1))).resize((640,360)).save(thumb,quality=94)
        q=copy.deepcopy(p);q['assets'].append(dict(id=aid,name=name,kind='graphic',path=str(path),width=1920,height=1080,duration=spec['frames']/30,fps=30,fingerprint=core.fingerprint(path),thumbnail=str(thumb),description=NAMES[spec['template']]+' · '+spec.get('heading',name),tags=['示意'],generated_by='workbench',graphic_version=VERSION,graphic_spec=spec,excluded=False,log_profile='standard',lut='',authoring_spec=copy.deepcopy(args['spec'])))
        core.commit_change(p,q,'创建图形组件')
        return {'asset_id':aid,'revision':q['revision'],'thumbnail_url':f'/api/projects/{pid}/assets/{aid}/thumb','spec':args['spec'],'edit_workflow':'读取 authoring_spec 调整参数，创建新素材，再替换镜头；原组件和恢复版本保留。'}
