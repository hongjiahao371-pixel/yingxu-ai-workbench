"""A seek-safe EQ explanation, explicitly not a measured device response or app UI."""
import math
import numpy as np
from PIL import Image,ImageDraw
from . import production as pr

NOTICE='EQ 调节示意 · 非 APP 实录 / 非实测频响'

def validate(s):
    from .generated_graphics import text
    if set(s)-{'template','frames','theme','animation','accent','heading','product'} or s.get('template')!='eq_adjust':raise ValueError('EQ 示意字段无效')
    pr.integer(s.get('frames'),60,1800,'组件帧数')
    if s.get('theme','light') not in ('light','dark') or s.get('animation','reveal') not in ('reveal','fade','none'):raise ValueError('EQ 示意风格无效')
    import re
    if not re.fullmatch('#[0-9A-Fa-f]{6}',s.get('accent','#5B8DEF')):raise ValueError('强调色须为十六进制颜色')
    text(s.get('heading','自定义 EQ'),26);text(s.get('product','均衡器'),28)
    return s

class Renderer:
    def __init__(self,s):
        from .generated_graphics import typography
        self.s=validate(s);self.layers=[];self.typo=typography
        self.dark=s.get('theme','light')=='dark';self.bg=(19,26,38) if self.dark else (244,246,250)
        self.fg=(241,244,250) if self.dark else (35,43,57);self.muted=(161,178,199) if self.dark else (93,109,129)
        self.accent=tuple(bytes.fromhex(s.get('accent','#5B8DEF')[1:]));self.grid=(45,58,77) if self.dark else (217,224,234)
        self.label(s.get('heading','自定义 EQ'),150,120,62,self.fg)
        self.label('按偏好调整低频、中频与高频',150,212,30,self.muted)
        self.label(s.get('product','均衡器'),1770,151,34,self.fg,anchor='right')
        self.label('相对增益',150,330,24,self.muted)
        for x,word in [(280,'低频'),(690,'中频'),(1100,'高频')]:self.label(word,x,784,27,self.muted,anchor='center')
        self.label('调整示意',1560,332,28,self.muted,anchor='center')
        for x,word in [(1420,'低'),(1560,'中'),(1700,'高')]:self.label(word,x,784,27,self.muted,anchor='center')
        # This disclosure is mandatory and visible from the first frame.
        self.label(NOTICE,150,882,25,self.muted)
        self.static=Image.new('RGB',(1920,1080),self.bg);d=ImageDraw.Draw(self.static)
        d.line((150,280,1770,280),fill=self.grid,width=2)
        for y in (405,480,555,630,705):d.line((150,y,1230,y),fill=self.grid,width=1)
        for x in (150,330,510,690,870,1050,1230):d.line((x,395,x,725),fill=self.grid,width=1)
        # Dashed neutral line, kept distinct from the changing illustrative curve.
        for x in range(150,1230,20):d.line((x,555,min(x+10,1230),555),fill=self.muted,width=2)
        for x in (1420,1560,1700):
            d.rounded_rectangle((x-4,410,x+4,710),radius=4,fill=self.grid)
            d.line((x-16,555,x+16,555),fill=self.muted,width=2)
        for glyph,xy in self.layers:self.static.paste(glyph,xy,glyph)

    def label(self,text,x,y,size,color,anchor='left'):
        f,b=self.typo(text,size,1600);im=Image.new('RGBA',(b[2]-b[0]+12,b[3]-b[1]+12))
        ImageDraw.Draw(im).text((6-b[0],6-b[1]),text,font=f,fill=(*color,255))
        self.layers.append((im,(int(x-im.width/2 if anchor=='center' else x-im.width if anchor=='right' else x),y)))

    def frame(self,fi):
        pr.integer(fi,0,self.s['frames']-1,'组件帧号');t=fi/30
        v=1 if self.s.get('animation')=='none' else max(0,min(1,(t-.15)/.85));v=v*v*(3-2*v)
        im=self.static.copy();d=ImageDraw.Draw(im)
        points=[]
        for x in range(150,1231,3):
            u=(x-150)/1080;gain=100*math.exp(-((u-.12)/.19)**2)-55*math.exp(-((u-.51)/.15)**2)+65*math.exp(-((u-.91)/.19)**2)
            points.append((x,555-gain*v))
        overlay=Image.new('RGBA',im.size);od=ImageDraw.Draw(overlay)
        od.polygon([(150,555),*points,(1230,555)],fill=(*self.accent,19))
        im=Image.alpha_composite(im.convert('RGBA'),overlay).convert('RGB');d=ImageDraw.Draw(im)
        d.line(points,fill=self.accent,width=5,joint='curve')
        for x,offset in [(1420,-100),(1560,55),(1700,-65)]:
            y=555+offset*v
            d.line((x,555,x,y),fill=self.accent,width=8)
            d.rounded_rectangle((x-27,y-12,x+27,y+12),radius=8,fill=self.bg,outline=self.accent,width=4)
        return np.asarray(im)
