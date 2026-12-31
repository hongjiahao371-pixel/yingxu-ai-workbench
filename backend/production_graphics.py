"""Reviewed FHD graphics; frozen glyphs composed after stabilization."""
from pathlib import Path
from functools import lru_cache
import json,subprocess,concurrent.futures,sys,math
import numpy as np,cv2
from PIL import Image,ImageDraw,ImageFont,ImageFilter
from .production import caption_span
from .label_renderer import make_label,composite_at
cv2.setNumThreads(1)
FONT='C:/Windows/Fonts/HarmonyOS_Sans_SC_Bold.ttf';REG='C:/Windows/Fonts/HarmonyOS_Sans_SC_Regular.ttf'
@lru_cache(600)
def textim(text,size=44,color='#F7F8FC',glow=False,shadow=True,bold=True):
 S=4;m=18;latin=all(ord(c)<128 for c in text);face=('C:/Windows/Fonts/arialbd.ttf' if bold else 'C:/Windows/Fonts/arial.ttf') if latin else (FONT if bold else REG)
 f=ImageFont.truetype(face,round(size*S));box=f.getbbox(text);im=Image.new('RGBA',(box[2]-box[0]+2*m*S,box[3]-box[1]+2*m*S));xy=(m*S-box[0],m*S-box[1]);mask=Image.new('L',im.size);ImageDraw.Draw(mask).text(xy,text,font=f,fill=255)
 if shadow:
  sh=Image.new('RGBA',im.size,(4,10,24,0));sh.putalpha(mask.filter(ImageFilter.GaussianBlur(2.2*S)).point(lambda x:round(x*.85)));im.alpha_composite(sh)
 if glow:
  col=tuple(bytes.fromhex(color.lstrip('#')));g=Image.new('RGBA',im.size,col+(0,));g.putalpha(mask.filter(ImageFilter.GaussianBlur(4.5*S)).point(lambda x:round(x*.55)));im.alpha_composite(g)
 ImageDraw.Draw(im).text(xy,text,font=f,fill=color)
 return np.array(im.resize((round(im.width/S),round(im.height/S)),Image.Resampling.LANCZOS))
@lru_cache(500)
def subtitle(txt,size=42):
 from .caption_layout import lines
 rows=lines(txt,size)
 if len(rows)>2:raise ValueError('字幕超过两行安全宽度，请用 captions_refine 按字音拆分，未输出裁字画面')
 S=2;f=ImageFont.truetype(FONT,size*S);boxes=[f.getbbox(row) for row in rows];step=round(size*S*1.35)
 width=max(b[2]-b[0] for b in boxes)+40*S;height=max(b[3]-b[1] for b in boxes)+(len(rows)-1)*step+24*S
 im=Image.new('RGBA',(width,height));draw=ImageDraw.Draw(im)
 for i,(row,box) in enumerate(zip(rows,boxes)):
  draw.text(((width-(box[2]-box[0]))/2-box[0],12*S+i*step-box[1]),row,font=f,fill='white',stroke_width=2*S,stroke_fill=(8,12,18,240))
 return np.array(im.resize((im.width//S,im.height//S),Image.Resampling.LANCZOS))
def blend(frame,im,cx,y,alpha=1,reveal=1):
 if alpha<=0:return
 x=round(cx-im.shape[1]/2);y=round(y);h,w=im.shape[:2];w=min(w,math.ceil(w*reveal));x0=max(0,x);y0=max(0,y);x1=min(1920,x+w);y1=min(1080,y+h)
 if x1<=x0 or y1<=y0:return
 a=im[y0-y:y1-y,x0-x:x1-x];mask=a[:,:,3:4].astype(np.float32)*(alpha/255);frame[y0:y1,x0:x1]=(a[:,:,:3]*mask+frame[y0:y1,x0:x1]*(1-mask)).astype(np.uint8)
def ease(x):x=min(1,max(0,x));return x*x*(3-2*x)
def prepare(s,captions,suppression=(),label_style=None,caption_size=42,caption_style=None):
 layers=[];n=(s['end_frame']-s['start_frame'])/30
 if s.get('label'):
  l=s['label'];light=l['on_light'];c='#263443' if light else '#F7F8FC';b='#315DAB' if light else '#91AEF5'
  layers=[(textim(l['primary'],46,c,shadow=not light),l['x'],l['y']-18,.12,n,l['style']),(textim(l['secondary'],40,b,True,not light),l['x'],l['y']+45,.28,n,l['style'])]
 if s['kind'] in ['listening','test_intro']:
  light=s['group']=='outdoor';c='#263443' if light else '#F7F8FC';blue='#315DAB' if light else '#91AEF5'
  hx,hy=(420,660) if s['group']=='outdoor' else (960,60)
  if s['kind']=='listening':
   title='LolliClip SE' if s['group']=='dolby' else s['product'];sub=s['title'];small='四款录音统一提升 36 dB' if s['group']=='leak' else ('接听端原始录音' if s['group']=='call' else ('等响度试听 · 保留音乐与环境声比例' if s['group']=='outdoor' else '仿真耳原始录音 · 建议佩戴耳机'))
   if s['group']=='recording':small='原始录音 · 建议佩戴耳机'
   small_c='#F7F8FC' if s['group']=='call' else '#263443'
   note_x=960 if s['group']=='call' else 440
   layers=[(textim(title,48,c,shadow=not light),hx,hy,0,n,'fade'),(textim(sub,32,blue,True,not light),hx,hy+68,.04,n,'fade'),(textim(small,25,small_c,shadow=s['group']=='call',bold=False),note_x,900,0,n,'fade')]
  else:
   hx,hy=(420,660) if s['group']=='outdoor' else (960,60)
   title='嘈杂环境试听' if s['group']=='outdoor' else s['title']
   layers=[(textim(title,48,c,shadow=not light),hx,hy,0,n,'fade'),(textim('每款 10 秒 · 保留原始录音差异',32,blue,True,not light),hx,hy+68,.12,n,'fade')]
 caps=[];fixed=None
 if (caption_style or {}).get('fixed_baseline'):
  from .caption_fixed import Settings,layer
  fixed=Settings.from_project(dict(caption_style=caption_style,caption_size=caption_size))
 for c in captions:
  lo,hi=caption_span(c)
  spans=[(lo,hi)]
  for a,b in suppression:
   a,b=caption_span({'start':a,'end':b});spans=[part for x,y in spans for part in ((x,min(y,a)),(max(x,b),y)) if part[0]<part[1]]
  for lo,hi in spans:
   if lo<s['end_frame'] and hi>s['start_frame']:
    if fixed:
     part=layer(c['text'],fixed)
     if not part:continue
     plate,y=part;glyph=np.asarray(plate)
    else:
     glyph=subtitle(c['text']) if caption_size==42 else subtitle(c['text'],caption_size)
     y=1000-glyph.shape[0]
    caps.append((lo,hi,glyph,y))
 typed=[]
 if 'editorial_labels' in s and label_style:
  labels=s['editorial_labels']
  if not labels and s.get('editorial_title'):labels=[{'primary':s['editorial_title'],'x':.5,'y':.10,'max_width':.85}]
  for l in labels:
   from .editorial import layers_for_label
   glyph=layers_for_label({'width':1920,'height':1080},l,label_style)
   typed.append((l.get('start',0),l.get('end',n),glyph))
 return layers,caps,typed,label_style
def frame(s,layout,cap,fi,total_scenes):
 ok,im=cap.read()
 if not ok:raise RuntimeError(f'缺帧 {s["index"]} {fi}')
 im=cv2.cvtColor(im,cv2.COLOR_BGR2RGB);t=fi/30;global_frame=s['start_frame']+fi;layers,caps,typed,style=layout
 if s.get('redactions'):
  from .production_privacy import apply
  im=apply(im,s['redactions'],fi)
 if typed:
  image=Image.fromarray(im)
  for lo,hi,glyph in typed:image=composite_at(glyph,t-lo,hi-lo,background=image,style=style)
  # The label compositor returns RGBA even with an RGB background. Subsequent
  # subtitles and the encoder operate on three-channel RGB frames.
  im=np.array(image.convert('RGB'))
 for glyph,cx,y,lo,hi,mode in layers:
  a=ease((t-lo)/.24)*ease((hi-t)/.18)
  blend(im,glyph,cx,y,a,ease((t-lo)/.28) if mode=='reveal' else 1)
 for lo,hi,glyph,y in caps:
  if lo<=global_frame<hi:blend(im,glyph,960,y)
 if s['kind']=='listening':
  n=s['end_frame']-s['start_frame'];cv2.line(im,(120,1024),(1800,1024),(130,139,151),2,cv2.LINE_AA);cv2.line(im,(120,1024),(round(120+1680*(fi+1)/n),1024),(87,137,231),3,cv2.LINE_AA)
 # Form the fractional factor before multiplying uint8 pixels. Multiplying
 # by the integer numerator first wraps bright channels modulo 256.
 if s['index']==0 and fi<6:im=(im*((fi+1)/6)).astype(np.uint8)
 if s['index']==total_scenes-1:
  left=s['end_frame']-s['start_frame']-fi
  if left<16:im=(im*(left/16)).astype(np.uint8)
 return im
