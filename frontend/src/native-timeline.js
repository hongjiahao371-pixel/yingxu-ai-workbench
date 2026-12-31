import {validMatte} from './native-matte.js'
import {compactIndex} from './native-packets.js'

// Source provenance follows each decoded frame, never a mutable "current shot".
const info=new WeakMap()
export function attachSource(frame,recipe,sourceId,pts,expected){
 if(recipe.ids[frame.timestamp]!==sourceId||!Number.isSafeInteger(pts)||pts!==expected)throw Error('原片展示帧不匹配')
 info.set(frame,{recipe,sourceId,pts})
}
export const sourceOf=frame=>info.get(frame)
export function nativeCandidate(catalog,item,media){
 const r=catalog?.clips?.[item.source]
 const first=item.offset||0,end=first+item.end-item.start
 if(!r||item.kind!=='video'||media.forceProxy||item.protected?.length||item.protected===true||
   first<0||end>r.ids.length||end>r.matrices.length||r.color?.masks?.some(m=>m.subject&&!validMatte(m.subject)))return null
 return r
}
export function catalogFor(pid,version){
 const ctl=new AbortController(),cache=new Map()
 const state={clips:{},version,close(){ctl.abort();cache.clear()}}
 async function json(url){
  const u=new URL(url,location.origin)
  if(u.origin!==location.origin)throw Error('只能使用本项目媒体')
  const res=await fetch(u,{signal:ctl.signal,redirect:'error'})
  if(!res.ok)throw Error('原片索引暂不可用')
  return res.json()
 }
 state.ready=json('/api/projects/'+pid+'/layers/native').then(plan=>{
  if(plan.version!==version||ctl.signal.aborted)return 0
  state.clips=plan.clips
  return Object.keys(state.clips).length
 }).catch(()=>0)
 state.packets=async (recipe,first,end)=>{
  const {id,ids,indexUrl}=recipe
  let holder=cache.get(id)
  if(!holder){
   holder=json(indexUrl).then(index=>{
    if(index.id!==id||!index.supported||!index.packets?.length||index.packets.length>540000)throw Error('原始媒体不可直读')
    if(index.packets.length>90000)cache.delete(id)
    return index
   }).catch(e=>{cache.delete(id);throw e})
   if(cache.size>=6)cache.delete(cache.keys().next().value)
   cache.set(id,holder)
  }else{cache.delete(id);cache.set(id,holder)}
  const index=await holder
  if(recipe.sourceFps&&Math.abs(recipe.sourceFps-index.fps)>.001)throw Error('原始媒体帧率已改变')
  return {id,ids,index:compactIndex(index,ids,first,end)}
 }
 return state
}

// A single fresh worker for the next cold start. No source has been opened,
// no frame decoded and no video texture allocated until a real request.
let spare,expiry
export function reserveModule(){
 if(spare||!globalThis.VideoDecoder||document.hidden)return
 try{
  spare=new Worker(new URL('./play-feed.worker.js',import.meta.url),{type:'module'})
  spare.onerror=dropModule
  expiry=setTimeout(dropModule,18000)
 }catch{dropModule()}
}
export function dropModule(){
 clearTimeout(expiry)
 if(spare){spare.terminate();spare=null}
}
export function workerFor(native){
 if(native)return new Worker(new URL('./native-feed.worker.js',import.meta.url),{type:'module'})
 if(!spare)return new Worker(new URL('./play-feed.worker.js',import.meta.url),{type:'module'})
 const w=spare;spare=null;clearTimeout(expiry);return w
}
