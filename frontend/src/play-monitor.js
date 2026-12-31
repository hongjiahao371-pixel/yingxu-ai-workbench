import {prepareTimeline,sourceIndex} from './play-queue.js'
import {createSurface} from './play-surface.js'

// Prepare one exact paused position. A document change, a new seek,
// tab visibility or resolution change invalidates the whole reservation.
const staged=new WeakMap()
function metrics(doc,from,proxy){
 const stats={start:from,frames:doc.frames,submitted:0,confirmed:0,last:-1,holes:0,wrongFrame:0,
   traces:[],late:0,blocked:0,delays:[],samples:[],loads:[],state:'loading',proxy,renderer:''}
 return stats
}
export function discardWarm(canvas){
 staged.get(canvas)?.close()
}
export function warmMonitor(canvas,doc,proxy,from,catalog){
 discardWarm(canvas)
 if(!window.VideoDecoder||document.hidden||from>=doc.frames-1)return
 const stats=metrics(doc,from,proxy),begin=performance.now()
 const slot={doc,from,proxy,stats,begin,catalog}
 let timer,pendingPrime,closed=false
 const close=()=>{
  if(closed||slot.taken)return
  closed=true;clearTimeout(timer);cancelAnimationFrame(pendingPrime)
  document.removeEventListener('visibilitychange',close)
  if(staged.get(canvas)===slot)staged.delete(canvas)
  slot.stream?.close();slot.surface?.close()
 }
 slot.close=close;slot.fail=close
 slot.take=(fail)=>{
  clearTimeout(timer);cancelAnimationFrame(pendingPrime);slot.taken=true;slot.fail=fail
  document.removeEventListener('visibilitychange',close)
  staged.delete(canvas)
  return slot
 }
 staged.set(canvas,slot)
 document.addEventListener('visibilitychange',close)
 try{
  const surface=slot.surface=createSurface(canvas,doc,proxy,stats)
  stats.width=canvas.width;stats.height=canvas.height
  slot.stream=prepareTimeline(doc,from,proxy,surface,stats,err=>slot.fail(err),catalog)
  function prime(){
   if(closed||slot.taken)return
   try{
    const set=slot.stream.prepare(from,true)
    if(set){
     stats.primed=surface.prime(set.clip,set.frameFor)
     if(stats.primed){
      // Preflight the visible shot without counting a presentation or a fence.
      surface.draw(from,set.clip,set.layers,set.frameFor,true)
      stats.preflightMs=performance.now()-begin
     }
     if(catalog)surface.ensureNative()
    }
    else if(performance.now()-begin<1400)pendingPrime=requestAnimationFrame(prime)
   }catch{close()}
  }
  prime()
  timer=setTimeout(close,18000)
 }catch{close()}
}

// Presentation clock independent of React rendering. Every rendered index must
// have a distinct animation frame and an exact VideoFrame timestamp. GPU fences
// are polled without blocking the editor. They do not imply physical scan-out.
export function playMonitor(canvas,doc,proxy,from,{ready,update,finish,fallback,catalog}){
 let stream,surface,raf,idle,advance,lastSubmit=0,start=null,pending=null,n=from,stopped=false
 const creation=performance.now(),period=1000/doc.fps
 let slot=staged.get(canvas)
 if(slot&&(slot.catalog!==catalog||slot.doc!==doc||slot.proxy!==proxy||slot.from!==from||!window.VideoDecoder)){
  slot.close();slot=null
 }
 const stats=slot?.stats??metrics(doc,from,proxy)
 stats.prefetchMs=slot?creation-slot.begin:0
 stats.warm=!!slot
 canvas.timelineStats=stats
 canvas.dataset.frame=canvas.dataset.confirmed='-1'
 canvas.dataset.status=stats.state
 function close(){
  if(stopped)return
  stopped=true
  cancelAnimationFrame(raf);clearTimeout(idle);clearTimeout(advance)
  stream?.close();surface?.close()
  if(stats.state!=='ended'&&stats.state!=='error')stats.state='stopped'
  canvas.dataset.status=stats.state
 }
 function fail(error){
  if(stopped)return
  stats.error=error.message||'当前画面采用兼容播放';stats.state='error'
  close();fallback(stats.error)
 }
 function pump(){
  if(stopped)return
  try{
   const ack=surface.poll()
   if(ack!==-1){
    stats.confirmed=ack-from+1
    if(!stats.firstAckMs)stats.firstAckMs=performance.now()-creation
    stats.lastAckMs=performance.now()-creation
    canvas.dataset.confirmed=String(ack)
   }
   if(n>=doc.frames){
    if(stats.confirmed===stats.submitted&&performance.now()-start>=(n-from)*period){
     stats.state='ended';stats.endedMs=performance.now()-creation;close();finish();return
    }
    if(performance.now()-lastSubmit>1200)throw Error('等待图形处理超时')
   }else if(start==null||performance.now()-start>=(n-from)*period){
    const tick=performance.now()
    const set=stream.prepare(n,start==null)
    if(!set){
     if(start!=null&&pending===null){stats.blocked++;pending=performance.now()}
     if(performance.now()-(lastSubmit||creation)>(start==null?5000:220))throw Error('载入延迟，已切换兼容播放')
    }else{
     const {clip,layers,frameFor}=set
     const decoded=clip&&frameFor(clip)
     const idx=clip?sourceIndex(clip,n):-1
     if(decoded&&decoded.timestamp!==idx){stats.wrongFrame++;throw Error('解码帧错位')}
     const beforeDraw=performance.now()
     const {width,height}=surface.draw(n,clip,layers,frameFor)
     const t=performance.now()
     set.submitted()
     if(start===null){
      start=t;stats.firstMs=t-creation
      canvas.dataset.status=stats.state='playing'
      clearTimeout(idle);ready()
     }
     const jitter=t-start-(n-from)*period
     if(jitter>period||t-tick>15)stats.traces.push({frame:n,jitter,prepareMs:beforeDraw-tick,drawMs:t-beforeDraw})
     if(jitter>period)stats.late++
     if(pending!==null){stats.delays.push([n,t-pending]);pending=null}
     if(jitter>260)throw Error('合成未跟上声音，已切换兼容播放')
     if(n!==from+stats.submitted)stats.holes++
     // [index, wall, clip, w, h, exact source index, actual decoded PTS,
     //  deadline miss ms, since last frame, active layers, confirmed index]
     stats.samples.push([n,+t.toFixed(2),clip?.id||'',width,height,idx,decoded?.timestamp??null,
       +jitter.toFixed(2),lastSubmit?+(t-lastSubmit).toFixed(2):0,layers.length,ack])
     stats.last=n;stats.submitted++;lastSubmit=t
     const path=stats.native.clips[clip?.id]?.type
     canvas.dataset.path=stats.native.trace.at(-1)?.[0]===n?(path==='screen'?'host':'native'):'plate'
     canvas.dataset.frame=String(n);canvas.dataset.source=String(idx);canvas.dataset.width=String(width)
     update(n,canvas.dataset.path)
     n++
     clearTimeout(advance)
     advance=setTimeout(()=>{
      if(stopped)return
      try{stream.ahead(n-1)}catch(err){fail(err)}
     },0)
    }
   }
   raf=requestAnimationFrame(pump)
  }catch(e){fail(e)}
 }
 try{
  if(!window.VideoDecoder)throw Error('浏览器缺少 WebCodecs')
  if(slot){
   slot.take(fail)
   surface=slot.surface;stream=slot.stream
  }else surface=createSurface(canvas,doc,proxy,stats)
  stats.renderer=surface.renderer
  stats.width=canvas.width;stats.height=canvas.height
  if(!stream)stream=prepareTimeline(doc,from,proxy,surface,stats,fail,catalog)
  idle=setTimeout(()=>fail(Error('首帧准备超时')),5500)
  pump()
 }catch(e){fail(e)}
 return close
}