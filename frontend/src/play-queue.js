import {openMatte} from './native-matte.js'
import {liveWindow} from './native-plane.js'
import {workerFor,attachSource,nativeCandidate,sourceOf} from './native-timeline.js'
import {frameBudget,ledger,lookahead,multiPlan,MAX_DECODERS} from './play-budget.js'
// No independent clocks at edit points. Decode a short, bounded window from
// each seek plate and consume exactly the source index requested by the cut.
import {activeAt,pictureUrl,videoSpans} from './layer-time.js'

const isVisual=i=>['caption','label','ring','overlay','grade'].includes(i.kind)
export const sourceIndex=(item,n)=>n-item.start+(item.offset||0)
export const layoutRank=i=>({overlay:0,ring:1,label:2,caption:3,grade:4}[i.kind])
export function layout(items){
 return items.filter(i=>!i.hidden&&isVisual(i)).sort((a,b)=>layoutRank(a)-layoutRank(b)||(a.z||0)-(b.z||0))
}
function opened(URLString){
 const u=new URL(URLString,location.href)
 if(u.origin!==location.origin)throw Error('请选择工程内的本机素材')
 return u
}

// Only single-track, constant frame rate MP4 seek plates with no sample
// reordering are accepted. For general native media keep the browser player.
async function fileBytes(path,signal,limit){
 const r=await fetch(opened(path),{signal})
 if(!r.ok)throw Error('无法读取预览媒体')
 const length=Number(r.headers.get('content-length'))
 if(!length||length>limit){await r.body?.cancel();throw Error('大型源文件采用兼容播放')}
 return r
}
function stream(item,m,url,first,record,failed,memory,recipe,catalog,art){
 if(m.frames>216000)throw Error('长视频使用兼容播放')
 const start=performance.now(),images=new Map()
 const worker=workerFor(recipe)
 const pts=new Map()
 let sent=false
 let closed=false,low=sourceIndex(item,Math.max(first,item.start)),ahead=0
 const end=sourceIndex(item,item.end)
 let matte
 try{
  matte=openMatte(recipe,low,end,failed,record)
  if(matte)recipe=matte.recipe
  if(art)recipe={...recipe,art}
 }catch(e){worker.terminate();art?.close();throw e}
 const ready=n=>images.has(n)&&(!matte||matte.ready(n))&&(!art||art.ready(n))
 worker.onmessage=({data})=>{
  if(closed){data.frame?.close();return}
  if(data.error){failed(Error(data.error));return}
  if(data.meta){Object.assign(record,data.meta);return}
  const {frame}=data
  record.decoded++
  if(frame.timestamp<low){record.preroll++;frame.close();return}
  if(!record.readyMs)record.readyMs=performance.now()-start
  if(recipe){
   try{attachSource(frame,recipe,data.sourceId,data.sourcePts,pts.get(frame.timestamp))}
   catch(e){frame.close();failed(e);return}
  }
  memory.add(frame)
  images.set(frame.timestamp,frame)
  record.peak=Math.max(record.peak,images.size)
 }
 worker.onerror=e=>{if(!closed)failed(Error(e.message||'预解码服务不可用'))}
 if(recipe){
  const begin=low
  catalog.packets(recipe,begin,end).then(native=>{
   if(closed)return
   for(const r of native.index.runs)r.positions.forEach((pos,j)=>pts.set(r.first+j,r.packets[pos][2]))
   worker.postMessage({native,first:begin,end,frames:m.frames})
   sent=true
   if(ahead>begin)worker.postMessage({high:ahead})
  }).catch(e=>{if(!closed)failed(e)})
 }else{
  worker.postMessage({url:opened(url).href,first:low,end,frames:m.frames})
  sent=true
 }
 function request(n,depth){
  low=Math.max(0,sourceIndex(item,Math.max(item.start,n)))
  for(const [i,img]of images)if(i<low){memory.drop(img);images.delete(i)}
  const high=Math.min(end,low+depth)
  matte?.request(low,high);art?.request(low,high)
  if(high>ahead){ahead=high;if(sent)worker.postMessage({high})}
 }
 return {
  request,ready:()=>ready(low),burst:()=>ready(Math.min(end-1,low+2)),
  frame:n=>images.get(sourceIndex(item,n)),
  close(){closed=true;worker.terminate();matte?.close();art?.close();images.forEach(img=>memory.drop(img));images.clear()}
 }
}

export function prepareTimeline(doc,first,proxy,surface,stats,fail,catalog){
 const sourceStats=stats.native={enabled:!!catalog,drawn:0,clips:{},fallbacks:[],trace:[]}
 const main=videoSpans(doc.items),index=new Map(),art=layout(doc.items)
 const windows=catalog&&!proxy?liveWindow(catalog,main.filter(i=>nativeCandidate(catalog,i,doc.media[i.source])),stats,doc.fps):null
 const list=[...main,...art],memory=ledger(stats)
 const animated=i=>(i.kind==='video'||i.kind==='overlay')&&!i.panel&&doc.media[i.source]?.kind==='video'
 const mixed=art.some(animated)
 const moving=mixed?list.filter(animated).sort((a,b)=>a.start-b.start):[]
 const decoderLimit=mixed?MAX_DECODERS:5
 const budget=frameBudget(stats.width||doc.width,stats.height||doc.height)
 let lag=120
 stats.queue.target=budget.units
 stats.queue.depth=budget.current
 stats.queue.next=budget.next
 const telemetry=mixed?(stats.multitrack={peakWorkers:0,peakLive:0,preuploads:0,validated:0,byLayer:Object.create(null),depthMin:Infinity,depthMax:0,deferrals:0}):null
 const nWorkers=()=>[...index.values()].filter(p=>p.request).length
 const planned=(n,limit)=>moving.filter(i=>i.start>n&&i.start<=limit)
 let stopped=false
 function open(item,n){
  const m=doc.media[item.source]
  if(!['video','overlay'].includes(item.kind)||item.panel){
   surface.prepare(item)
   return {ready:()=>true}
  }
  if(!m)throw Error('工程引用素材缺失')
  const url=pictureUrl(m,proxy)
  if(m.kind==='image'){
   let ready=false,closed=false
   const control=new AbortController()
   fileBytes(url,control.signal,80*1024**2).then(r=>r.blob()).then(b=>createImageBitmap(b,{premultiplyAlpha:'none'})).then(img=>{
    try{
     if(!closed){surface.prepare(item,img);ready=true}
    }finally{img.close()}
   }).catch(e=>{if(!closed)fail(e)})
   return {ready:()=>ready,close:()=>{closed=true;control.abort()}}
  }
  if(m.kind!=='video')throw Error('请检查视频轨')
  const record={id:item.id,kind:item.kind,start:item.start,end:item.end,offset:item.offset||0,
   name:item.source,proxy:url===m.proxyUrl,openedAt:n,decoded:0,preroll:0,peak:0}
  stats.loads.push(record)
  if(nWorkers()>=decoderLimit)throw Error('视频图层过多，切换兼容播放')
  const candidate=nativeCandidate(catalog,item,m)
  if(!candidate||record.proxy||!surface.ensureNative?.())return stream(item,m,url,n,record,fail,memory)
  const rec=sourceStats.clips[item.id]={id:candidate.id,source:item.source,start:item.start,end:item.end,drawn:0}
  let dec,ended=false,native=true,last=n,want=0
  function recover(err){
   if(ended||!native)return
   native=false;dec?.close()
   sourceStats.fallbacks.push({clip:item.id,n:last,reason:err.message})
   try{
    dec=stream(item,m,url,last,record,fail,memory)
    if(want)dec.request(last,want)
   }catch(e){fail(e)}
  }
  try{
   const extra=(candidate.screenUrl||candidate.artUrl)?windows?.take(item,recover,memory,record):null
   if((candidate.screenUrl||candidate.artUrl)&&!extra){
    rec.deferred=true
    return stream(item,m,url,n,record,fail,memory)
   }
   rec.type=candidate.screenUrl?'screen':candidate.artKind||'camera'
   dec=candidate.screenUrl?extra:stream(item,m,url,n,record,recover,memory,candidate,catalog,extra)
  }catch(e){recover(e)}
  return {
   ready:()=>dec.ready(),burst:()=>dec.burst(),
   request(t,d){
    last=t;want=d
    if(native&&!rec.drawn&&item.start-n>doc.fps*.68&&item.start-t<doc.fps*.32&&!dec.ready())recover(Error('切镜前原片未就绪'))
    dec.request(t,d)
   },
   frame(t){return dec.frame(t)},
   close(){ended=true;dec.close()}
  }
 }
 function ensure(item,n){
  if(!index.has(item)){
   index.set(item,open(item,n))
   if(mixed)telemetry.peakWorkers=Math.max(telemetry.peakWorkers,nWorkers())
  }
  return index.get(item)
 }
 function retire(n){
  for(const [item,p] of index)if(item.end<=n){p.close?.();index.delete(item)}
  surface.evict(n)
 }
 // Keep non-essential work (starting workers, allocating text and art)
 // out of the presentation callback. If the callback was delayed, prepare()
 // below still loads any required on-screen layers in priority order.
 function ahead(n){
  if(stopped)return
  retire(n)
  if(windows&&n-first>=15&&surface.ensureNative?.())windows.advance(n)
  const last=stats.loads.at(-1)
  if(last?.readyMs)lag=Math.max(lag*.96,Math.min(950,last.readyMs))
  const limit=n+Math.max(lookahead(doc.fps,lag),catalog?Math.ceil(doc.fps*1.85):0)
  if(mixed){
   const active=moving.filter(i=>activeAt(i,n))
   const pending=planned(n,limit)
   const plan=multiPlan(budget,active.length,pending.length)
   // Stage the next moving texture before the next RAF. Draw still verifies
   // the actual frame object, so a delayed decode is safe and never skipped.
   for(const item of active){
    if(item.kind!=='overlay'||item.end<=n+1)continue
    const img=index.get(item)?.frame(n+1)
    if(img&&surface.stage?.(item,img))telemetry.preuploads++
   }
   // Order by proximity, not by Z. Spread decoder creation over different
   // presentation intervals unless a cut is imminent.
   let opened=0
   for(const item of pending.slice(0,plan.slots)){
    if(!index.has(item)){
     if(nWorkers()>=decoderLimit||(opened&&item.start>n+6)){telemetry.deferrals++;break}
     opened++
    }
    ensure(item,n).request(n,plan.reserve)
   }
   for(const item of list){
    if(item.start>n&&item.start<=limit&&!animated(item))ensure(item,n)
   }
   return
  }
  let videos=0
  for(const item of list){
   if(item.end<=n||item.start>limit)continue
   if(item.kind==='video'&&++videos>3&&!activeAt(item,n))continue
   if(item.start>n){
    const p=ensure(item,n)
    const depth=videos>2&&item.kind==='video'?2:budget.next
    p.request?.(n,depth)
   }
  }
 }
 function prepare(n,initial){
  if(stopped)return null
  retire(n)
  const clip=main.find(i=>activeAt(i,n))
  const layers=art.filter(i=>activeAt(i,n))
  let blocked=false
  const items=clip?[clip,...layers]:layers
  let depth=initial?3:budget.current
  if(!mixed&&!initial&&windows?.reserve(n)){
   depth=Math.max(12,depth)
   stats.queue.hostReserve=depth
   stats.queue.target=Math.max(stats.queue.target,depth+budget.next)
  }
  if(mixed){
   const live=items.filter(animated).length
   const plan=multiPlan(budget,live,planned(n,n+lookahead(doc.fps,lag)).length,initial)
   stats.queue.target=plan.units
   telemetry.peakLive=Math.max(telemetry.peakLive,live)
   if(!initial&&live){
    telemetry.depthMin=Math.min(telemetry.depthMin,plan.depth)
    telemetry.depthMax=Math.max(telemetry.depthMax,plan.depth)
   }
   depth=plan.depth
  }
  for(const item of items){
   const p=ensure(item,n)
   p.request?.(n,depth)
   if(!p.ready()||(initial&&p.burst&&!p.burst()))blocked=true
  }
  // A start within the last few frames also has to prime the following
  // cut, before the audio clock can run away from a long-GOP seek.
  if(initial&&clip&&clip.end-n<=Math.ceil(doc.fps*.42)){
   const next=main.find(i=>i.start===clip.end)
   if(next){
    const preload=ensure(next,n)
    preload.request?.(n,3)
    if(!preload.ready()||(preload.burst&&!preload.burst()))blocked=true
   }
  }
  if(blocked)return null
  if(mixed){
   for(const i of items){
    if(!animated(i))continue
    const picture=index.get(i).frame(n)
    if(!picture||picture.timestamp!==sourceIndex(i,n))throw Error('多轨解码帧不匹配')
    const row=telemetry.byLayer[i.id]??={frames:0,width:picture.displayWidth,height:picture.displayHeight}
    if(row.last!==n){row.frames++;row.last=n;telemetry.validated++}
   }
  }
  const frameFor=i=>index.get(i)?.frame?.(n)
  const src=clip&&sourceOf(frameFor(clip))
  function submitted(){
   if(!src)return
   const row=sourceStats.clips[clip.id]
   row.drawn++;sourceStats.drawn++
   sourceStats.trace.push([n,clip.id,src.sourceId,src.pts])
  }
  return {clip,layers,frameFor,submitted}
 }
 function close(){stopped=true;index.forEach(p=>p.close?.());index.clear();windows?.close()}
 return {prepare,ahead,close}
}
