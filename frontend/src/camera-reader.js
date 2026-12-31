// Packet numbers are decode order. The source monitor always uses presentation order.
export function frameMap(packets){
 const order=packets.map((_,i)=>i).sort((a,b)=>packets[a][2]-packets[b][2])
 const byPts=new Map(order.map((i,n)=>[packets[i][2],n]))
 if(byPts.size!==order.length)throw Error('视频包含重复时间戳')
 return {order,byPts}
}
export function precedingKey(p,i){
 while(i>0&&!p[i][4])i--
 if(!p[i]?.[4])throw Error('起始关键帧不可用')
 return i
}
export function byteRun(p,i,limit=2*1024*1024){
 const start=p[i][0];let end=start+p[i][1],next=i+1
 while(next<p.length&&p[next][0]>=end&&p[next][0]+p[next][1]-start<=limit){
  end=p[next][0]+p[next][1]; next++
 }
 return {start,end,next}
}
export function mappedUses(items,maps){
 const result=[]
 for(const v of items){
  if(v.kind!=='video'||v.hidden)continue
  const ids=maps?.[v.source]?.ids
  if(!ids)continue
  for(let i=v.start;i<v.end;i++){
   const n=ids[(v.offset||0)+i-v.start]
   if(Number.isInteger(n))result.push({n,i})
  }
 }
 return result
}
export function nearestUse(uses,n,frame){
 let winner=null
 for(const use of uses){
  const delta=Math.abs(n-use.n)
  if(!winner||delta<winner.delta||(delta===winner.delta&&Math.abs(use.i-frame)<Math.abs(winner.i-frame)))winner={...use,delta}
 }
 return winner
}
const tick=()=>new Promise(resolve=>requestAnimationFrame(resolve))
const now=()=>performance.now()
export async function readCamera(meta,canvas,target,playing,signal,show){
 const t0=now(),p=meta.packets,{order,byPts}=frameMap(p)
 const config={codec:meta.codec,codedWidth:meta.width,codedHeight:meta.height,
  description:Uint8Array.from(atob(meta.description),c=>c.charCodeAt(0)),hardwareAcceleration:'prefer-hardware',optimizeForLatency:true}
 if(!globalThis.VideoDecoder||!(await VideoDecoder.isConfigSupported(config)).supported)throw Error('当前浏览器无法精确解码此格式')
 signal.throwIfAborted()
 const stats={id:meta.id,start:target,frames:0,requests:0,bytes:0,peak:0,maxGapMs:0,over50:0,firstMs:null,last:null,pts:null,trace:[]}
 canvas.cameraStats=stats
 let shown=target-1,base=null,prev,failed=null,closed=false
 const ready=new Map(),ctx=canvas.getContext('2d',{alpha:false,desynchronized:true})
 const dec=new VideoDecoder({error:e=>{failed=e},output:f=>{
  const n=byPts.get(f.timestamp)
  if(closed||n==null||n<=shown||ready.has(n)){f.close();return}
  ready.set(n,f);stats.peak=Math.max(stats.peak,ready.size)
 }})
 const stop=()=>{
  closed=true
  if(dec.state!=='closed')dec.close()
  for(const f of ready.values())f.close()
  ready.clear()
 }
 signal.addEventListener('abort',stop,{once:true})
 async function feed(){
  let i=precedingKey(p,order[target])
  stats.keyPacket=i
  while(i<p.length&&!closed){
   const {start,end,next}=byteRun(p,i)
   const r=await fetch(meta.url,{headers:{Range:'bytes='+start+'-'+(end-1)},signal})
   if(r.status!==206||r.headers.get('content-range')!=='bytes '+start+'-'+(end-1)+'/'+meta.bytes){
    await r.body?.cancel();throw Error('原片区间读取不完整，请刷新索引')
   }
   const buf=await r.arrayBuffer()
   if(buf.byteLength!==end-start)throw Error('读取长度不匹配')
   stats.bytes+=buf.byteLength;stats.requests++
   for(;i<next;i++){
    while(!closed&&!failed&&(i>order[Math.min(shown+1,p.length-1)]+14||dec.decodeQueueSize>18))await tick()
    if(closed||failed)return
    const [off,size,timestamp,,key]=p[i]
    dec.decode(new EncodedVideoChunk({type:key?'key':'delta',timestamp,data:new Uint8Array(buf,off-start,size)}))
   }
  }
  if(!closed)await dec.flush()
  if(!closed&&!ready.has(shown+1)&&shown+1<p.length)failed=Error('缺少目标帧')
 }
 try{
  dec.configure(config)
  feed().catch(e=>{if(!closed)failed=e})
  const begin=p[order[target]][2]
  let progressed=t0
  for(let n=target;n<p.length;){
   await tick()
   if(closed)return
   if(failed)throw failed
   const t=now(),pts=p[order[n]][2]
   if(!ready.has(n)){
    if(t-progressed>12000)throw Error('等待原片解码超时')
    continue
   }
   if(base!==null&&t-base+1<(pts-begin)/1000)continue
   const frame=ready.get(n)
   ctx.drawImage(frame,0,0,meta.width,meta.height)
   frame.close();ready.delete(n)
   if(base===null){base=t;stats.firstMs=t-t0}
   else{stats.maxGapMs=Math.max(stats.maxGapMs,t-prev);if(t-prev>50)stats.over50++}
   progressed=prev=t;shown=n;stats.frames++;stats.last=n;stats.pts=pts
   if(stats.trace.length<1200)stats.trace.push([n,pts,t-base])
   canvas.dataset.frame=String(n);canvas.dataset.camera=meta.id
   const last=!playing||n===p.length-1
   if(last||n===target||n%4===0)show(n,last)
   if(last)return
   n++
  }
 }finally{signal.removeEventListener('abort',stop);stop()}
}
