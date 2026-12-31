import {compactIndex,nativeRanges,packetPlan,windowAt} from './native-packets.js'

// One job per worker. All timestamps inside the decoder are source PTS in
// microseconds. Only the transferred VideoFrame gets the media-relative tick.
const ctl=new AbortController(),signal=ctl.signal
const meta={readBytes:0,requests:0,maxRequest:0,maxWindow:0,
 sourceDecoded:0,sourceEmitted:0,sourcePeak:0,sourceQueued:0}
let end,high=0,decoder,wake
const ready=new Map()
function report(){self.postMessage({meta})}
function notify(){wake?.()}
function wait(ms){
 return new Promise(resolve=>{
  const resume=(expired=false)=>{wake=null;clearTimeout(timer);resolve(expired)}
  const timer=ms?setTimeout(resume,ms,true):null
  wake=resume
 })
}
function close(){
 ctl.abort()
 notify()
 if(decoder&&decoder.state!=='closed')decoder.close()
 for(const frame of ready.values())frame.close()
 ready.clear()
}
function fail(e){
 if(signal.aborted)return
 close()
 self.postMessage({error:e?.message||'原片解码失败'})
}
function local(uri){
 const url=new URL(uri,self.location.href)
 if(url.origin!==self.location.origin)throw Error('仅可读取本机工程媒体')
 return url
}
async function open({native,first,frames}){
 const started=performance.now()
 if(!Number.isSafeInteger(first)||!Number.isSafeInteger(end)||!Number.isSafeInteger(frames)||
    first<0||end<=first||end>frames||end>native.ids?.length)throw Error('原片剪辑区间无效')
 const ids=native.ids
 let index=native.index
 if(!index){
  const response=await fetch(local(native.indexUrl),{signal,redirect:'error'})
  if(!response.ok)throw Error('读取原片索引失败')
  index=await response.json()
 }
 if(index.id!==native.id||!index.codec||!index.description||!index.url)throw Error('原片索引不适用')
 const pack=index.runs?index:compactIndex(index,ids,first,end)
 index=null
 const config={codec:pack.codec,codedWidth:pack.width,codedHeight:pack.height,
  description:Uint8Array.from(atob(pack.description),c=>c.charCodeAt(0)),
  hardwareAcceleration:'prefer-hardware',optimizeForLatency:true}
 const read=nativeRanges(local(pack.url),pack.bytes,meta,signal)
 Object.assign(meta,{sourceFile:pack.id,sourceCodec:pack.codec,sourceFrames:pack.frames,
   sourceDepth:pack.depth,sourceBFrames:pack.bFrames,sourceKey:pack.runs[0]?.key,
   bytes:pack.bytes,loadMs:performance.now()-started})
 report()
 let next=first
 function drain(){
  while(next<high&&ready.has(ids[next])){
   const sourceId=ids[next],input=ready.get(sourceId),sourcePts=input.timestamp
   // WebCodecs retains the same backing surface for a timestamp-only retime.
   const frame=new VideoFrame(input,{timestamp:next})
   next++
   if(next===end||ids[next]!==sourceId){ready.delete(sourceId);input.close()}
   meta.sourceEmitted++
   if(next===end||next===first+1)report()
   try{self.postMessage({frame,sourceId,sourcePts},[frame])}
   catch(error){frame.close();throw error}
  }
 }
 for(const run of pack.runs){
  if(run.first!==next||run.end>end)throw Error('原片索引与剪辑区间不符')
  const p=run.packets,{targets,demand}=packetPlan(run,ids,pack.bytes)
  decoder=new VideoDecoder({
   error:fail,
   output(frame){
    if(signal.aborted){frame.close();return}
    const id=targets.get(frame.timestamp)
    meta.sourceDecoded++
    if(id===undefined||next>=end||id<ids[next]||ready.has(id)){frame.close();return}
    ready.set(id,frame)
    meta.sourcePeak=Math.max(meta.sourcePeak,ready.size)
    try{drain();notify()}catch(e){fail(e)}
   }
  })
  decoder.configure(config)
  decoder.ondequeue=notify
  let cursor=0,chunk,prefetch,extra=pack.bFrames?3:0
  let lastHigh=high,flushed=false
  // Keep at most two compressed windows resident. Decoder backpressure is
  // independent of the caller's rolling three-to-seven picture credit.
  function load(i){
   const w=windowAt(p,i)
   w.promise=read(w).catch(fail)
   return w
  }
  while(next<run.end){
   signal.throwIfAborted()
   drain()
   if(next===run.end)break
   if(next===high){await wait();continue}
   if(flushed)throw Error('原片未返回目标展示帧')
   if(lastHigh!==high){lastHigh=high;extra=pack.bFrames?3:0}
   const wanted=demand[Math.min(high,run.end)-run.first-1]
   const horizon=Math.min(p.length,wanted+extra)
   if(cursor===p.length){
    await decoder.flush()
    flushed=true
    continue
   }
   if(decoder.decodeQueueSize>=14){await wait();continue}
   if(cursor>=horizon){
    // Some decoders buffer more pictures for reordering than advertised.
    // Add limited slack only when an outstanding frame has not arrived.
    // A dequeue notification only means that the driver accepted input.
    // Never spend reorder headroom on it before the output timer expires.
    const expired=await wait(16)
    if(expired&&next<high&&lastHigh===high&&decoder.decodeQueueSize===0){
     if(extra>=18)throw Error('原片展示顺序超出解码窗口')
     extra+=3
    }
    continue
   }
   if(!chunk||cursor>=chunk.until){
    chunk=prefetch||load(cursor)
    chunk.bytes=await chunk.promise
    signal.throwIfAborted()
    report()
    prefetch=null
   }
   if(!prefetch&&chunk.until<horizon)prefetch=load(chunk.until)
   const [at,size,timestamp,,key]=p[cursor++]
   decoder.decode(new EncodedVideoChunk({type:key?'key':'delta',timestamp,
    data:new Uint8Array(chunk.bytes,at-chunk.start,size)}))
   meta.sourceQueued=Math.max(meta.sourceQueued,decoder.decodeQueueSize)
  }
  if(decoder.state!=='closed')decoder.close()
 }
 if(next!==end)throw Error('原片末帧不完整')
 report()
 close()
}
self.onmessage=({data})=>{
 if(signal.aborted)return
 if(data.cancel){close();return}
 if(data.native&&end===undefined){
  end=data.end
  high=data.first
  open(data).catch(fail)
  return
 }
 if(end===undefined||!Number.isSafeInteger(data.high)||data.high<high||data.high>end){
  fail(Error('原片预览队列边界无效'))
  return
 }
 high=data.high
 notify()
}
