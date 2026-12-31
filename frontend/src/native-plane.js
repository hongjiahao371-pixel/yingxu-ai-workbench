import {attachSource} from './native-timeline.js'

// Start host processing ahead of the playhead. There is no rendered clip
// cache: cancellation, revision changes and replay discard the entire window.
export function liveWindow(catalog,main,stats,fps){
 let launchAt=-1,reserveUntil=-1
 const subjects=main.filter(i=>catalog.clips[i.source]?.color?.masks?.some(m=>m.subject&&m.enabled!==false))
 const reserve=n=>n<=reserveUntil
 const jobs=new Map()
 const logs=stats.planes=[]
 function close(item){
  const job=jobs.get(item)
  if(!job)return
  jobs.delete(item);job.worker.terminate()
  for(const plane of job.pictures.values())if(plane.close)job.memory.drop(plane)
  job.pictures.clear()
 }
 function start(item,r,n){
  const first=item.offset||0,end=first+item.end-item.start
  const worker=new Worker(new URL('./native-plane.worker.js',import.meta.url),{type:'module'})
  const row={id:item.id,source:item.source,type:r.screenUrl?'screen':r.artKind,opened:n,buffered:0}
  const job={worker,pictures:new Map(),row,first,end,recipe:r,high:first}
  const t=performance.now()
  jobs.set(item,job);logs.push(row)
  const fail=e=>{
   row.error=e.message;job.done=true
   if(job.fail)job.fail(e)
   else close(item)
  }
  worker.onerror=e=>fail(Error(e.message||'图层处理失败'))
  worker.onmessage=({data})=>{
   if(jobs.get(item)!==job){data.frame?.close();return}
   if(data.error)return fail(Error(data.error))
   if(data.buffered){
    Object.assign(row,data)
    if(!row.firstMs)row.firstMs=performance.now()-t
    if(data.complete){row.bufferMs=performance.now()-t;job.done=true}
    return
   }
   const {frame,plane,sourceId,sourcePts}=data
   if(frame){
    // Source PTS was read from the input stream prior to privacy processing.
    if(!Number.isSafeInteger(sourcePts)||sourcePts<0||sourceId!==r.ids[frame.timestamp]||
       (job.lastId!=null&&(job.lastId<sourceId?sourcePts<=job.lastPts:sourcePts!==job.lastPts))){
     frame.close();fail(Error('屏幕源时间戳无效'));return
    }
    job.lastId=sourceId;job.lastPts=sourcePts
    attachSource(frame,r,sourceId,sourcePts,sourcePts)
    job.memory.add(frame);job.pictures.set(frame.timestamp,frame)
    const rec=job.record
    rec.decoded++;rec.peak=Math.max(rec.peak,job.pictures.size)
    if(!rec.readyMs)rec.readyMs=performance.now()-job.began
   }else{
    plane.key={}
    for(let k=plane.n;k<plane.until;k++)job.pictures.set(k,plane)
   }
  }
  worker.postMessage({url:r.screenUrl||r.artUrl,source:!!r.screenUrl,ids:r.ids,first,end})
 }
 function advance(n){
  let active=0,buffered=0
  for(const [item,job]of jobs){
   if(item.end<=n){close(item);continue}
   buffered+=job.row.total||0
   if(!job.done)active++
  }
  if(!main.length||active>=2||jobs.size>=7||buffered>224*1024**2)return
  for(const i of main){
   if(i.start<=n+fps*2.1||i.start>n+fps*33||jobs.has(i))continue
   const r=catalog.clips?.[i.source]
   if(!(r?.screenUrl||r?.artUrl)||i.protected===true||i.protected?.length||i.hidden)continue
   if(logs.some(x=>x.id===i.id))continue
   // Opening an NVENC context can pause a WebCodecs hardware decoder.
   // Temporarily reserve a few extra frames before starting that work.
   // Never run a new host job over full-resolution subject processing.
   if(r.screenUrl){
    if(subjects.some(c=>c.end>n&&c.start<n+fps*1.5))return
    if(launchAt<0){
     launchAt=n+Math.ceil(.35*fps)
     reserveUntil=launchAt+Math.ceil(1.2*fps)
     return
    }
    if(n<launchAt)return
    launchAt=-1
   }
   try{start(i,r,n)}catch{close(i)}
   break
  }
 }
 function take(item,fail,memory,record){
  const job=jobs.get(item)
  if(!job)return null
  const {pictures,row,end,worker,recipe}=job
  // Don't commit to a shot that cannot stay ahead of the audio clock.
  if(!job.done&&(recipe.artUrl||row.buffered<(end-job.first)*.9)){
   row.deferred=true;close(item);return null
  }
  Object.assign(job,{fail,memory,record,began:performance.now()})
  let low=job.first
  function request(a,b){
   low=a
   for(const [n,img]of pictures)if(n<low){
    if(img.close)memory.drop(img)
    pictures.delete(n)
   }
   const high=Math.min(b,end,recipe.artUrl?low+4:end)
   if(high>job.high){job.high=high;worker.postMessage({high})}
  }
  function frame(t){return pictures.get(t)}
  const dispose=()=>close(item)
  if(recipe.artUrl)return {request,ready:n=>pictures.has(n),frame,close:dispose}
  return {
   request(n,d){
    const a=Math.max(0,n-item.start)+job.first
    request(a,a+d)
   },
   ready:()=>pictures.has(low),burst:()=>pictures.has(Math.min(end-1,low+2)),
   frame:n=>frame(n-item.start+job.first),close:dispose
  }
 }
 return {advance,take,reserve,close(){for(const item of jobs.keys())close(item)}}
}
