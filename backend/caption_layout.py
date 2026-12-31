"""Measured subtitle layout shared by rendering and preflight."""
from functools import lru_cache
import re
from PIL import ImageFont

FONT='C:/Windows/Fonts/HarmonyOS_Sans_SC_Bold.ttf'
WIDTH=1660


def style_issues(style):
    """Use the same check in the project editor, timeline and finishing plan."""
    errors=[]
    def error(message):
        errors.append({'severity':'error','code':'caption_style','text':message})
    if not isinstance(style,dict):
        error('字幕样式 caption_style 必须是对象')
        return errors
    if style.get('preset','classic') not in ('classic','card','highlight','clean'):
        error('字幕预设仅支持 classic、card、highlight 或 clean')
    if style.get('position','bottom') not in ('bottom','lower_third','center','top'):
        error('字幕位置仅支持 bottom、lower_third、center 或 top')
    for key,lo,hi,label in [('y',0.05,0.95,'字幕自定义 y 比例'),('bg_opacity',0,1,'字幕背景透明度'),('font_size',18,120,'字幕字号')]:
        if key in style and (type(style[key]) not in (int,float) or not lo<=style[key]<=hi):
            error(f'{label}需在 {lo} 到 {hi} 之间')
    if 'color' in style and (not isinstance(style['color'],str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',style['color'])):
        error('字幕颜色需为 #RRGGBB')
    if type(style.get('fixed_baseline',False)) is not bool:
        error('固定字幕基线开关必须是布尔值')
    if style.get('fixed_baseline') and style.get('font','bold') not in ('bold','regular','serif'):
        error('固定字幕字体仅支持 bold、regular 或 serif')
    words=style.get('highlight_words',[])
    if not isinstance(words,list) or len(words)>64 or any(
        not isinstance(word,str) or not word.strip() or len(word)>64 or len(word.splitlines())!=1
        for word in words
    ):
        error('字幕重点词需为不超过 64 项的列表，每项为 1 至 64 字的非空单行文字')
    return errors


def fixed(project):
    style=project.get('caption_style')
    return isinstance(style,dict) and style.get('fixed_baseline') is True


def project_issues(project,captions):
    """Caption corrections must measure the same layout as the chosen renderer."""
    p=(project.get('production') or {}).get('plan') or project
    if fixed(p):
        from .caption_fixed import check
        return check(p,captions)
    return issues(captions,(project.get('production') or {}).get('plan',{}).get('caption_size',48))

@lru_cache(20)
def font(size):
    return ImageFont.truetype(FONT,round(size*2))

@lru_cache(2000)
def lines(text,size=48):
    f=font(size);result=[]
    for paragraph in text.splitlines() or ['']:
        current=''
        for char in paragraph:
            if current and f.getlength(current+char)>WIDTH*2:
                result.append(current.rstrip());current=char.lstrip()
            else:current+=char
        if current:result.append(current.rstrip())
    return result or ['']

def issues(captions,size=48):
    return [{'severity':'error','code':'caption_overflow','index':i,
             'text':f'字幕 {i} 超过两行安全宽度，请按字音拆分后再导出。'}
            for i,c in enumerate(captions) if len(lines(c['text'],size))>2]


def readability(captions):
    """Editorial review hints; fitting on screen does not imply readable pacing."""
    return [{'kind':'caption_length_candidate','caption_index':i,'start':c['start'],'end':c['end'],'text':c['text'],
             'characters':sum(ch.isalnum() for ch in c['text']),
             'note':'单条超过24个文字/数字字符，可能堆叠多句话。结合实际字音和语义检查断句；长型号也可能合理，不按字符平均分配时间。'}
            for i,c in enumerate(captions) if sum(ch.isalnum() for ch in c['text'])>24]
