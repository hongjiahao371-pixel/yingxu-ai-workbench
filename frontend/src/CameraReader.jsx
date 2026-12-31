import React,{useState,useEffect,useMemo,useRef} from 'react'
import {createPortal} from 'react-dom'
import {X,Play,Pause,ChevronLeft,ChevronRight,Aperture,CornerDownRight} from 'lucide-react'
import {readCamera,mappedUses,nearestUse} from './camera-reader.js'
import './camera-reader.css'

async function json(url,signal){
 const r=await fetch(url,{signal})
 if(!r.ok)throw Error('读取素材索引失败 '+r.status)
 return r.json()
}
const limit=(i,n)=>Math.max(0,Math.min(n-1,Math.round(Number(i)||0)))
function Deck({meta,video,frame,doc,seek,close}){
 const canvas=useRef(null),source=meta.maps?.[video?.source]?.ids?.[(video?.offset||0)+frame-video?.start]??0
 const [pos,set]=useState(source),[cmd,run]=useState({n:source,play:false}),[status,state]=useState('读取中')
 const [error,fail]=useState(meta.supported?'':meta.note||'不支持此封装')
 const [field,edit]=useState(null),ref=useRef(null)
 const uses=useMemo(()=>mappedUses(doc.items,meta.maps),[doc.items,meta])
 const use=nearestUse(uses,pos,frame)
 const isPlaying=status==='播放中'||(status==='读取中'&&cmd.play)
 function go(n,play=false,delay=0){
  n=limit(n,meta.frames);edit(null);set(n);state('读取中');run({n,play,delay})
 }
 const current=()=>Number(canvas.current?.dataset.frame??pos)
 function toggle(){
  if(isPlaying){const n=current();set(n);run({n,hold:true});state('已暂停')}
  else go(pos>=meta.frames-1?0:pos,true)
 }
 useEffect(()=>{
  if(error||cmd.hold)return
  const a=new AbortController()
  const id=setTimeout(()=>readCamera(meta,canvas.current,cmd.n,cmd.play,a.signal,(n,last)=>{
   if(a.signal.aborted)return
   set(n);state(last?'已定位':'播放中')
  }).catch(e=>{if(!a.signal.aborted)fail(e.message)}),cmd.delay||0)
  return ()=>{clearTimeout(id);a.abort()}
 },[cmd,meta,error])
 useEffect(()=>{
  if(!error&&isPlaying){
   const vis=()=>{if(document.hidden)toggle()}
   document.addEventListener('visibilitychange',vis)
   return ()=>document.removeEventListener('visibilitychange',vis)
  }
 },[isPlaying,error])
 return <>
  <div className="cm58-info"><b>{error?'兼容播放':'原片直读'}　{meta.codec?.split('.')[0]}</b>
   <span>{meta.width} × {meta.height}　{Number(meta.fps||0).toFixed(2)} fps　{meta.depth} bit{meta.bFrames?'　B 帧':''}</span>
   <span>未调色 · 无遮挡 · 静音</span></div>
  <div className="cm58-view">{error?<video playsInline controls muted src={meta.url}/>:<canvas ref={canvas} width={meta.width} height={meta.height} aria-label="源帧"/>}</div>
  {error?<p>已切换浏览器兼容播放，无法逐帧关联。{error}</p>:<>
   <input aria-label="源片进度" type="range" min="0" max={meta.frames-1} value={pos} onChange={e=>go(e.target.value,false,55)}/>
   <div className="cm58-controls">
    <button title="上一源帧" disabled={!pos} onClick={()=>go(pos-1)}><ChevronLeft/></button>
    <button title={isPlaying?'暂停原片':'播放原片'} onClick={toggle}>{isPlaying?<Pause/>:<Play/>}</button>
    <button title="下一源帧" disabled={pos===meta.frames-1} onClick={()=>go(pos+1)}><ChevronRight/></button>
    <form onSubmit={e=>{e.preventDefault();go(ref.current.value);ref.current.blur()}}>
     <input aria-label="原片帧号" type="number" ref={ref} min="0" max={meta.frames-1} value={field??pos} onChange={e=>edit(e.target.value)} onBlur={()=>edit(null)}/>
     <span> / {meta.frames-1} 帧</span>
    </form>
    <span role="status">{status}</span>
    <button className="cm58-back" disabled={!use||status==='读取中'||isPlaying} onClick={()=>{seek(use.i);close()}}><CornerDownRight/>{use?(use.delta?'最近引用 · 相距 '+use.delta+' 帧':'回到时间线')+'　#'+use.i:'未引用'}</button>
   </div>
  </>}
 </>
}
export default function CameraReader({pid,video,frame,doc,seek,close}){
 const base='/api/projects/'+pid+'/layers/camera'
 const [all,list]=useState([]),[id,choose]=useState(''),[meta,open]=useState(null),[err,warn]=useState('')
 useEffect(()=>{
  const a=new AbortController()
  json(base,a.signal).then(({sources})=>{
   if(!sources.length)throw Error('工程尚未关联相机原片')
   list(sources);choose((sources.find(i=>i.keys.includes(video?.source))||sources[0]).id)
  }).catch(e=>{if(!a.signal.aborted)warn(e.message)})
  return ()=>a.abort()
 },[base,video?.source])
 useEffect(()=>{
  if(!id)return
  const a=new AbortController()
  open(null);warn('')
  json(base+'/'+encodeURIComponent(id)+'/index',a.signal).then(data=>{if(!a.signal.aborted)open(data)}).catch(e=>{if(!a.signal.aborted)warn(e.message)})
  return ()=>a.abort()
 },[base,id])
 useEffect(()=>{
  const key=e=>{if(e.key==='Escape'){e.preventDefault();close()}}
  window.addEventListener('keydown',key)
  return ()=>window.removeEventListener('keydown',key)
 },[close])
 return createPortal(<div className="cm58" onKeyDown={e=>{e.stopPropagation();if(e.key==='Escape')close()}}>
  <section role="dialog" aria-modal="true" aria-label="源监视器">
   <header><Aperture/><strong>源监视器</strong>
    <select aria-label="相机素材" autoFocus value={id} onChange={e=>choose(e.target.value)}>{all.map(i=><option key={i.id} value={i.id}>{i.name}　{(i.bytes/1048576).toFixed(1)} MB</option>)}</select>
    <button title="关闭源监视器" onClick={close}><X/></button>
   </header>
   {meta&&meta.id===id?<Deck key={id} {...{meta,video,frame,doc,seek,close}}/>:<p>{err||'正在读取原片索引…'}</p>}
  </section>
 </div>,document.body)
}
