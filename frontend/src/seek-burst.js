import {rangeReader,windowFor} from './play-ranges.js'
import {firstKey} from './play-key.js'
export function jumpFrame(item,n){return n-item.start+(item.offset||0)}
export function createJump(makeReader=rangeReader){
 let decoder=null,config='',active=null,serial=0,idle=0
 let lastCanvas,pending=null,lastMode=''
 const stats={opens:0,reused:0,crossMode:0,click:0,drag:0,release:0,drawn:0,adopted:0,failed:0}
 // A completed target can hold one frame until the next layout. No queue of
 // decoded frames is allowed, even if pointer events outrun the decoder.
 function discard(){
  pending?.cancel();pending=null
  if(!active){clearTimeout(idle);idle=setTimeout(close,4000)}
 }
 // Keep compact packet metadata, never complete MP4 files or decoded frames.
 const cached=new Map()
 async function prepare(url,media){
  if(new URL(url,location.href).origin!==location.origin)return
  if(!cached.has(url)){
   const reader=makeReader(url,{readBytes:0,requests:0,maxRequest:0,maxWindow:0},()=>{})
   const opened=reader.open(media.frames).then(pack=>({reader,pack})).catch(()=>null)
   if(cached.size>=128)cached.delete(cached.keys().next().value)
   cached.set(url,opened)
  }
  return cached.get(url)
 }
 function warm(media){
  let timer,stopped=false
  const queue=Array.from(new Set(media)).filter(m=>m?.kind==="video"&&m.frames>0&&m.frames<=1800&&!m.forceProxy).slice(0,128)
  const pump=async()=>{
   if(!queue.length||stopped||document.hidden)return
   if(!active&&!pending){
    const m=queue.shift()
    await prepare(m.url,m)
   }
   if(!stopped)timer=setTimeout(pump,8)
  }
  timer=setTimeout(pump,450)
  return ()=>{clearTimeout(timer);stopped=true;cached.clear()}
 }
 function close(){
  clearTimeout(idle)
  if(decoder&&decoder.state!=='closed')decoder.close()
  decoder=null;config=''
  if(lastCanvas&&lastCanvas.style.visibility==='hidden')lastCanvas.width=lastCanvas.height=1
  lastCanvas=null
 }
 function cancel(){
  if(!active)return
  const job=active;active=null
  job.cancel()
  if(!pending)idle=setTimeout(close,4000)
 }
 function output(frame){
  const match=frame.timestamp===active?.stamp?active:frame.timestamp===pending?.stamp?pending:null
  try{match?.present(frame)}catch{if(match===pending)discard();else if(match===active)cancel()}finally{frame.close()}
 }
 function fail(job){
  if(job!==pending&&job!==active)return
  stats.failed++
  if(job===active){cancel();return}
  job.failed=true;job.notify?.()
 }
 async function read(job,item,n,media,url){
  if(new URL(url,location.href).origin!==location.origin)return fail(job)
  const index=jumpFrame(item,n)
  const {reader,pack}=await prepare(url,media)
  if((job!==active&&job!==pending)||job.stamp!==serial*64)return
  const first=firstKey(pack.samples,index)
  if(index-first>22)return fail(job)
  const id=pack.codec+'/'+pack.description.join(',')+'/'+media.width+'/'+media.height
  if(!decoder||decoder.state==='closed'||config!==id||decoder.decodeQueueSize>2){
   close()
   const d=new VideoDecoder({output,error:()=>{if(decoder===d){close();if(pending)fail(pending)}}})
   decoder=d;config=id;stats.opens++
   d.configure({codec:pack.codec,description:pack.description,codedWidth:media.width,codedHeight:media.height,hardwareAcceleration:'prefer-hardware',optimizeForLatency:true})
  }else{
   stats.reused++
   if(lastMode!==job.mode)stats.crossMode++
  }
  lastMode=job.mode
  const owner=decoder
  job.generation=stats.opens
  // Parallel capped ranges avoid a per-2 MiB roundtrip on a long GOP.
  // Tag the packets with disjoint IDs to reject late output after a seek.
  let waiting=[]
  for(let cursor=first,lead=first;cursor<=index;){
   while(lead<=index&&waiting.length<4){
    waiting.push(reader.window(pack.samples,lead,index+1).catch(()=>null))
    lead=windowFor(pack.samples,lead,index+1).until
   }
   const block=await waiting.shift()
   if(!block){cached.delete(url);return fail(job)}
   // A new keyframe invalidates the prediction chain of the previous
   // request. Never append late delta samples to the new request's GOP.
   if((job!==active&&job!==pending)||owner!==decoder||job.stamp!==serial*64)return
   for(;cursor<block.until;cursor++){
    const s=pack.samples[cursor]
    decoder.decode(new EncodedVideoChunk({type:s.type,timestamp:job.stamp+cursor-index,data:new Uint8Array(block.data,s.start-block.start,s.end-s.start)}))
   }
  }
 }
 function run(canvas,v,item,n,media,url,fps){
  if(!active||active.n!==n||active.item!==item.id||active.url!==url)return
  if(!canvas||!v||!globalThis.VideoDecoder||!v.requestVideoFrameCallback)return
  const index=jumpFrame(item,n)
  let callback,timeout
  function played(t,m){
   if(job!==active)return
   if(Math.abs(m.mediaTime*fps-index)<.5)cancel()
   else callback=v.requestVideoFrameCallback(played)
  }
  const job=active,held=job.held
  job.held=null;job.cancel()
  Object.assign(job,{cancel(){
   clearTimeout(timeout);v.cancelVideoFrameCallback(callback)
   canvas.style.visibility='hidden';delete canvas.dataset.frame
  },present(image){
   if(!canvas.isConnected||!v.isConnected||image.displayWidth!==media.width||image.displayHeight!==media.height)return
   if(v.closest('.ls-screen')?.dataset.frame!==String(n)||v.dataset.clip!==item.id||v.dataset.role!=='main')return
   if(canvas.width!==media.width||canvas.height!==media.height){canvas.width=media.width;canvas.height=media.height}
   lastCanvas=canvas
   const ctx=canvas.getContext('2d',{alpha:false,desynchronized:true})
   if(!ctx||ctx.isContextLost?.())return
   ctx.drawImage(image,0,0)
   canvas.dataset.frame=String(n);canvas.dataset.source=String(index);canvas.dataset.clip=item.id
   canvas.dataset.mode=job.mode;canvas.dataset.decoder=String(job.generation)
   stats.drawn++;canvas.seekStats=stats
   canvas.style.visibility='visible'
  }})
  if(held){
   try{job.present(held)}catch{cancel();return}finally{held.close()}
  }
  callback=v.requestVideoFrameCallback(played)
  timeout=setTimeout(cancel,550)
  return ()=>{if(active===job)cancel()}
 }
 function request(item,n,media,url,mode,notify){
  clearTimeout(idle);stats[mode]++
  const timer=setTimeout(()=>{if(job===active)cancel();else if(job===pending)discard()},500)
  const job={n,item:item.id,url,stamp:++serial*64,mode,
   cancel(){clearTimeout(timer);job.held?.close();job.held=null;job.notify=null},
   notify,present(frame){
    if(frame.displayWidth!==media.width||frame.displayHeight!==media.height)return fail(job)
    job.held?.close();job.held=frame.clone()
    job.notify?.()
   }}
  read(job,item,n,media,url).catch(()=>fail(job))
  return job
 }
 function prefetch(item,n,media,url,notify){
  discard()
  const job=pending=request(item,n,media,url,'drag',notify)
  return ()=>job.failed?null:job===pending&&!!job.held
 }
 function begin(item,n,media,url,mode='click'){
  cancel()
  if(mode!=='click'&&!pending?.failed&&pending?.n===n&&pending.item===item.id&&pending.url===url){
   active=pending;pending=null;active.notify=null;active.mode=mode
   stats.adopted++
   if(mode==='release')stats.release++
   return
  }
  discard()
  active=request(item,n,media,url,mode)
 }
 return {run,begin,cancel,warm,prefetch,discard,stats,close(){discard();cancel();close()}}
}
