"""Native card art and relative transform keyframes. No media file or external URL."""
from __future__ import annotations
from functools import lru_cache
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageColor, ImageFilter


def card(w,h,parts):
    return dict(width=w,height=h,parts=parts)


def rect(name,x,y,w,h,color,radius,opacity=1):
    return dict(kind='rect',name=name,x=x,y=y,w=w,h=h,color=color,radius=radius,opacity=opacity)


def text(name,x,y,value,size,color,font='bold',align='left'):
    return dict(kind='text',name=name,x=x,y=y,text=value,size=size,color=color,font=font,align=align)


def tip():
    return card(1460,764,[
        dict(rect('卡片底色',52,46,1356,653,'#F5FBFF',97,250/255),shadow=True),
        dict(kind='clock',name='时钟',x=134,y=119,w=120,h=120,color='#12615C'),
        text('通知',291,173,'定时通知',90,'#1D3545'),
        text('说明',1304,177,'推送设想',72,'#607586',align='right')
    ])


def detail():
    return card(1460,764,[
        text('标题',126,371,'猫咪饮水日报',158,'#102732','heavy'),
        text('指标一',138,553,'喝水次数',96,'#195B62'),
        rect('分隔点',585,551,25,25,'#39B7AE',12),
        text('指标二',686,553,'每次时长',96,'#195B62')
    ])


def report():
    dark,teal='#102934','#1B6665'
    return card(1760,1080,[
        rect('背景',0,0,1760,1080,'#F9FDFD',100,247/255),
        text('标题',110,163,'饮水日报',129,dark,'yahei'),
        text('日期',1640,169,'12 月 17 日',79,teal,'yahei','right'),
        rect('分割线',110,298,1530,5,'#CBDEDC',0),
        text('指标一',115,448,'喝水次数',89,teal,'yahei'),
        text('指标二',778,448,'预估饮水量',89,teal,'yahei'),
        text('次数',105,645,'8',233,dark,'number'),
        text('次数单位',286,695,'次',87,dark,'yahei'),
        text('估算值',762,645,'214.4',221,dark,'number'),
        text('估算单位',1344,699,'mL',89,dark,'number'),
        rect('页脚底色',92,850,1576,152,'#DEF2ED',40),
        text('页脚文字',145,916,'最近一次喝水',76,teal,'yahei'),
        text('最近时间',1603,915,'17:40:50',91,teal,'number','right')
    ])


def upgrade_cards(info,files):
    """Migrate the three 0.51 card plates without changing the clip IDs or edit."""
    panels={'tip':tip,'tip2':detail,'daily':report}
    for row in info['items']:
        key=row.get('source')
        if row['kind']!='overlay' or key not in panels:
            continue
        motion=row.get('track',[])
        if not motion:
            raise ValueError('迁移旧卡片需要原始运动轨迹')
        y=motion[-1][1]
        row.update(source='',panel=panels[key](),y=y,track=[],keyframes=[
            [0,0,motion[0][1]-y,1,0,1,'out'],[12,0,0,1,0,1,'linear']])
    used={i.get('source') for i in info['items']}
    for key in panels.keys()-used:
        info['media'].pop(key,None)
        files.pop(key,None)
    return info


@lru_cache(maxsize=64)
def _font(face,size):
    user=Path.home()/'AppData/Local/Microsoft/Windows/Fonts'
    windows=Path('C:/Windows/Fonts')
    fonts={'heavy':user/'SourceHanSansCN-Heavy.otf','bold':user/'SourceHanSansCN-Bold.otf',
           'number':windows/'arialbd.ttf','yahei':windows/'msyhbd.ttc'}
    for path in (fonts[face],windows/'msyhbd.ttc','/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc','DejaVuSans-Bold.ttf'):
        try:return ImageFont.truetype(str(path),size)
        except OSError:pass
    return ImageFont.load_default()


def draw_panel(panel):
    im=Image.new('RGBA',(panel['width'],panel['height']))
    d=ImageDraw.Draw(im)
    for part in panel['parts']:
        x,y,color=part['x'],part['y'],part['color']
        if part['kind']=='text':
            d.text((x,y),part['text'],fill=color,font=_font(part['font'],part['size']),
                   anchor='rm' if part['align']=='right' else 'lm')
            continue
        w,h=part['w'],part['h']
        box=(x,y,x+w-1,y+h-1)
        if part['kind']=='rect':
            r=part['radius']
            shadow=part.get('shadow',False)
            if shadow:
                sh=Image.new('RGBA',im.size)
                ImageDraw.Draw(sh).rounded_rectangle((x,y+30,x+w-1,y+h+29),r,(10,19,31,115))
                im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(25)))
            rgba=(*ImageColor.getrgb(color),round(255*part['opacity']))
            if part['opacity']<1 and im.getbbox() is not None:
                tile=Image.new('RGBA',im.size)
                ImageDraw.Draw(tile).rounded_rectangle(box,r,fill=rgba)
                im.alpha_composite(tile)
            else:
                d.rounded_rectangle(box,r,fill=rgba)
        else:
            d.ellipse(box,color)
            s=max(1,round(min(w,h)*.058))
            d.ellipse((x+.2*w,y+.2*h,x+.8*w,y+.8*h),outline='white',width=s)
            d.line([(x+w*.5,y+h*.29),(x+w*.5,y+h*.51),(x+w*.64,y+h*.59)],fill='white',width=s)
    return im


def sample(keys,t):
    """[frame, dx, dy, scale, clockwise degrees, alpha, easing to next]."""
    if not keys:return (0,0,1,0,1)
    if t<=keys[0][0]:return keys[0][1:6]
    if t>=keys[-1][0]:return keys[-1][1:6]
    from bisect import bisect_right
    j=bisect_right(keys,t,key=lambda key:key[0])
    a,b=keys[j-1],keys[j]
    u=(t-a[0])/(b[0]-a[0])
    if a[6]=='out':u=1-(1-u)**3
    elif a[6]=='smooth':u=u*u*(3-2*u)
    elif a[6]=='hold':u=0
    return [a[i]+u*(b[i]-a[i]) for i in range(1,6)]


def shift_keys(row,delta):
    # Retain out-of-range neighbours so splitting inside a curve is exact.
    if delta and row.get('keyframes'):
        row['keyframes']=[[key[0]-delta,*key[1:]] for key in row['keyframes']]
