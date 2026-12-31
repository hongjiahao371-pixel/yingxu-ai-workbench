// Exact mask frame addressing avoids drift between independent HTML players.
// Input is exclusively the workbench's single-track, constant-rate AVC file
// (non-fragmented, no reordered frames). Reject other MP4 layouts.
export function unpackMatte(bytes,frames){
 const fail=()=>{throw Error('主体蒙版轨道不完整，无法逐帧对齐')}
 if(!Number.isInteger(frames)||frames<1||frames>900)fail()
 const v=new DataView(bytes),n=p=>v.getUint32(p)
 function box(parent,name,skip=0,optional=false){
  let p=parent.start+skip
  while(p+8<=parent.end){
   const size=n(p),kind=String.fromCharCode(...new Uint8Array(bytes,p+4,4))
   if(size<8||p+size>parent.end)fail()
   if(name===kind)return {start:p+8,end:p+size}
   p+=size
  }
  if(!optional)fail()
 }
 const list=['moov','trak','mdia','minf','stbl'].reduce((b,key)=>box(b,key),{start:0,end:v.byteLength})
 if(box(list,'ctts',0,true))fail()
 const avc=box(box(box(list,'stsd'),'avc1',8),'avcC',78)
 const description=new Uint8Array(bytes,avc.start,avc.end-avc.start)
 const codec='avc1.'+[...description.slice(1,4)].map(v=>v.toString(16).padStart(2,'0')).join('')
 const sizes=box(list,'stsz').start,common=n(sizes+4)
 if(n(sizes+8)!==frames)fail()
 const key=box(list,'stss',0,true)?.start,keys=new Set()
 if(key){
  if(n(key+4)>frames)fail()
  for(let i=0;i<n(key+4);i++)keys.add(n(key+8+i*4))
 }
 const layout=box(list,'stsc').start,chunks=box(list,'stco').start
 const samples=[]
 if(n(chunks+4)>frames||n(layout+4)>frames||n(layout+8)!==1)fail()
 for(let j=0,row=0;j<n(chunks+4);j++){
  let pos=n(chunks+8+j*4)
  if(row+1<n(layout+4)&&j+1===n(layout+20+12*row))row++
  for(let k=0;k<n(layout+12+12*row);k++){
   const i=samples.length,size=common||n(sizes+12+4*i)
   if(!size||i>=frames||pos+size>v.byteLength)fail()
   samples.push({type:!key||keys.has(i+1)?'key':'delta',data:new Uint8Array(bytes,pos,size)})
   pos+=size
  }
 }
 if(samples.length!==frames)fail()
 return {samples,description,codec}
}

export async function decodeMatte(subject,signal){
 if(!window.VideoDecoder)throw Error('当前浏览器缺少 WebCodecs，无法同步主体蒙版')
 const url=new URL(subject.url,location.href)
 if(url.origin!==location.origin)throw Error('主体蒙版应来自本地工程')
 const res=await fetch(url,{signal})
 if(!res.ok)throw Error('主体蒙版读取失败，请检查工程资源')
 const {frames}=subject,{samples,codec,description}=unpackMatte(await res.arrayBuffer(),frames)
 const images=[]
 // Keep full matte resolution on short clips and cap memory at 90 MiB per
 // mask on longer clips. The saved/exported source is always untouched.
 let width,height,ctx,error
 const decoder=new VideoDecoder({
  output(frame){
   try{
    if(error||signal.aborted)return
    const i=frame.timestamp
    if(!ctx){
     const scale=Math.min(1,Math.sqrt(90*1024*1024/(frames*frame.displayWidth*frame.displayHeight)))
     width=Math.round(scale*frame.displayWidth);height=Math.round(scale*frame.displayHeight)
     ctx=new OffscreenCanvas(width,height).getContext('2d',{willReadFrequently:true})
    }
    ctx.drawImage(frame,0,0,width,height)
    const arr=ctx.getImageData(0,0,width,height).data,alpha=new Uint8Array(width*height)
    for(let j=0;j<alpha.length;j++)alpha[j]=arr[j*4]
    images[i]=alpha
   }catch(e){error=e}
   finally{frame.close()}
  },
  error:e=>{error=e}
 })
 try{
  decoder.configure({codec,description,hardwareAcceleration:'prefer-software'})
  for(let i=0;i<frames;i++){
   while(decoder.decodeQueueSize>8&&!error&&!signal.aborted)await new Promise(r=>setTimeout(r,4))
   signal.throwIfAborted()
   if(error)throw error
   decoder.decode(new EncodedVideoChunk({...samples[i],timestamp:i}))
  }
  await decoder.flush()
  if(error)throw error
  if(samples.some((_,i)=>!images[i]))throw Error('主体蒙版解码有缺帧')
  return {images,width,height}
 }finally{if(decoder.state!=='closed')decoder.close()}
}
