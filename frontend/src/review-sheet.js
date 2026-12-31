import {clockTime,offsets} from './picture-check-utils.js';

const esc=s=>String(s??'').replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
const pct=x=>Number((100*x).toFixed(4))+'%';
const onlyRepair=rows=>rows.filter(r=>r.status==='repair').sort((a,b)=>a.at-b.at);

export function shotTimes(row,fps,duration,variable){
  const t=Math.max(0,Math.min(row.at,duration-.001));
  const safe=x=>Math.max(0,Math.min(duration-.001,x+.1/fps));
  // A zoom discontinuity depends on exactly two neighboring frames.
  if(!variable&&!row.manual&&row.id.startsWith('stutter|')&&t>.9/fps&&row.end-t<1.2/fps){
    return [[safe(t-1/fps),'前一帧'],[safe(t),'变化帧']];
  }
  return [[safe(t),'批注位置']];
}

function preview(data,label,rect){
  if(!/^data:image\/jpeg;base64,[a-zA-Z0-9+/=]+$/.test(data))throw Error('未能读取画面');
  let box='';
  if(rect&&rect.length===4&&rect.every(x=>Number.isFinite(x)&&x>=0&&x<=1)){
    const [x,y,w,h]=rect.map(pct);
    box='<i style="left:'+x+';top:'+y+';width:'+w+';height:'+h+'"></i>';
  }
  return '<figure><img alt="'+esc(label)+'" src="'+data+'">'+box+'<figcaption>'+esc(label)+'</figcaption></figure>';
}

export function sheetHtml(rows,meta,images){
  const repairs=onlyRepair(rows), offset=offsets(meta);
  if(!repairs.length||images.length!==repairs.length)throw Error('返修画面不完整，请重试。');
  const title=esc(meta.name);
  const cards=repairs.map((r,i)=>{
    const views=images[i].map(([src,label])=>preview(src,label,r.rect)).join('');
    const index=String(i+1).padStart(2,'0');
    const time=clockTime(r.at+offset)+(r.end-r.at>1.5/meta.fps?' – '+clockTime(r.end+offset):'');
    return '<article><div class="heading"><b>'+index+'　'+esc(r.category)+'</b><time>'+time+
      '</time><small>'+(r.manual?'手动批注':'画面体检')+'</small></div><p>'+esc(r.text)+'</p><div class="pictures">'+views+'</div></article>';
  }).join('');
  return '<!doctype html><html lang="zh-CN"><meta charset="UTF-8">'+
  '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'">'+
  '<meta name="viewport" content="width=device-width,initial-scale=1"><title>映序返修 · '+title+'</title>'+
  '<style>*{box-sizing:border-box}body{max-width:1080px;margin:0 auto;padding:30px 24px 60px;background:#101417;color:#eef2f5;font:16px/1.65 "Microsoft YaHei",system-ui,sans-serif}'+
  'header,.heading,.pictures{display:flex;gap:14px;align-items:center}.heading,header{flex-wrap:wrap}header{justify-content:space-between;color:#bfe88b;border-bottom:1px solid #3b454b;padding-bottom:16px}h1{font-size:clamp(20px,3vw,30px);margin:22px 0 2px;overflow-wrap:anywhere}small,footer{font-size:13px;color:#abb8bf}.heading small{margin-left:auto}'+
  'article{margin:22px 0;background:#1a2025;border:1px solid #303a40;border-radius:16px;padding:20px;break-inside:avoid}b{color:#c9ef93}time{font:15px Consolas,monospace}p{margin:12px 0 16px;white-space:pre-wrap;overflow-wrap:anywhere}'+
  'figure{flex:1;min-width:0;position:relative;margin:0}img{width:100%;height:auto;display:block;border-radius:6px}i{position:absolute;border:3px solid #ffb252;box-shadow:0 0 0 1px #3423137d,inset 0 0 0 1px #30211588;border-radius:3px}figcaption{position:absolute;left:10px;top:9px;background:#0d1219db;color:white;font-size:12px;padding:3px 9px;border-radius:4px}.pictures figure:only-child{max-width:840px;margin:auto}.pictures figure:only-child figcaption{display:none}'+
  '@media(max-width:640px){.pictures{display:grid;gap:6px}body{padding:16px}article{padding:13px}.heading{gap:8px}}@media print{body,article,b,header,small,footer{color:#111;background:#fff}article{page-break-inside:avoid}body{padding:0}}'+
  '</style><main><header><strong>映序　/　返修清单</strong><span>'+repairs.length+' 处需修</span></header><h1>'+title+'</h1><small>'+
  (meta.source==='export'?(meta.stale?'旧版':'')+'导出时间线':'素材文件时间')+'　·　'+Number(meta.fps.toFixed(3))+' fps　·　'+meta.width+' × '+meta.height+
  '</small>'+cards+'<footer>仅含标记为「需修」的位置。橙色框表示批注区域，原视频不含此框。导出前请核对当前版本。</footer></main></html>';
}

function waitFrame(v,signal,time){
  return new Promise((resolve,reject)=>{
    const cleanup=()=>{
      clearTimeout(timer);
      for(const name of ['seeked','loadeddata','canplay'])v.removeEventListener(name,ready);
      signal.removeEventListener('abort',cancel);
      v.removeEventListener('error',fail);
    };
    const fail=()=>{cleanup();reject(Error('取帧失败，请使用浏览器可播放的本地视频重试。'))};
    const cancel=()=>{cleanup();reject(new DOMException('已取消','AbortError'))};
    const ready=()=>{
      if(v.seeking||v.readyState<2||(time!==null&&Math.abs(v.currentTime-time)>.05))return;
      cleanup();resolve();
    };
    const timer=setTimeout(fail,15000);
    if(signal.aborted)return cancel();
    if(v.error)return fail();
    signal.addEventListener('abort',cancel);
    for(const name of ['seeked','loadeddata','canplay'])v.addEventListener(name,ready);
    v.addEventListener('error',fail);
    if(time!==null)v.currentTime=time;
    ready();
  });
}

export async function exportSheet(url,rows,meta,signal,onProgress){
  const repairs=onlyRepair(rows);
  if(!repairs.length)throw Error('先标记需修位置，再导出图单。');
  const v=document.createElement('video'),canvas=document.createElement('canvas');
  v.muted=true;v.preload='auto';v.src=url;
  try{
    await waitFrame(v,signal,null);
    const scale=Math.min(1,1280/Math.max(v.videoWidth,v.videoHeight));
    canvas.width=Math.round(v.videoWidth*scale);canvas.height=Math.round(v.videoHeight*scale);
    const ctx=canvas.getContext('2d',{alpha:false});
    const images=[];
    for(const row of repairs){
      const frames=[];
      for(const [at,label] of shotTimes(row,meta.fps,v.duration,meta.variable)){
        await waitFrame(v,signal,at);
        ctx.drawImage(v,0,0,canvas.width,canvas.height);
        frames.push([canvas.toDataURL('image/jpeg',.88),label]);
      }
      images.push(frames);
      onProgress(images.length);
    }
    return sheetHtml(rows,meta,images);
  }finally{
    v.removeAttribute('src');v.load();canvas.width=canvas.height=0;
  }
}
