// MP4 tables are in decode order. Recipes reference *presentation* order.
// Only immutable project indices may be reused here; the weak key releases
// the order table together with the original camera index.
const sorted=new WeakMap()
const guard=ok=>{if(!ok)throw Error('原片索引或源帧范围无效')}
const integer=Number.isSafeInteger
const MAX_BYTES=32*1024*1024
export const NATIVE_BLOCK=2*1024*1024

function orderOf(index){
 if(sorted.has(index))return sorted.get(index)
 const p=index.packets
 guard(p.length>0&&p.length<=540000&&p[0][4])
 const order=new Uint32Array(p.length)
 for(let i=0;i<p.length;i++){
  order[i]=i
  guard(integer(p[i][2]))
 }
 order.sort((a,b)=>p[a][2]-p[b][2])
 for(let n=1;n<p.length;n++)guard(p[order[n-1]][2]<p[order[n]][2])
 sorted.set(index,order)
 return order
}

// Transfer only the GOP windows needed by this item. A packet may be
// outside the selected presentation interval but still be a B-frame reference.
export function compactIndex(index,ids,first,end){
 const {id,codec,description,width,height,bytes,url,bFrames,depth,frames,packets:p}=index
 guard(index.supported!==false&&p?.length===frames&&integer(first)&&integer(end)&&first>=0&&first<end&&end<=ids.length)
 const order=orderOf(index)
 const runs=[]
 let run,prev=-1
 for(let i=first;i<end;i++){
  const n=ids[i]
  guard(integer(n)&&n>=0&&n>=prev&&n<frames)
  const pos=order[n]
  if(!run||n-prev>48||pos<run.key){
   let key=pos
   // A leading B picture can precede an open GOP's first sync picture in
   // presentation order. In that case use the earlier sync sample.
   while(key>0&&(!p[key][4]||p[key][2]>p[pos][2]))key--
   if(!run||key>=run.stop){
    run={first:i,end:i,key,stop:key,positions:[]}
    runs.push(run)
   }else if(key<run.key)run.key=key
  }
  run.positions.push(pos)
  run.end=i+1
  run.stop=Math.max(run.stop,pos+1)
  prev=n
 }
 for(const r of runs){
  r.packets=p.slice(r.key,r.stop)
  r.positions=Uint32Array.from(r.positions,j=>j-r.key)
 }
 return {id,codec,description,width,height,bytes,url,bFrames,depth,frames,runs}
}

export function packetPlan(run,ids,bytes){
 const {packets:p,first,end,positions}=run
 guard(integer(first)&&integer(end)&&first>=0&&end>first&&end<=ids.length&&positions.length===end-first)
 guard(integer(bytes)&&bytes>0&&p.length>0&&p.length<=540000&&p[0][4])
 let limit=0
 for(const [at,size,pts]of p){
  guard(integer(at)&&integer(size)&&integer(pts)&&at>=limit&&size>0&&size<=MAX_BYTES&&at+size<=bytes)
  limit=at+size
 }
 const demand=new Uint32Array(positions.length),targets=new Map()
 let high=0,prevId=-1,prevPts=-Infinity
 for(let j=0;j<positions.length;j++){
  const pos=positions[j],id=ids[first+j]
  guard(integer(pos)&&pos>=0&&pos<p.length&&integer(id)&&id>=0&&id>=prevId)
  const pts=p[pos][2]
  guard(id===prevId?pts===prevPts:pts>prevPts)
  targets.set(pts,id)
  high=demand[j]=Math.max(high,pos+1)
  prevId=id;prevPts=pts
 }
 return {demand,targets}
}

export function windowAt(p,index,limit=NATIVE_BLOCK){
 guard(integer(index)&&index>=0&&index<p.length)
 const start=p[index][0]
 let until=index+1
 while(until<p.length&&until-index<48&&p[until][0]+p[until][1]-start<=limit)until++
 return {start,stop:p[until-1][0]+p[until-1][1],until}
}

export function nativeRanges(url,total,meta,signal){
 let etag
 async function part(start,stop){
  const r=await fetch(url,{signal,cache:'no-store',redirect:'error',headers:{Range:'bytes='+start+'-'+(stop-1)}})
  const tag=r.headers.get('etag')
  if(r.status!==206||r.headers.get('content-range')!=='bytes '+start+'-'+(stop-1)+'/'+total||
     etag!==undefined&&tag!==etag){
   await r.body?.cancel()
   throw Error('原片区间响应无效或文件已变更')
  }
  etag=tag
  const b=await r.arrayBuffer()
  guard(b.byteLength===stop-start)
  meta.requests++
  meta.readBytes+=b.byteLength
  meta.maxRequest=Math.max(meta.maxRequest,b.byteLength)
  return b
 }
 return async range=>{
  const {start,stop}=range
  guard(integer(start)&&integer(stop)&&start>=0&&stop<=total&&stop>start&&stop-start<=MAX_BYTES)
  meta.maxWindow=Math.max(meta.maxWindow,stop-start)
  if(stop-start<=NATIVE_BLOCK)return part(start,stop)
  const out=new Uint8Array(stop-start)
  for(let i=start;i<stop;i+=NATIVE_BLOCK){
   out.set(new Uint8Array(await part(i,Math.min(stop,i+NATIVE_BLOCK))),i-start)
  }
  return out.buffer
 }
}
