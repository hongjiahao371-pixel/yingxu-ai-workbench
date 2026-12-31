// Cover sizes and drafts deliberately have no dependency on project.width / height.
export const SIZES = {'3:4':[1080,1440], '4:3':[1440,1080], '16:9':[1920,1080]};
export const COLORS = ['#92f5d2','#d6ff57','#ffdc56','#80baff','#ffffff'];
export const CENTER = {x:0.5, y:0.5, zoom:1};
export const clamp = (n,min,max) => Math.min(max,Math.max(min,n));
const validRatio = v => Object.hasOwn(SIZES,v);

export function mediaSources(project){
  const renders = [...(project.exports || [])].reverse().map(e=>({
    id:'export:'+e.id, url:'/api/projects/'+project.id+'/exports/'+e.id, video:true,
    label:[e.kind,'r'+e.revision,e.name].filter(Boolean).join(' · '),
    stale:e.revision!==project.revision, full:['完整成片','导入成片'].includes(e.kind), fps:project.fps
  }));
  const assets = (project.assets || []).filter(a=>['video','image','graphic'].includes(a.kind) && a.media_url)
    .map(a=>({id:'asset:'+a.id, url:a.media_url, video:a.kind==='video', label:a.name, fps:a.fps}));
  const rank=e=>(e.stale?2:0)+(e.full?0:1);
  return [...renders.sort((a,b)=>rank(a)-rank(b)),...assets];
}

export function readDrafts(raw){
  const ratio=validRatio(raw?.ratio)?raw.ratio:'3:4';
  const items={};
  for(const key of Object.keys(SIZES)){
    const input=raw?.items?.[key];
    if(!input || typeof input!=='object') continue;
    const number=(prop,lo,hi,init)=>Number.isFinite(input[prop]) ? clamp(input[prop],lo,hi) : init;
    items[key]={
      source:typeof input.source==='string'?input.source:'',
      frame:Math.floor(number('frame',0,100000000,0)),
      zoom:number('zoom',1,4,1), x:number('x',0,1,.5), y:number('y',0,1,.5),
      title:typeof input.title==='string'?input.title:'',
      emphasis:typeof input.emphasis==='string'?input.emphasis:'',
      color:/^#[\da-f]{6}$/i.test(input.color)?input.color:COLORS[0],
      position:['top','middle','bottom'].includes(input.position)?input.position:'bottom',
      align:['left','center','right'].includes(input.align)?input.align:'center',
      scale:number('scale',60,150,100)
    };
  }
  if(!items[ratio]) items[ratio]={...CENTER,source:'',frame:0,title:'',emphasis:'',color:COLORS[0],position:'bottom',align:'center',scale:100};
  return {ratio,items};
}

export function updateDraft(book,changes,ratio=book.ratio){
  if(!validRatio(ratio)) return book;
  // Only the first visit inherits the current picture and typography.
  const item={...(book.items[ratio] || book.items[book.ratio]),...changes};
  return {ratio,items:{...book.items,[ratio]:item}};
}

export function cropRect(width,height,w,h,draft){
  const scale=Math.max(w/width,h/height)*draft.zoom;
  const sw=Math.min(width,w/scale), sh=Math.min(height,h/scale);
  return {sw,sh,sx:(width-sw)*draft.x,sy:(height-sh)*draft.y};
}

export function pan(start,rect,source,dx,dy){
  const axis=(v,delta,shown,full)=>full-shown<.001 ? v : clamp(v-delta*shown/(full-shown),0,1);
  return {x:axis(start.x,dx,rect.sw,source.width),y:axis(start.y,dy,rect.sh,source.height)};
}

// One pass per font candidate. Keep the emphasis attached to the underlying
// characters, including when a word crosses an automatic wrap.
function words(draft){
  const keyword=draft.emphasis.trim();
  const segmenter=globalThis.Intl?.Segmenter && new Intl.Segmenter('zh',{granularity:'grapheme'});
  return draft.title.split(/\r?\n/).map(line=>{
    const text=line.trim();
    const glyphs=segmenter ? Array.from(segmenter.segment(text),s=>s.segment) : [...text];
    let offset=0,end=0;
    return glyphs.map(c=>{
      if(keyword && text.startsWith(keyword,offset)) end=offset+keyword.length;
      const marked=offset<end;
      offset+=c.length;
      return {c,marked};
    });
  }).filter(l=>l.length);
}
// Balance automatic lines inside each explicit line. Prefer a short first
// line to stranding punctuation or splitting a highlighted phrase.
function balance(section,size,maxWidth,measure){
  const glyphs=section.map(g=>({...g,advance:measure(g.c,size)}));
  const best=[{lines:0,cost:0}];
  for(let end=1;end<=glyphs.length;end++){
    let width=0;
    for(let i=end-1;i>=0;i--){
      width+=glyphs[i].advance;
      if(width>maxWidth && end-i>1) break;
      const lines=best[i].lines+1;
      if(best[end]?.lines<lines) continue;
      const prev=glyphs[i-1], first=glyphs[i];
      let cost=best[i].cost+(1-width/maxWidth)**2;
      if(prev){
        if(/[，。、？！：；…）】！?!.:;,]/.test(first.c) || /[（【《]/.test(prev.c)) cost+=20;
        if(prev.marked && first.marked) cost+=.16;
        if(/[A-Za-z0-9]/.test(prev.c) && /[A-Za-z0-9]/.test(first.c)) cost+=3;
      }
      if(!best[end] || best[end].lines>lines || best[end].cost>cost) best[end]={i,width,lines,cost};
    }
  }
  const rows=[];
  for(let end=glyphs.length;end;){
    const {i,width}=best[end];
    rows.unshift({width,glyphs:glyphs.slice(i,end)});
    end=i;
  }
  return rows;
}

export function fitTitle(draft,w,h,measure){
  const sections=words(draft);
  if(!sections.length) return null;
  const maxWidth=.86*w, maxHeight=.43*h;
  const ideal=Math.round(Math.min(w*.134,h*.149)*draft.scale/100);
  const wrap=size=>{
    const rows=sections.flatMap(section=>balance(section,size,maxWidth,measure));
    return {rows,size,height:rows.length*size*1.16};
  };
  let lo=1, hi=ideal, result;
  while(lo<=hi){
    const size=Math.floor((lo+hi)/2), test=wrap(size);
    if(test.height>maxHeight){hi=size-1;continue;}
    result=test;lo=size+1;
  }
  return {...(result || wrap(1)),ideal};
}

export function paintCover(canvas,frame,draft){
  const {width:w,height:h}=canvas;
  const ctx=canvas.getContext('2d',{alpha:false});
  const crop=cropRect(frame.width,frame.height,w,h,draft);
  ctx.fillStyle='#0c1016';
  ctx.fillRect(0,0,w,h);
  ctx.imageSmoothingEnabled=true;
  ctx.imageSmoothingQuality='high';
  ctx.drawImage(frame.node,crop.sx,crop.sy,crop.sw,crop.sh,0,0,w,h);
  const font=s=>'900 '+s+'px "Microsoft YaHei","PingFang SC",sans-serif';
  let fontSize;
  const title=fitTitle(draft,w,h,(c,size)=>{
    if(fontSize!==size){fontSize=size;ctx.font=font(size);}
    return ctx.measureText(c).width;
  });
  if(!title) return null;
  const {rows,size,height}=title;
  const top=draft.position==='top' ? .086*h : draft.position==='middle' ? (h-height)*.5 : .9*h-height;
  const grad=ctx.createLinearGradient(0,top-h*.15,0,top+height+h*.15);
  grad.addColorStop(0,'rgba(0,0,0,0)');
  grad.addColorStop(.35,'rgba(0,0,0,.35)');
  grad.addColorStop(.65,'rgba(0,0,0,.35)');
  grad.addColorStop(1,'rgba(0,0,0,0)');
  ctx.fillStyle=grad;
  ctx.fillRect(0,0,w,h);
  ctx.font=font(size);
  ctx.textBaseline='middle';
  ctx.lineJoin='round';
  // Stroke every glyph before drawing the fill to avoid masking adjacent letters.
  for(const outline of [true,false]){
    ctx.lineWidth=size*(outline ? .077 : .018);
    for(const [i,row] of rows.entries()){
      let x=draft.align==='left'?w*.07:draft.align==='right'?w*.93-row.width:(w-row.width)*.5;
      const y=top+(i+.5)*size*1.16;
      for(const g of row.glyphs){
        ctx.fillStyle=g.marked?draft.color:'#ffffff';
        ctx.strokeStyle=outline?'#10151c':ctx.fillStyle;
        ctx.strokeText(g.c,x,y);
        if(!outline) ctx.fillText(g.c,x,y);
        x+=g.advance;
      }
    }
  }
  return {size,small:size<w/23,shrunk:size<title.ideal};
}
