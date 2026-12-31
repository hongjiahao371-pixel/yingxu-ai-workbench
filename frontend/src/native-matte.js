// Each stream, even a second trim of the same shot, owns its own short window.
// Use the graded plate's frame number here, never the original camera PTS.
const state=Symbol('matte')
const spawn=()=>new Worker(new URL('./native-matte.worker.js',import.meta.url),{type:'module'})
const inRange=(s,n)=>n>=s.offset&&n<s.offset+s.frames

export function validMatte(s){
 return !!s&&Number.isInteger(s.width)&&Number.isInteger(s.height)&&s.width>0&&s.height>0&&
  s.width<=8192&&s.height<=8192&&s.width*s.height<=4096*2160&&
  Number.isInteger(s.frames)&&s.frames>0&&s.frames<=900&&
  Number.isInteger(s.offset)&&s.offset>=0&&s.offset<=100000000&&
  typeof s.token==='string'&&/^[0-9a-f]{16,64}$/.test(s.token)&&
  typeof s.url==='string'&&/^\/api\/projects\/[a-zA-Z0-9_-]+\/layers\/files\/color55\/subject-[0-9a-f]{16,64}$/.test(s.url)&&
  s.url.endsWith('-'+s.token)
}

export function openMatte(source,begin,end,failed,record={},worker=spawn){
 const masks=source?.color?.masks
 if(!masks?.some(m=>m.subject&&m.enabled!==false))return null
 const tracks=[],slots=masks.map(m=>{
  const s=m.subject
  if(!s||m.enabled===false)return -1
  if(!validMatte(s))throw Error('主体帧索引无效')
  const i=tracks.findIndex(t=>t.url===s.url&&t.offset===s.offset&&t.frames===s.frames&&t.width===s.width&&t.height===s.height)
  return i<0?tracks.push(s)-1:i
 })
 if(tracks.length>3)throw Error('主体图层过多')
 const stats=record.matte={sizes:tracks.map(s=>[s.width,s.height]),bytes:0,decoded:0,uploaded:0,
  heldBytes:0,peakBytes:0,reused:0,workers:0}
 const limit=Math.max(3,Math.min(7,Math.floor(64*1024**2/tracks.reduce((v,s)=>v+s.width*s.height,0))))
 const entries=new Map(),lanes=[],free=[]
 const recipe={...source,[state]:{tracks,slots,entries,stats}}
 let closed=false
 function close(){
  if(closed)return
  closed=true
  for(const lane of lanes)lane.w.terminate()
  lanes.length=free.length=0
  entries.clear();stats.heldBytes=0
 }
 function reject(e){
  if(closed)return
  close();failed(e)
 }
 function newLane(){
  const lane={w:worker(),task:null}
  lanes.push(lane);stats.workers=lanes.length
  lane.w.onerror=e=>reject(Error(e.message||'主体解码服务不可用'))
  lane.w.onmessage=({data})=>{
   if(closed)return
   const task=lane.task
   if(!task||data.id!==task.id)return reject(Error('主体帧编号不匹配'))
   lane.task=null
   if(entries.get(task.id)===task){
    const {w,h}=task
    if(data.error||!(data.pixels instanceof Uint8Array)||data.pixels.length!==w*h)
     return reject(Error(data.error||'主体帧损坏'))
    task.pixels=data.pixels
    stats.bytes+=data.bytes;stats.decoded++
    stats.heldBytes+=w*h;stats.peakBytes=Math.max(stats.peakBytes,stats.heldBytes)
   }
   pump()
  }
  return lane
 }
 function pump(){
  try{
   for(const task of entries.values()){
    if(task.sent)continue
    let lane=lanes.find(l=>!l.task)
    if(!lane){
     if(lanes.length>=Math.min(4,tracks.length+1))return
     lane=newLane()
    }
    const {id,w,h,path}=task
    const i=free.findIndex(buf=>buf.length===w*h)
    const reuse=i<0?undefined:free.splice(i,1)[0]
    if(reuse)stats.reused++
    lane.task=task;task.sent=true
    lane.w.postMessage({id,w,h,path,reuse},reuse?[reuse.buffer]:[])
   }
  }catch(e){reject(e)}
 }
 function request(low,high){
  if(closed)return
  low=Math.max(begin,low);high=Math.min(high,end,low+limit)
  for(const [id,t] of entries){
   if(t.n>=low&&t.n<high)continue
   entries.delete(id)
   if(t.pixels){
    stats.heldBytes-=t.pixels.length
    if(free.length<tracks.length)free.push(t.pixels)
   }
  }
  for(let n=low;n<high;n++)tracks.forEach((s,i)=>{
   const id=n*3+i
   if(!entries.has(id)&&inRange(s,n))entries.set(id,{
    id,n,key:{},w:s.width,h:s.height,path:s.url+'/frames/'+(n-s.offset)
   })
  })
  pump()
 }
 function ready(n){
  return !closed&&n>=begin&&n<end&&tracks.every((s,i)=>!inRange(s,n)||entries.get(n*3+i)?.pixels)
 }
 return {recipe,request,ready,close}
}

export function matteFrame(recipe,n){
 const s=recipe[state]
 if(!s){
  if(recipe.color?.masks?.some(m=>m.subject&&m.enabled!==false))throw Error('主体解码未初始化')
  return null
 }
 const frames=s.tracks.map((track,i)=>{
  if(!inRange(track,n))return null
  const t=s.entries.get(n*3+i)
  if(!t?.pixels)throw Error('主体与原片未同步')
  return t
 })
 // -1 is a geometric mask. -2 is a zero matte (one if inverted), matching
 // the CPU compositor outside the subject's tracked interval.
 return {frames,stats:s.stats,slots:s.slots.map(i=>i>=0&&!frames[i]?-2:i)}
}
