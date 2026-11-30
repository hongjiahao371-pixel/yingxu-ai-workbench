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


def readability(captions):
    """Editorial review hints; fitting on screen does not imply readable pacing."""
    return [{'kind':'caption_length_candidate','caption_index':i,'start':c['start'],'end':c['end'],'text':c['text'],
             'characters':sum(ch.isalnum() for ch in c['text']),
             'note':'单条超过24个文字/数字字符，可能堆叠多句话。结合实际字音和语义检查断句；长型号也可能合理，不按字符平均分配时间。'}
            for i,c in enumerate(captions) if sum(ch.isalnum() for ch in c['text'])>24]
