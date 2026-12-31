// Project-bound streams only. Keep compressed pictures in a rolling window.
// Fetch and video decode are separate: early reads never reserve a GPU decoder.
let first,end,high=0,send=0,source,codec,ids,reader,stopped=false,bytes=0,peak=0,total=0,count=0
const queue=[]
let wake
function fail(e){
 if(stopped)return
 stopped=true
 reader?.cancel().catch(()=>{})
 if(codec&&codec.state!=='closed')codec.close()
 self.postMessage({error:e.message||'实时图层已中断'})
}
async function read(start){
 const local=new URL(start.url,self.location.href)
 if(local.origin!==self.location.origin)throw Error('只允许工程内图层')
 first=start.first;end=start.end;source=start.source;ids=start.ids
 send=first
 local.searchParams.set('begin',first);local.searchParams.set('end',end)
 const r=await fetch(local,{redirect:'error',cache:'no-store'})
 if(!r.ok)throw Error('原片图层读取失败')
 reader=r.body.getReader()
 let data=new Uint8Array(0)
 async function take(size){
  const dest=new Uint8Array(size)
  let pos=0
  while(pos<size){
   if(!data.byteLength){
    const {done,value}=await reader.read()
    if(done)throw Error('原片图层提前结束')
    data=value
   }
   const n=Math.min(size-pos,data.byteLength)
   dest.set(data.subarray(0,n),pos);pos+=n;data=data.subarray(n)
  }
  return dest
 }
 for(let i=first;!stopped&&i<end;i++){
  const [len,n,a,b,c,d]=new Uint32Array((await take(24)).buffer)
  const repeat=!source&&len===0xffffffff
  if(n!==i||(!repeat&&len>36*1024**2))throw Error('原片图层帧号异常')
  if(repeat){
   const prior=queue.at(-1)
   if(!prior||prior.until!==n||prior.a!==a||prior.b!==b||prior.c!==c||prior.d!==d)throw Error('图示重复帧不匹配')
   prior.until++
  }else if(source){
   if(!len||a!==ids[i]||(!d&&i===first))throw Error('原始帧编号不符')
  }else if(a+c>3840||b+d>2160||!!len!==!!(c*d))throw Error('图示范围无效')
  if(!repeat){
   const raw=await take(len)
   queue.push({n,a,b,c,d,raw,until:n+1})
   bytes+=len;peak=Math.max(peak,bytes);total+=len
  }
  count++
  if(i===first||i===end-1||count%10===0)
   self.postMessage({buffered:count,complete:i===end-1,peak,total})
  pump()
  if(bytes>88*1024**2&&i+1<end){
   if(!source)throw Error('图示超出缓冲上限')
   self.postMessage({full:true,buffered:count,peak,total})
   await new Promise(r=>{wake=r})
  }
 }
}
const pending=new Map()
function decode(t){
 if(!codec){
  codec=new VideoDecoder({error:fail,output(frame){
   const n=frame.timestamp
   if(stopped){frame.close();return}
   const pts=pending.get(n)
   if(pts===undefined||frame.displayWidth!==3840||frame.displayHeight!==2160){
    frame.close();fail(Error('屏幕画面帧号或尺寸错误'));return
   }
   pending.delete(n)
   self.postMessage({frame,sourceId:ids[n],sourcePts:pts},[frame])
  }})
  codec.configure({codec:'avc1.640033',codedWidth:3840,codedHeight:2160,hardwareAcceleration:'prefer-hardware',optimizeForLatency:true})
 }
 const {n,b,c,d,raw}=t
 pending.set(n,c*4294967296+b)
 codec.decode(new EncodedVideoChunk({type:d?'key':'delta',timestamp:n,data:raw}))
 if(n===end-1)codec.flush().catch(fail)
}
async function art({n,until,a:x,b:y,c:w,d:h,raw}){
 const rgba=w*h?new Uint8Array(await new Response(new Blob([raw]).stream().pipeThrough(new DecompressionStream('deflate'))).arrayBuffer()):raw
 if(rgba.length!==4*w*h)throw Error('图示解码长度错误')
 self.postMessage({plane:{n,until,x,y,w,h,rgba}},[rgba.buffer])
}
function pump(){
 try{
  while(!stopped&&queue.length&&send<high){
   const t=queue.shift();bytes-=t.raw.byteLength;send=t.until
   if(source)decode(t)
   else art(t).catch(fail)
  }
  if(wake&&bytes<60*1024**2){wake();wake=null}
 }catch(e){fail(e)}
}
self.onmessage=({data})=>{
 if(data.url)read(data).catch(fail)
 else {high=data.high;pump()}
}
