"""Measured subtitle layout shared by rendering and preflight."""
from functools import lru_cache
from PIL import ImageFont

FONT='C:/Windows/Fonts/HarmonyOS_Sans_SC_Bold.ttf'
WIDTH=1660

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
