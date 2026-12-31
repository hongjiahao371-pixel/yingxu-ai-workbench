// Read only the AVC index and the compressed bytes needed for the next
// few pictures. No media bytes are referenced by the index after parsing.
export const BLOCK=2*1024*1024
const HEADER=32768,MAX_INDEX=8*1024*1024,MAX_SAMPLE=16*1024*1024
function check(test){if(!test)throw Error('媒体索引或范围无效，使用兼容播放')}
function code(v,n){return String.fromCharCode(...new Uint8Array(v.buffer,v.byteOffset+n,4))}
function bounds(v,p,limit){
 let size=v.getUint32(p),head=8
 if(size===1){size=Number(v.getBigUint64(p+8));head=16}
 if(size===0)size=limit-p
 check(Number.isSafeInteger(size)&&size>=head&&p+size<=limit)
 return {start:p+head,end:p+size,kind:code(v,p+4)}
}
export function indexAVC(buffer,count,total){
 const v=new DataView(buffer),u=n=>v.getUint32(n)
 check(Number.isSafeInteger(count)&&count>0&&count<=216000)
 function box(parent,name,skip=0,optional=false){
  for(let i=parent.start+skip;i+8<=parent.end;){
   const b=bounds(v,i,parent.end)
   if(b.kind===name)return b
   i=b.end
  }
  check(optional)
 }
 const root={start:0,end:v.byteLength}
 const list=['moov','trak','mdia','minf','stbl'].reduce((b,k)=>box(b,k),root)
 const avc=box(box(box(list,'stsd'),'avc1',8),'avcC',78)
 check(avc.end-avc.start>=7&&!box(list,'ctts',0,true))
 const description=new Uint8Array(buffer,avc.start,avc.end-avc.start).slice()
 const codec='avc1.'+[...description.slice(1,4)].map(x=>x.toString(16).padStart(2,'0')).join('')
 const time=box(list,'stts')
 check(time.start+16<=time.end&&u(time.start+4)===1&&u(time.start+8)===count&&u(time.start+12)>0)
 const sizes=box(list,'stsz'),length=u(sizes.start+4)
 check(sizes.start+12+(length?0:4*count)<=sizes.end&&u(sizes.start+8)===count)
 const tab=(b,stride)=>{
  const size=u(b.start+4)
  check(size>0&&size<=count&&b.start+8+size*stride<=b.end)
  return {size,at:i=>b.start+8+i*stride}
 }
 const sync=box(list,'stss',0,true),keys=new Set()
 if(sync){
  const t=tab(sync,4)
  for(let i=0;i<t.size;i++){const k=u(t.at(i));check(k>=1&&k<=count);keys.add(k)}
  check(keys.has(1))
 }
 const layout=tab(box(list,'stsc'),12),short=box(list,'stco',0,true)
 const chunks=tab(short||box(list,'co64'),short?4:8),samples=[]
 check(u(layout.at(0))===1)
 let last=0
 for(let j=0,row=0;j<chunks.size;j++){
  if(row+1<layout.size&&j+1===u(layout.at(row+1)))row++
  let pos=short?u(chunks.at(j)):Number(v.getBigUint64(chunks.at(j)))
  const a=layout.at(row),n=u(a+4)
  check(n>0&&n<=count&&pos>=last&&u(a+8)===1)
  for(let k=0;k<n;k++){
   const i=samples.length
   check(i<count)
   const size=length||u(sizes.start+12+4*i)
   check(size>0&&size<=MAX_SAMPLE&&pos+size<=total)
   samples.push({type:!sync||keys.has(i+1)?'key':'delta',start:pos,end:pos+size})
   pos+=size
  }
  last=pos
 }
 check(samples.length===count)
 return {codec,description,samples}
}

export function windowFor(samples,index,end,limit=BLOCK){
 check(index>=0&&index<end&&end<=samples.length)
 const start=samples[index].start
 let until=index+1
 while(until<end&&until-index<24&&samples[until].end-start<=limit)until++
 return {start,stop:samples[until-1].end,until}
}
export function rangeReader(url,stats,send){
 let total=0,etag
 async function read(start,stop){
  check(Number.isSafeInteger(start)&&Number.isSafeInteger(stop)&&start>=0&&stop>start&&stop-start<=BLOCK)
  const r=await fetch(url,{headers:{Range:'bytes='+start+'-'+(stop-1)},cache:'no-store'})
  const parsed=/^bytes (\d+)-(\d+)\/(\d+)$/.exec(r.headers.get('content-range')||'')
  if(r.status!==206||!parsed){await r.body?.cancel();throw Error('当前视频无法分段读取')}
  const tag=r.headers.get('etag')
  if(!total){total=+parsed[3];etag=tag;stats.bytes=total}
  check(total===+parsed[3]&&Number.isSafeInteger(total)&&etag===tag&&+parsed[1]===start&&+parsed[2]+1===Math.min(total,stop))
  const bytes=await r.arrayBuffer()
  check(bytes.byteLength===+parsed[2]-start+1)
  stats.readBytes+=bytes.byteLength
  stats.requests++
  stats.maxRequest=Math.max(stats.maxRequest,bytes.byteLength)
  return bytes
 }
 async function span(start,stop){
  if(stop-start<=BLOCK)return read(start,stop)
  const block=new Uint8Array(stop-start)
  for(let p=start;p<stop;p+=BLOCK)block.set(new Uint8Array(await read(p,Math.min(p+BLOCK,stop))),p-start)
  return block.buffer
 }
 async function open(count){
  let pos=0
  for(let n=0;n<32;n++){
   const buffer=await read(pos,pos+HEADER)
   const v=new DataView(buffer)
   for(let p=0;p+16<=buffer.byteLength;){
    const b=bounds(v,p,total-pos)
    if(b.kind==='moov'){
     check(b.end-p<=MAX_INDEX)
     const index=b.end<=buffer.byteLength?buffer.slice(p,b.end):await span(pos+p,pos+b.end)
     stats.indexBytes=index.byteLength
     return indexAVC(index,count,total)
    }
    p=b.end
    if(p+16>buffer.byteLength){pos+=p;break}
   }
   check(pos<total&&buffer.byteLength>=16)
  }
  throw Error('找不到视频索引')
 }
 return {open,async window(samples,index,end){
  const w=windowFor(samples,index,end)
  w.data=await span(w.start,w.stop)
  stats.maxWindow=Math.max(stats.maxWindow,w.data.byteLength)
  send()
  return w
 }}
}
