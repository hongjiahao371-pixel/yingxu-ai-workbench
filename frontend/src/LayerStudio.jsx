import {createJump} from './seek-burst.js'
import {catalogFor,reserveModule,dropModule} from './native-timeline.js'
import {dragRuler} from './seek-scrub.js'
import {OriginPanel} from './OriginPanel.jsx'
import ColorStudio from './ColorStudio.jsx'
import React,{useCallback,useEffect,useLayoutEffect,useMemo,useRef,useState} from 'react'
import {Play,Pause,Layers3,Volume2,VolumeX,LockKeyhole,Unlock,Eye,EyeOff,ChevronLeft,ChevronRight,Scissors,Undo2,Redo2,Download,Check,RefreshCw,Plus,Minus,Type,Video,Music2,AudioLines,Mic,Circle,Sparkles,Trash2,Magnet,Maximize2,Minimize2,Tag,X,PictureInPicture2,Palette,FolderOpen,Focus,ScanLine} from 'lucide-react'
import {clamp,activeAt,clock,dbGain,fraction,rulerStep,snapDelta,fitSize,findSection,moveAndDuck,activeBox,overlayOpacity,ringArc,pictureUrl,placeShot,videoSpans,stackClips,cropStyle} from './layer-time.js'
import './layer-studio.css'
import CameraReader from './CameraReader.jsx'
import {warmMonitor,discardWarm,playMonitor} from './play-monitor.js'
import './play-monitor.css'
import {PanelArt,PanelEditor,MotionEditor,newPanel} from './LayerEffects.jsx'
import TimelineTools,{useTimelineSelection,commitTimeline,groupDrag,separateLanes} from './TimelineTools.jsx'

const lanes={
 caption:['字幕',Type,'#e8bc69'],label:['图注',Tag,'#d8a0ec'],ring:['标记',Circle,'#58d9c5'],
 overlay:['叠加',PictureInPicture2,'#eea6ca'],grade:['调色',Palette,'#e9ae80'],video:['画面',Video,'#82b5fa'],
 voice:['口播',Mic,'#76d7ad'],music:['音乐',Music2,'#ad9bf6'],fx:['音效',AudioLines,'#ec9978']
}
const audioKind=k=>['voice','music','fx'].includes(k)
const visual=k=>['caption','label','ring','overlay'].includes(k)
const geometry=k=>k==='overlay'||k==='ring'
const uid=()=>'l'+crypto.randomUUID().replaceAll('-','')
const uniqueLane=k=>['video','voice','caption','grade'].includes(k)
const titleOf=i=>i.text||i.name||lanes[i.kind][0]
const fieldNames={text:'文字',size:'字号 / 线宽',start:'入点',end:'出点',x:'水平位置',y:'垂直位置',gain:'增益',offset:'源入点',w:'宽',h:'高',focus:'强调词',color:'颜色',accent:'强调色',hidden:'可见 / 静音',locked:'锁定',source:'素材',track:'逐帧轨迹',arcs:'可见弧段',rotation:'旋转',z:'叠放顺序',fadeIn:'淡入',fadeOut:'淡出',opacity:'不透明度',saturation:'饱和度',contrast:'对比度',brightness:'亮度'}
Object.assign(fieldNames,{panel:'卡片组件',keyframes:'关键帧',background:'图注底色'})
function Tool({i:Icon,t,children,className='',...p}){
 return <button type="button" title={t} aria-label={t} className={(children?'':'ls-square ')+className} {...p}>{Icon&&<Icon size={15} strokeWidth={1.8}/>}{children}</button>
}
function mediaStart(i,n,fps){return Math.max(0,(n-i.start+(i.offset||0))/fps)}
function ClipVideo({item,src,frame,fps,playing,select,fail,role,style,delay}) {
 const ref=useRef(null)
 const [wait,setWait]=useState(!!delay)
 useLayoutEffect(()=>{if(!wait)return;const id=setTimeout(()=>setWait(false),delay==='drag'?110:24);return ()=>clearTimeout(id)},[wait,delay,frame])
 const target=mediaStart(item,frame,fps)
 const sync=()=>{
  const v=ref.current
  if(!v)return
  // The default playback start position is legal before metadata. Start
  // decoding at the requested edit point instead of showing video frame 0.
  if(!v.readyState){
   if(!playing&&(role==='main'||role==='seek-preload'))v.currentTime=target+.12/fps
   return
  }
  const t=clamp(target+.12/fps,0,Math.max(0,v.duration-.0001))
  if((!playing&&Math.abs(v.currentTime-t)>.08/fps)||(playing&&Math.abs(v.currentTime-t)>.11&&!v.seeking)){
   v.currentTime=t
  }
  if(playing&&v.paused&&!v.ended)v.play().catch(e=>{if(e.name!=='AbortError')fail('素材无法预览，可切换代理或检查编码格式。')})
  if(!playing&&!v.paused)v.pause()
 }
 useLayoutEffect(sync,[src,wait,frame,playing,item.start,item.offset,fps,role])
 useLayoutEffect(()=>{
  const v=ref.current
  return ()=>{
   // Replacing a node does not guarantee the browser stops its old request.
   // Keep StrictMode remounts and seek-preload promotion intact.
   queueMicrotask(()=>{
    if(!v||v.isConnected)return
    v.pause();v.removeAttribute('src');v.load()
   })
  }
 },[])
 return <video data-role={role} data-clip={item.id} data-offset={item.offset} data-start={item.start} ref={ref} muted src={wait&&delay?undefined:src} playsInline preload="auto" style={style} onLoadedMetadata={sync} onClick={select} onError={e=>role!=='seek-preload'&&e.currentTarget.isConnected&&fail('无法解码「'+titleOf(item)+'」，请检查源文件或切换代理。')}/>
}
function MainDeck({scrubDeck,doc,frame,video,proxy,select,playing,fail,filter}) {
 const spans=useMemo(()=>videoSpans(doc.items),[doc.items])
 const index=spans.findIndex(i=>i.end>frame)
 const [hint,setHint]=useState(null)
 const jump=useMemo(createJump,[])
 const canvas=useRef(),click=useRef(false),dragFrame=useRef(-1)
 useEffect(()=>{if(!playing&&!proxy&&globalThis.VideoDecoder&&globalThis.HTMLVideoElement?.prototype.requestVideoFrameCallback)return jump.warm(spans.map(i=>doc.media[i.source]))},[playing,proxy,spans,doc,jump])
 useLayoutEffect(()=>{
  const flag=e=>{
   const bar=e.target.closest?.('.ls50 .ls-ruler,.ls50 .ls-lane')
   click.current=false;dragFrame.current=-1
   if(e.button||!e.isPrimary||!bar||e.target.closest?.('.ls-block')||playing||proxy||!canvas.current||!globalThis.VideoDecoder||!globalThis.HTMLVideoElement?.prototype.requestVideoFrameCallback)return
   const bb=bar.getBoundingClientRect(),n=clamp(Math.floor((e.clientX-bb.left)*doc.frames/bb.width),0,doc.frames-1)
   const item=spans.find(i=>activeAt(i,n)),m=doc.media[item?.source]
   if(m?.kind!=='video'||m.forceProxy||!m.frames||(hint?.frame===frame&&hint?.item===item)||item===spans[index])return
   click.current=n+1
   jump.begin(item,n,m,m.url)
  }
  document.addEventListener('pointerdown',flag,true)
  return ()=>document.removeEventListener('pointerdown',flag,true)
 },[jump,doc,spans,playing,proxy,frame,index,hint])
 useLayoutEffect(()=>()=>jump.close(),[jump])
 useLayoutEffect(()=>{
  const use=click.current
  click.current=false
  if(use!==frame+1||playing||proxy||!video||!canvas.current)return
  const media=doc.media[video.source]
  if(media.kind!=='video'||media.forceProxy||!media.frames)return
  const v=canvas.current.parentElement.querySelector('video[data-role=main]')
  return jump.run(canvas.current,v,spans[index],frame,media,media.url,doc.fps)
 },[frame,video,doc,playing,proxy,jump])
 useLayoutEffect(()=>{
  const deck=scrubDeck.current
  deck.fps=doc.fps
  const canBurst=m=>!playing&&!proxy&&canvas.current&&globalThis.VideoDecoder&&globalThis.HTMLVideoElement?.prototype.requestVideoFrameCallback&&m?.kind==='video'&&!m.forceProxy&&m.frames
  deck.commit=(n,mode)=>{
   const item=spans.find(s=>activeAt(s,n)),m=doc.media[item?.source]
   if(!canBurst(m))return
   click.current=n+1;dragFrame.current=mode==='drag'?n:-1
   jump.begin(item,n,m,m.url,mode)
  }
  deck.prepare=(n,notify)=>{
   const item=spans.find(s=>activeAt(s,n))
   if(playing||!item||doc.media[item.source].kind!=='video')return null
   const m=doc.media[item.source]
   if(notify&&canBurst(m))return {id:item.id,warm:true,exact:jump.prefetch(item,n,m,m.url,notify)}
   const warm=item!==spans[index]
   setHint(warm?{item,n,proxy,frame}:null)
   return {id:item.id,warm}
  }
  deck.discard=()=>{dragFrame.current=-1;jump.discard();setHint(null)}
  return ()=>{delete deck.prepare;delete deck.discard;delete deck.commit}
 },[doc,frame,proxy,index,spans,playing,scrubDeck,jump])
 useEffect(()=>{
  if(playing)return
  let pending,expiry,last=-1,previous=-Infinity
  const clear=()=>{clearTimeout(pending);clearTimeout(expiry);last=-1;setHint(null)}
  function point(e){
   if(e.buttons||e.pointerType==='touch')return
   const bar=e.target.closest?.('.ls50 .ls-ruler,.ls50 .ls-lane')
   if(!bar){if(last!==-1)clear();return}
   const box=bar.getBoundingClientRect()
   if(!box.width)return
   const n=clamp(Math.floor((e.clientX-box.left)*doc.frames/box.width),0,doc.frames-1)
   if(n===last)return
   const now=performance.now(),delay=now-previous>70?16:42
   previous=now
   clearTimeout(pending);clearTimeout(expiry);last=n
   const item=spans.find(s=>activeAt(s,n))
   if(!item||item===spans[index]){setHint(null);return}
   // A stationary pointer predicts a jump. Fast sweeps don't open a bank
   // of decoders, and expired work is never reused for another document.
   pending=setTimeout(()=>{
    setHint({item,n,proxy,frame})
    expiry=setTimeout(clear,1900)
   },delay)
  }
  document.addEventListener('pointermove',point,{passive:true})
  const commit=()=>{clearTimeout(pending);last=-1}
  document.addEventListener('pointerdown',commit,true)
  window.addEventListener('blur',clear)
  return ()=>{
   clearTimeout(pending);clearTimeout(expiry)
   document.removeEventListener('pointermove',point)
   document.removeEventListener('pointerdown',commit,true)
   window.removeEventListener('blur',clear)
  }
 },[playing,proxy,doc.frames,spans,index,frame])
 if(index<0)return null
 // Retain decoder and buffered frames at a cut. No audio or graphics are baked in.
 const liveHere=activeAt(spans[index],frame)
 // A four-frame insert is too short to initialize the decoder after the first cut.
 // Keep just one extra decoder alive while entering that insert.
 const next=spans[index+1]
 const rush=liveHere&&next&&next.end-next.start<doc.fps*.65&&next.start-frame<doc.fps*2
 const queue=spans.slice(index,index+(!playing?1:rush?3:liveHere?2:1))
 const hovering=!playing&&hint?.frame===frame&&hint.proxy===proxy&&spans.includes(hint.item)&&!queue.includes(hint.item)
 if(hovering)queue.push(hint.item)
 return <>{queue.map(i=>{
  const live=activeAt(i,frame)
  const media=doc.media[i.source],src=pictureUrl(media,proxy)
  const key=i.id+'@'+src
  const style={objectFit:media.fit||'contain',opacity:live?1:0,pointerEvents:live?'auto':'none',filter:live?filter:'none',...cropStyle(live?video?.crop:i.crop,media,doc)}
  const pick=()=>{if(video&&live)select(video.id)}
  const role=live?'main':hovering&&hint.item===i?'seek-preload':'preload'
  return media.kind==='image'?<img key={key} src={src} style={style} data-role={role} onClick={pick} draggable={false}/>:<ClipVideo delay={live&&!playing&&!proxy&&!!globalThis.VideoDecoder&&(dragFrame.current===frame?'drag':click.current===frame+1)} key={key} item={i} frame={live?frame:role==='seek-preload'?hint.n:i.start} src={src} role={role} style={style} fps={doc.fps} playing={live&&playing} select={pick} fail={fail}/>
 })}{video&&!proxy&&!playing&&<canvas data-role="jump" ref={canvas} style={{position:'absolute',inset:0,width:'100%',height:'100%',visibility:'hidden',pointerEvents:'none',objectFit:doc.media[video.source].fit||'contain',filter,...cropStyle(video.crop,doc.media[video.source],doc)}}/>}</>
}

// Audio tracks share a clock. Recreate the schedule only on edits or explicit seeks.
function useSound(doc,playing,frame,muted,seekSerial,fail){
 const audio=useRef(null),nodes=useRef(new Map()),cursor=useRef(frame)
 cursor.current=frame
 const [ready,setReady]=useState(0)
 const unlock=()=>{
  if(!audio.current)audio.current=new AudioContext()
  audio.current.resume().catch(()=>fail('请点击预览区允许浏览器播放声音。'))
 }
 useEffect(()=>()=>{audio.current?.close()},[])
 const buffers=useRef(new Map())
 const sources=useMemo(()=>[...new Set(doc.items.filter(i=>audioKind(i.kind)).map(i=>doc.media[i.source].url))],[doc])
 const signature=JSON.stringify(sources)
 useEffect(()=>{
  const decoder=new OfflineAudioContext(2,1,48000)
  const aborter=new AbortController()
  let stop=false
  const pending=[...sources].filter(s=>!buffers.current.has(s))
  for(const k of buffers.current.keys())if(!sources.includes(k))buffers.current.delete(k)
  const next=async()=>{
   while(!stop&&pending.length){
    const url=pending.shift()
    try{
     const r=await fetch(url,{signal:aborter.signal})
     if(!r.ok)throw Error()
     const b=await decoder.decodeAudioData(await r.arrayBuffer())
     if(!stop){buffers.current.set(url,b);setReady(n=>n+1)}
    }catch(e){if(!stop)fail('一条音轨无法预听，请检查音频文件。')}
   }
  }
  next();next();next()
  return()=>{stop=true;aborter.abort()}
 },[signature])
 const stopNode=entry=>{entry.source.stop();entry.source.disconnect();entry.level.disconnect()}
 useEffect(()=>()=>{for(const a of nodes.current.values())stopNode(a);nodes.current.clear()},[seekSerial,playing])
 useEffect(()=>{
  const ctx=audio.current
  if(!playing||!ctx)return
  const n=cursor.current,keep=new Set()
  for(const item of doc.items){
   if(!audioKind(item.kind)||n>=item.end)continue
   const url=doc.media[item.source].url,b=buffers.current.get(url)
   if(!b)continue
   const k=[item.id,item.start,item.end,item.offset,url].join('|')
   keep.add(k)
   const target=muted||item.hidden?0:dbGain(item.gain)
   if(nodes.current.has(k)){nodes.current.get(k).level.gain.setTargetAtTime(target,ctx.currentTime,.008);continue}
   const offset=mediaStart(item,Math.max(n,item.start),doc.fps)
   if(offset>=b.duration)continue
   const source=ctx.createBufferSource(),level=ctx.createGain()
   source.buffer=b;level.gain.value=target
   source.connect(level).connect(ctx.destination)
   source.start(ctx.currentTime+Math.max(0,item.start-n)/doc.fps,offset,(item.end-Math.max(n,item.start))/doc.fps)
   nodes.current.set(k,{source,level})
  }
  for(const [k,a]of nodes.current)if(!keep.has(k)){stopNode(a);nodes.current.delete(k)}
 },[doc,muted,ready,playing,seekSerial])
 return [unlock,buffers.current,ready,sources.length>buffers.current.size]
}
function marked(i){
 const hits=(i.focus||[]).filter(Boolean)
 let out=[],n=0
 for(const c of i.text){
  const hi=hits.some(word=>i.text.slice(Math.max(0,n-word.length+1),n+word.length).includes(word))
  const last=out.at(-1)
  if(last&&last.hi===hi)last.text+=c
  else out.push({hi,text:c})
  n+=c.length
 }
 return out.map((r,k)=><span key={k} style={{color:r.hi?i.accent:undefined}}>{r.text}</span>)
}
function Monitor({scrubDeck,doc,frame,playing,selected,select,patch,save,fail,busy,seek,proxy,anchor,calibrate,gpuRun,playingGPU,engine}){
 const stage=useRef(),[edge,setEdge]=useState(false)
 const gpuCanvas=useRef()
 const {epoch,update,ready,finish,fallback,warm,catalog}=engine
 const lastResolution=useRef()
 useEffect(()=>{
  reserveModule();document.addEventListener('visibilitychange',dropModule)
  return ()=>{dropModule();document.removeEventListener('visibilitychange',dropModule)}
 },[])
 useEffect(()=>{const node=gpuCanvas.current;return()=>discardWarm(node)},[])
 useEffect(()=>{
  if(gpuRun)return
  const node=gpuCanvas.current
  discardWarm(node)
  if(!warm||playing)return
  // An explicit switch to full resolution is a strong playback intent.
  // Do not speculatively seek at every intermediate drag position.
  const switched=lastResolution.current!==proxy
  lastResolution.current=proxy
  const launch=()=>warmMonitor(node,doc,proxy,frame,catalog)
  if(switched&&!proxy){launch();return}
  const timer=setTimeout(launch,frame===0?120:350)
  return ()=>clearTimeout(timer)
 },[gpuRun,doc,frame,playing,proxy,warm,catalog])
 // Keep the canvas mounted while paused for diagnostics and context reuse.
 // A cut advances the frame, never the effect dependency or decoder generation.
 useEffect(()=>{
  if(gpuRun)return playMonitor(gpuCanvas.current,doc,proxy,frame,{update,ready,finish,fallback,catalog})
 },[gpuRun,doc,proxy,epoch])
 const {width,height,items,fps,media}=doc
 const visible=items.filter(i=>activeAt(i,frame)&&!i.hidden)
 const video=visible.find(i=>i.kind==='video')
 const unit=n=>(n*100/width)+'cqw',k=height/1080
 function start(e,i){
  if(e.button!==0)return
  e.preventDefault();e.stopPropagation();select(i.id)
  if(playing)seek(frame)
  if(i.locked||busy)return
  const el=e.currentTarget,scale=width/stage.current.getBoundingClientRect().width
  el.setPointerCapture(e.pointerId)
  const px=e.clientX,py=e.clientY
  const align=i.id===anchor?.id&&anchor.frame===frame
  const box=align?anchor.box:activeBox(i,frame)
  let value
  el.onpointermove=v=>{
   const dx=(v.clientX-px)*scale,dy=(v.clientY-py)*scale
   if(align){
    calibrate({...anchor,box:[clamp(Math.round(box[0]+dx),0,width),clamp(Math.round(box[1]+dy),0,height),...box.slice(2)]})
    return
   }
   value={x:clamp(Math.round(i.x+dx),0,width),y:clamp(Math.round(i.y+dy),0,height)}
   patch(i,value)
  }
  function finish(v){
   el.onpointermove=el.onpointerup=el.onpointercancel=null
   if(v.type==='pointercancel')patch(null)
   else if(value)save(i,value)
  }
  el.onpointerup=el.onpointercancel=finish
 }
 const filters=visible.filter(i=>i.kind==='grade').map(i=>'brightness('+(1+i.brightness)+') contrast('+i.contrast+') saturate('+i.saturation+')').join(' ')||'none'
 const overlays=items.filter(i=>i.kind==='overlay'&&!i.hidden&&i.end>frame&&i.start<=frame+fps).sort((a,b)=>a.z-b.z)
 const objects=[...overlays,...['ring','label','caption'].flatMap(kind=>visible.filter(i=>i.kind===kind))]
 return <div className="ls-canvas" onDoubleClick={()=>setEdge(v=>!v)}>
  <div ref={stage} className="ls-screen" data-frame={frame} style={{width:'min(100cqw, '+100*width/height+'cqh)',aspectRatio:width+'/'+height}}>
   <canvas className={'ls-stage-gpu'+(playingGPU?' ls-visible':'')} ref={gpuCanvas} aria-label="GPU 时间线合成" onClick={()=>{if(video)select(video.id)}}/>
   {!playingGPU&&<MainDeck {...{scrubDeck,doc,frame,video,proxy,select,playing:playing&&!gpuRun,fail}} filter={filters}/>}
   {objects.map(i=>{
    const shape=geometry(i.kind),live=activeAt(i,frame)
    const size=shape?i.size||0:fitSize(i,width,height)
    const align=i.id===anchor?.id&&anchor.frame===frame
    const [x,y,w,h,rotation]=align?anchor.box:activeBox(i,frame)
    const style={left:fraction(x,width),top:fraction(y,height),color:i.color,fontSize:unit(size),cursor:i.locked?'pointer':'move'}
    let content
    if(shape){
     Object.assign(style,{width:fraction(w,width),height:fraction(h,height),transform:'translate(-50%,-50%) rotate('+rotation+'deg)'})
     if(playingGPU){if(!live)style.pointerEvents='none'}
     else if(i.kind==='ring'){
      const path=ringArc(i.arcs?.[frame-i.start],w,h)
      content=<svg viewBox={'0 0 '+w+' '+h} width="100%" height="100%" overflow="visible"><path d={path} stroke={i.color} strokeWidth={i.size} fill="none" strokeLinecap="round"/></svg>
     }else{
      style.opacity=live?overlayOpacity(i,frame):0
      if(!live)style.pointerEvents='none'
      if(i.panel)content=<PanelArt panel={i.panel}/>
      else {
       const m=media[i.source],src=pictureUrl(m,proxy)
       content=m.kind==='image'?<img src={src} draggable="false"/>:<ClipVideo key={src} src={src} role={live?'overlay':'overlay-preload'} item={i} frame={live?frame:i.start} fps={fps} playing={live&&playing&&!gpuRun} fail={fail}/>
      }
     }
    }else{
     if(i.kind==='label')Object.assign(style,{background:(i.background||'#0B171E')+'E8',padding:unit(14*k)+' '+unit(24*k),borderRadius:unit(16*k),boxShadow:'inset '+unit(6*k)+' 0 '+i.accent})
     else Object.assign(style,{WebkitTextStroke:unit(.18*size)+' #080f12',textShadow:'0 .07em .1em #0009'})
     content=marked(i)
    }
    if(playingGPU)style.opacity=0 // Keep the editing hit targets mounted on pointer capture.
    return <div key={i.id} title={i.locked?'已锁定':titleOf(i)+' · 拖动定位'} className={'ls-object ls-'+i.kind+(selected===i.id&&!playing?' ls-selected':'')+(align?' ls-calibrating':'')} style={style} onPointerDown={e=>start(e,i)}>{content}</div>
   })}
   {edge&&<div className="ls-guide"/>}
  </div>
 </div>
}
const Waveform=React.memo(function Waveform({buffer,offset,length,fps,gain}){
 if(!buffer)return null
 const left=buffer.getChannelData(0),sr=buffer.sampleRate
 const bars=Math.min(600,Math.max(12,Math.floor(80*length/fps)))
 const first=Math.round(offset/fps*sr),stride=length*sr/fps/bars,amp=dbGain(gain)
 let d=''
 for(let j=0;j<bars;j++){
  const end=Math.min(left.length,Math.floor(first+stride*(j+1)))
  let peak=0
  for(let k=Math.floor(first+stride*j);k<end;k+=Math.max(1,Math.round(stride/120)))peak=Math.max(peak,Math.abs(left[k]))
  const h=Math.max(.1,Math.min(10,Math.sqrt(peak*amp)*13))
  d+='M'+j+' '+(10-h).toFixed(1)+'v'+(h*2).toFixed(1)
 }
 return <svg className="ls-wave" aria-hidden="true" viewBox={'0 0 '+bars+' 20'} preserveAspectRatio="none"><path d={d} fill="none" stroke="currentColor" strokeWidth=".8"/></svg>
})
function TrackArea({scrubDeck,doc,frame,select,seek,selected,patch,save,edit,busy,playing,buffers,ready,action,showSources,fail}){
 const cursor=useRef(frame),playRef=useRef(playing)
 cursor.current=frame;playRef.current=playing
 const [tools,setTools]=useState(false),[ghost,showGhost]=useState(null)
 const {picked,linked,choose,reset}=useTimelineSelection(doc,selected,select)
 async function commit(command){
  seek(cursor.current)
  const result=await commitTimeline(action,doc,command)
  if(!result)return
  if(command.op==='delete')seek(Math.min(command.start,result.doc.frames-1))
  if(command.op==='roll'){
   const left=result.doc.items.find(i=>i.id===command.id)
   if(left)seek(left.end)
  }
  if(command.op==='move'){
   const current=result.doc.items.find(i=>i.id===selected)
   if(current&&!activeAt(current,cursor.current))seek(current.start)
  }
  return result
 }
 const [zoom,setZoom]=useState(()=>doc.frames/doc.fps>180?8:doc.frames/doc.fps>85?2:1),[snap,setSnap]=useState(true)
 const ref=useRef(),body=useRef(),[width,setWidth]=useState(680)
 const {fps,frames,items}=doc,step=rulerStep(frames,fps,width)
 useLayoutEffect(()=>{
  const box=ref.current
  box.scrollLeft=body.current.getBoundingClientRect().width*frame/frames-(box.clientWidth-119)*.5
 },[zoom])
 useLayoutEffect(()=>{
  const ob=new ResizeObserver(([e])=>setWidth(e.contentRect.width))
  ob.observe(body.current);return()=>ob.disconnect()
 },[])
 useEffect(()=>{
  const el=ref.current,x=width*frame/frames
  if(el&&(x>el.scrollLeft+el.clientWidth-125||x<el.scrollLeft))el.scrollLeft=Math.max(0,x-35)
 },[playing,frame,width,frames])
 function pos(e){return clamp(Math.floor((e.clientX-body.current.getBoundingClientRect().left)*frames/width),0,frames-1)}
 const scrubbing=useRef(),hintLine=useRef()
 useLayoutEffect(()=>()=>scrubbing.current?.(),[doc,zoom])
 function scrub(e){
  if(e.button!==0||!e.isPrimary)return
  reset()
  scrubbing.current?.()
  scrubbing.current=dragRuler(e,{bar:body.current,frameCount:frames,origin:cursor.current,seek,prime:scrubDeck.current,
   indicator:n=>{
    const line=hintLine.current
    if(!line)return
    line.hidden=n===null
    if(n===null)return
    line.style.left='calc(var(--head) + (100% - var(--head))*'+n/frames+')'
    line.firstChild.textContent=clock(n,fps)
    line.firstChild.style.right=n>frames*.86?'0':'auto'
   }
  })
 }
 function drag(e,i){
  if(e.button!==0)return
  e.stopPropagation();e.preventDefault()
  const multi=e.ctrlKey||e.metaKey||e.shiftKey
  choose(i.id,multi)
  if(multi){setTools(true);return}
  const n=pos(e)
  const frame=cursor.current
  if(!activeAt(i,frame)||playRef.current)seek(clamp(n,i.start,i.end-1))
  if(i.locked||busy)return
  const pack=picked.has(i.id)?picked:new Set(linked.get(i.id)||[i.id])
  if(pack.size>1){
   if(items.some(r=>pack.has(r.id)&&r.locked)){fail('选择中含锁定片段，无法联动移动。');return}
   const marks=[0,frames,frame,...items.filter(r=>!pack.has(r.id)).flatMap(r=>[r.start,r.end])]
   return groupDrag(e,i,doc,pack,width,snap,marks,snapDelta,commit,showGhost)
  }
  const mode=e.target.dataset.edge||'move'
  const el=e.currentTarget
  el.setPointerCapture(e.pointerId)
  const marks=[0,frames,frame,...items.filter(a=>a.id!==i.id).flatMap(a=>[a.start,a.end])]
  const neighbors=uniqueLane(i.kind)?items.filter(a=>a.kind===i.kind&&a.id!==i.id):[]
  const left=Math.max(0,...neighbors.filter(a=>a.end<=i.start).map(a=>a.end))
  const right=Math.min(frames,...neighbors.filter(a=>a.start>=i.end).map(a=>a.start))
  const origin=e.clientX,src=doc.media[i.source],offset=i.offset||0
  let fields
  el.onpointermove=v=>{
   if(!fields&&Math.abs(v.clientX-origin)<3)return
   let dx=Math.round((v.clientX-origin)*frames/width)
   if(snap&&!v.altKey)dx=snapDelta(dx,mode==='move'?[i.start,i.end]:[i[mode]],marks,Math.min(9,Math.floor(5*frames/width)))
   if(mode==='start'){
    const d=clamp(dx,Math.max(left-i.start,src?-offset:-frames),i.end-i.start-1)
    fields={start:i.start+d,...(src?{offset:offset+d}:{})}
   }else if(mode==='end'){
    fields={end:clamp(i.end+dx,i.start+1,Math.min(right,src?i.start+src.frames-offset:frames))}
   }else{
    dx=clamp(dx,left-i.start,right-i.end)
    fields={start:i.start+dx,end:i.end+dx}
   }
   patch(i,fields)
  }
  el.onpointerup=el.onpointercancel=v=>{
   el.onpointermove=el.onpointerup=el.onpointercancel=null
   if(v.type==='pointercancel')patch(null)
   else if(fields)save(i,fields)
  }
 }
 const item=items.find(i=>i.id===selected)
 const ruler=useMemo(()=>Array.from({length:Math.ceil(frames/step)},(_,i)=>i*step).map(n=><span style={{left:fraction(n,frames)}} key={n}>{clock(n,fps,step>=fps-.5)}</span>),[frames,step,fps])
 // Keep hundreds of timeline blocks stable while the playhead moves.
 const laneBlocks=useMemo(()=>separateLanes(lanes,doc).map(({key,kind,name,Icon,color,row,custom})=>{
     const mutable=row.filter(i=>!i.locked),mute=mutable.length&&mutable.every(i=>i.hidden),lock=row.length&&!mutable.length
     const stack=stackClips(row)
     const laneStyle={'--tone':color,height:stack.rows>1?'calc(var(--row)*'+stack.rows+')':undefined}
     return <React.Fragment key={key}>
      <div className="ls-left ls-row" style={laneStyle}><Icon size={14}/><span className={'ls-flex ls-clip'+(custom?' ls-lane-name':'')} title={name}>{name}</span>
       <Tool i={lock?LockKeyhole:Unlock} t={(lock?'解锁':'锁定')+name+'轨全部片段'} aria-pressed={!!lock} disabled={busy||!row.length} onClick={()=>edit(row.filter(i=>!!i.locked===!!lock).map(i=>({op:'set',id:i.id,fields:{locked:!lock}})))}/>
       <Tool i={audioKind(kind)?(mute?VolumeX:Volume2):(mute?EyeOff:Eye)} t={(mute?'恢复':audioKind(kind)?'静音':'隐藏')+name+'轨未锁定片段'} disabled={busy||!mutable.length} onClick={()=>edit(mutable.filter(i=>!!i.hidden===!!mute).map(i=>({op:'set',id:i.id,fields:{hidden:!mute}})))}/>
      </div>
      <div className="ls-lane" data-kind={kind} style={laneStyle} onPointerDown={scrub}>
       {row.map(i=><div role="button" tabIndex={0} data-id={i.id} key={i.id} aria-pressed={picked.has(i.id)} className={'ls-block'+(picked.has(i.id)?' ls-picked':'')+(linked.has(i.id)?' ls-linked':'')+(i.hidden?' ls-muted':'')} title={titleOf(i)+' · '+clock(i.start,fps)+' – '+clock(i.end,fps)+(linked.has(i.id)?' · 已编组':'')} style={{left:fraction(i.start+(ghost?.ids.has(i.id)?ghost.delta:0),frames),width:fraction(i.end-i.start,frames),...(stack.rows>1?{top:'calc(var(--row)*'+stack.index.get(i.id)+' + 2px)',height:'calc(var(--row) - 4px)'}:{})}} onPointerDown={e=>drag(e,i)} onKeyDown={e=>{if(e.key==='Enter'){choose(i.id,e.ctrlKey||e.shiftKey||e.metaKey);seek(i.start)}}}>
        {audioKind(kind)&&<Waveform buffer={buffers.get(doc.media[i.source].url)} offset={i.offset} length={i.end-i.start} fps={fps} gain={i.gain}/>}
        {!i.locked&&!linked.has(i.id)&&<i data-edge="start"/>}{i.locked&&<LockKeyhole size={10}/>}{i.track?.length>0&&<ScanLine size={11}/>}<span className="ls-clip">{titleOf(i)}</span>{!i.locked&&!linked.has(i.id)&&<i data-edge="end"/>}
       </div>)}
      </div>
     </React.Fragment>
    }),[doc,selected,ready,busy,width,snap,picked,linked,ghost])
 return <div className="ls-frame ls-timeline">
  <div className="ls-row ls-controls">
   <strong>时间线</strong><span className="ls-dim">{items.length} 个片段</span><span className="ls-gap"/>
   <Tool i={Scissors} t="在播放头处分割" disabled={busy||!item||item.locked||picked.size>1||frame<=item.start||frame>=item.end} onClick={()=>edit([{op:'split',id:item.id,frame}])}>分割</Tool>
   <Tool i={Magnet} t="剪点吸附 · 按 Alt 临时关闭" aria-pressed={snap} onClick={()=>setSnap(!snap)}>吸附</Tool>
   <Tool i={Layers3} t="联动剪辑" aria-pressed={tools} onClick={()=>{if(tools)reset();setTools(!tools)}}>联动剪辑</Tool>
   <span className="ls-dim ls-flex ls-clip ls-hint">{ghost?'联动 '+ghost.ids.size+' 项 · '+(ghost.delta>0?'+':'')+ghost.delta+' 帧':'Ctrl 多选 · 拖动片段或裁切 · 空格播放 · ← → 逐帧'}</span>
   <Tool i={Minus} className="ls-square ls-end" t="缩小时间线" disabled={zoom===1} onClick={()=>setZoom(Math.max(1,zoom/2))}/>
   <button title="恢复全片" onClick={()=>setZoom(1)}>{zoom===1?'全片':zoom+'×'}</button>
   <Tool i={Plus} t="放大时间线" disabled={zoom>=32} onClick={()=>setZoom(zoom*2)}/>
  </div>
  {tools&&<TimelineTools {...{doc,frame,picked,linked,commit,busy,reset,item,openSources:showSources}}/>}
  <div className="ls-scroll" ref={ref}>
   <div className="ls-content" style={{'--zoom':zoom}}>
    <div className="ls-left ls-timehead">{clock(frame,fps)}</div>
    <div ref={body} className="ls-ruler" onPointerDown={scrub}>
     {ruler}
    </div>
    {laneBlocks}
    <div ref={hintLine} hidden aria-hidden="true" style={{position:'absolute',top:0,bottom:0,width:1,background:'#c6ee87',pointerEvents:'none',zIndex:5}}>
     <span style={{position:'absolute',top:1,background:'#c6ee87',color:'#14210e',padding:'1px 5px',borderRadius:4,fontSize:11,fontVariantNumeric:'tabular-nums'}}/>
    </div>
    <div className="ls-caret" style={{left:'calc(var(--head) + (100% - var(--head))*'+frame/frames+')'}}/>
   </div>
  </div>
 </div>
}
function Property({i,k,label,min,max,patch,save,type='number',step=1,disabled}){
 const format=value=>k==='focus'?value.join('，'):typeof value==='number'?String(+value.toFixed(3)):String(value??0)
 const [raw,setRaw]=useState(null)
 const parse=value=>k==='focus'?value.split(/[，,、]+/).map(s=>s.trim()).filter(Boolean):type==='number'?clamp(Math.round(Number(value)/step)*step,min,max):value
 const update=value=>patch(i,{[k]:parse(value)})
 const commit=value=>{
  setRaw(null)
  if(value===''&&type==='number'){patch(null);return}
  save(i,{[k]:parse(value)})
 }
 return <label><span>{label}</span><input aria-label={label} type={type} step={step} min={min} max={max} maxLength={80} value={raw??format(i[k])} disabled={disabled} onChange={e=>{setRaw(e.target.value);update(e.target.value)}} onBlur={e=>{if(raw!==null)commit(e.target.value)}} onKeyDown={e=>{if(e.key==='Enter'&&!e.nativeEvent.isComposing)e.target.blur();if(e.key==='Escape'){setRaw(null);patch(null)}}}/></label>
}
function SourceShelf({doc,item,frame,seek,select,edit,action,busy,choose,fail,proxy}){
 const sources=useMemo(()=>Object.entries(doc.media).filter(([,m])=>['video','image'].includes(m.kind)),[doc.media])
 const [filter,search]=useState(''),[picked,pick]=useState(item?.source),[offset,slip]=useState(0),[duration,setLength]=useState(Math.round(doc.fps*3))
 const list=sources.filter(([key,m])=>(key+' '+m.name).toLowerCase().includes(filter.toLowerCase()))
 const [source,m]=list.find(([k])=>k===picked)||list[0]||[]
 const target=item?.panel?null:['video','overlay'].includes(item?.kind)?item:doc.items.find(i=>i.kind==='video'&&activeAt(i,frame))
 const next=Math.min(doc.frames,...doc.items.filter(i=>i.kind==='video'&&i.start>frame).map(i=>i.start))
 const head=m?clamp(offset,0,m.frames-1):0,limit=m?m.frames-head:0
 const length=clamp(duration,1,limit),n=Math.min(length,doc.frames-frame)
 const current=doc.items.some(i=>i.kind==='video'&&activeAt(i,frame))
 const count=doc.direct&&doc.items.filter(i=>i.kind==='video'&&i.start<frame+n&&i.end>frame).length
 const name=m?.name?.slice(0,100)
 const preview=m&&pictureUrl(m,proxy)
 const replaceOK=target&&!target.locked&&m&&m.frames-head>=target.end-target.start
 async function insert(mode){
  seek(frame)
  if(mode==='ripple'){
   const result=await commitTimeline(action,doc,{op:'insert',at:frame,source,offset:head,length})
   if(result?.doc)select(result.doc.items.at(-1).id)
   return
  }
  let ops,id
  if(mode==='replace'){
   id=target.id
   ops=[{op:'set',id,fields:{source,offset:head,name,...(target.kind==='video'?{crop:[]}:{})}}]
  }else if(mode==='overlay'){
   id=uid()
   const ratio=(m.width||doc.width)/(m.height||doc.height)
   const w=Math.min(doc.width*.36,doc.height*.48*ratio)
   const h=w/ratio
   const z=Math.min(100,Math.max(0,...doc.items.filter(i=>i.kind==='overlay').map(i=>i.z))+1)
   const dissolve=Math.min(Math.round(doc.fps*.2),Math.floor((n-1)/2))
   ops=[{op:'add',item:{id,kind:'overlay',source,offset:head,name,start:frame,end:frame+n,
    x:Math.round(doc.width*.94-w/2),y:Math.round(doc.height*.08+h/2),w:Math.max(4,Math.round(w)),h:Math.max(4,Math.round(h)),
    opacity:1,z,rotation:0,fadeIn:dissolve,fadeOut:dissolve}}]
  }else{
   try{ops=placeShot(doc,source,head,frame,mode==='fill'?Math.min(n,next-frame):n,uid)}
   catch(e){fail(e.message);return}
   id=ops.at(-1).item.id
  }
  if(await edit(ops)) {
   select(id)
   if(mode==='replace')seek(target.start)
   if(mode==='overlay')seek(frame+ops[0].item.fadeIn)
  }
 }
 const open=()=>{seek(frame);choose(async path=>{
  const d=await action('import',{path})
  if(d?.doc){search('');pick(d.imported_key || Object.keys(d.doc.media).at(-1));slip(0)}
 })}
 return <>
  <div className="ls-row"><h3 className="ls-flex">画面素材 · {sources.length}</h3><Tool i={FolderOpen} t="导入本机素材" className="ls-line" onClick={open} disabled={busy}>导入本机</Tool></div>
  <input type="search" aria-label="搜索素材" value={filter} placeholder="按素材名搜索" onChange={e=>{search(e.target.value);slip(0)}}/>
  {!m?<p>没有匹配的画面素材。</p>:<>
   <select aria-label="选择源素材" value={source} title={m.name} onChange={e=>{pick(e.target.value);slip(0)}}>{list.map(([k,m])=><option key={k} value={k}>{m.name}</option>)}</select>
   <div className="ls-source"><div>
    {m.kind==='image'?<img src={preview}/>:<ClipVideo role="source" key={preview} item={{start:0,source,offset:0,name,kind:'video',id:source}} src={preview} frame={head} fps={doc.fps} playing={false} fail={fail}/>}
    </div><p>{m.width&&m.height?m.width+' × '+m.height+' · ':''}{preview===m.proxyUrl?'代理':'原片'}<br/>{m.kind==='image'?'静态图片':clock(m.frames,doc.fps)}<br/>{m.frames-head} 帧可用</p>
   </div>
   {m.kind==='video'&&<input type="range" disabled={busy} aria-label="预览源入点" min={0} max={m.frames-1} value={head} onChange={e=>slip(+e.target.value)}/>}
   <div className="ls-cols">
    <label><span>源入点帧</span><input type="number" min="0" max={m.frames-1} value={head} disabled={busy||m.kind==='image'} onChange={e=>slip(Math.round(+e.target.value))}/></label>
    <label><span>插入时长（帧）</span><input type="number" min="1" max={limit} value={length} disabled={busy} onChange={e=>setLength(Math.round(+e.target.value))}/></label>
   </div>
   {target&&<><p>替换{lanes[target.kind][0]}「{titleOf(target)}」 · 保留原片段 {target.end-target.start} 帧{target.locked?' · 已锁定':!replaceOK?' · 源片长度不足':''}</p>
    <button className="ls-cta" disabled={busy||!replaceOK} onClick={()=>insert('replace')}>替换{lanes[target.kind][0]}片段</button></>}
   <p>从播放头 {clock(frame,doc.fps)} 开始，其他轨道保持原位。{count>0?'覆盖会裁开或替换 '+count+' 个画面片段。':''}{n<length?'覆盖或叠加只用片尾剩余的 '+n+' 帧。':''}</p>
   <div className="ls-row ls-wrap">
    {doc.direct&&!current&&<button className="ls-line" disabled={busy} onClick={()=>insert('fill')}>填入空隙</button>}
    {doc.direct&&<button className="ls-line" disabled={busy} onClick={()=>insert('overwrite')}>覆盖插入</button>}
    <button className="ls-line" disabled={busy} onClick={()=>insert('overlay')}>添加画中画</button>
   </div>
   <hr/>
   <p>波纹插入只添加画面，口播、字幕和其他轨道同步后移 {length} 帧。音轨在插入区留空，锁定冲突会阻止提交。</p>
   <button className="ls-line" disabled={busy} onClick={()=>insert('ripple')}>波纹插入</button>
  </>}
 </>
}
function Tracker({doc,i,frame,action,edit,busy,seek,anchor,calibrate,playing}){
 const active=activeAt(i,frame),disabled=busy||!active||i.locked
 const samples=i.track||[],local=frame-i.start
 const values=activeBox(i,frame)
 const later=samples.findIndex((s,k)=>k>local&&s[5]<.55)
 const suspect=later>=0?later:samples.findIndex((s,k)=>k<local&&s[5]<.55)
 const arc=i.arcs?.[local]
 const align=anchor?.id===i.id&&anchor.frame===frame
 const beneath=doc.items.find(v=>v.kind==='video'&&!v.hidden&&activeAt(v,frame))
 const oneTake=beneath&&doc.media[beneath.source]?.kind==='video'&&i.start>=beneath.start&&i.end<=beneath.end
 const intersect=()=>{const start=Math.max(i.start,beneath.start),end=Math.min(i.end,beneath.end)
  edit([{op:'set',id:i.id,fields:{start,end,...(i.source?{offset:i.offset+start-i.start}:{})}}])
 }
 const anchorNow=()=>{seek(frame);calibrate({id:i.id,frame,version:doc.version,box:values.slice(0,5)})}
 const send=async()=>{
  if(await action('anchor',{id:i.id,frame,version:anchor.version,box:anchor.box}))calibrate(null)
 }
 return <div className="ls-tracker">
  <div className="ls-row"><ScanLine size={15}/><strong className="ls-flex">逐帧跟踪</strong>{samples.length>0&&<span className="ls-dim">{samples.length} 帧</span>}</div>
  {!active?<p>定位到片段内，选择目标轮廓清晰的一帧。</p>:samples.length>0?<p>
   第 {local+1} 帧　中心 {Math.round(values[0])} · {Math.round(values[1])}　<span className={values[5]<.55?'ls-warn':'ls-ok'}>置信 {Math.round(values[5]*100)}%</span>
   {arc&&<><br/>本帧可见弧段 {Math.round((arc[1]-arc[0])*100/360)}%　<span className="ls-dim">含入场动画</span></>}
   {values[5]<.55&&<><br/><span className="ls-warn">跟踪置信度低，请核对轮廓。</span></>}
  </p>:<p>将图层对准目标，选择清晰帧后向前后跟踪。</p>}
  {active&&!oneTake&&!align&&<p className="ls-warn">跟踪需限定在单个视频镜头内。{beneath&&doc.media[beneath.source]?.kind==='video'&&<button className="ls-line" onClick={intersect} disabled={disabled}>裁至当前镜头</button>}</p>}
  {align?<><p className="ls-ok">拖动轮廓或输入坐标。校准会平滑过渡到前后约 0.25 秒。</p>
   <div className="ls-cols">{['横坐标','纵坐标','宽度','高度','旋转角'].map((name,k)=>{
    const min=[0,0,4,4,-360][k],max=[doc.width,doc.height,doc.width*2,doc.height*2,360][k]
    return <label key={k}><span>{name}</span><input type="number" min={min} max={max} step="0.1" value={Math.round(anchor.box[k]*10)/10} disabled={busy}
     onChange={e=>calibrate({...anchor,box:anchor.box.map((v,n)=>k===n?clamp(+e.target.value,min,max):v)})}/></label>
   })}</div>
   <div className="ls-row"><button className="ls-cta" onClick={send} disabled={disabled}>确认校准</button><button className="ls-line" onClick={()=>calibrate(null)}>取消</button></div>
  </>:<div className="ls-row ls-wrap">
   <Tool i={Focus} t="逐帧跟踪" className="ls-cta" disabled={disabled||!oneTake} onClick={()=>{seek(frame);action('track',{id:i.id,frame})}}>{samples.length?'重新跟踪':'开始跟踪'}</Tool>
   {samples.length>0&&<>
    <button className="ls-line" onClick={anchorNow} disabled={disabled}>校准此帧</button>
    {suspect>=0&&<button className="ls-line ls-warn" onClick={()=>seek(i.start+suspect)}>下一处低置信</button>}
    <button className="ls-line" disabled={busy||i.locked} onClick={()=>edit([{op:'set',id:i.id,fields:{track:[]}}])}>清除轨迹</button>
   </>}
  </div>}
  {samples.length>0&&!align&&<p>拖动位置、修改宽高和旋转将调整整条轨迹。</p>}
 </div>
}
function Inspector({item:i,doc,patch,save,edit,action,busy,seek,frame,anchor,calibrate,playing,showSources}){
 if(!i)return <p>在画面或时间线上选择片段。</p>
 const calibrating=anchor?.id===i.id&&anchor.frame===frame
 const {width,height,frames,fps}=doc,locked=busy||i.locked||calibrating
 const field=(k,label,min=0,max=frames,type='number',step=1)=><Property {...{i,k,label,min,max,type,step,patch,save}} disabled={locked}/>
 const voice=audioKind(i.kind)
 return <>
  <div className="ls-row">
   <h3 className="ls-clip ls-flex">{lanes[i.kind][0]} · {titleOf(i)}</h3>
   <Tool i={i.locked?LockKeyhole:Unlock} t={i.locked?'解锁片段':'锁定片段'} disabled={busy||calibrating} aria-pressed={!!i.locked} onClick={()=>save(i,{locked:!i.locked})}/>
   <Tool i={voice?(i.hidden?VolumeX:Volume2):(i.hidden?EyeOff:Eye)} t={i.hidden?'恢复片段':voice?'静音片段':'隐藏片段'} disabled={locked} onClick={()=>save(i,{hidden:!i.hidden})}/>
   {i.kind!=='voice'&&(i.kind!=='video'||doc.direct)&&<Tool i={Trash2} t="删除片段" disabled={locked} onClick={()=>edit([{op:'remove',id:i.id}])}/>}
  </div>
  <div className="ls-row ls-dim"><span className="ls-flex">{clock(i.start,fps)} – {clock(i.end,fps)}</span><button className="ls-line" onClick={()=>seek(i.start)}>定位</button></div>
  {i.locked&&<p>片段已锁定。解锁后可以修改。</p>}
  {i.source&&!voice&&<>
   <div className="ls-row"><span className="ls-clip ls-dim ls-flex" title={doc.media[i.source].name}>{doc.media[i.source].name}</span><button className="ls-line" disabled={locked} onClick={showSources}>换源</button></div>
   {doc.media[i.source].forceProxy&&<p className="ls-warn">浏览器使用兼容代理，导出仍读取原始素材。</p>}
   {i.crop?.length>0&&<div className="ls-row"><span className="ls-dim ls-flex">{i.crop[2]} × {i.crop[3]} 裁切</span><button className="ls-line" disabled={locked} onClick={()=>save(i,{crop:[]})}>还原裁切</button></div>}
  </>}
  {i.kind==='grade'&&<>
   <p>独立作用于此段主画面，图文和画中画保持原色。</p>
   {[['brightness','亮度',-1,1],['contrast','对比度',0,3],['saturation','饱和度',0,3]].map(([key,label,min,max])=><div className="ls-row" key={key}>
    <label className="ls-flex">{label} <b>{Math.round(i[key]*100)}%</b>
     <input type="range" min={min} max={max} step={.01} aria-label={label} disabled={locked} value={i[key]} onChange={e=>patch(i,{[key]:+e.target.value})} onPointerUp={e=>save(i,{[key]:+e.currentTarget.value})} onKeyUp={e=>save(i,{[key]:+e.currentTarget.value})}/>
    </label>
   </div>)}
   <button className="ls-line" disabled={locked} onClick={()=>save(i,{brightness:0,contrast:1,saturation:1})}>恢复中性</button>
  </>}
  {i.panel&&<PanelEditor {...{i,patch,save,locked,Property}}/>}
  {i.kind==='overlay'&&<MotionEditor {...{i,doc,frame,patch,save,seek,locked,playing,Property}}/>}
  {geometry(i.kind)&&!i.panel&&!i.keyframes?.length&&<Tracker {...{doc,i,frame,action,edit,busy,seek,anchor,calibrate,playing}}/>}
  {i.track?.length>0&&i.keyframes?.length>0&&<p>关键帧叠加在跟踪轨迹上。清除动画后可单独校准轨迹。</p>}
  {i.text!==undefined&&field('text','文字',undefined,undefined,'text')}
  {voice&&<>
   <div className="ls-row">
    <input aria-label="调节音量" type="range" min="-60" max="12" step=".5" disabled={locked} value={i.gain} onChange={e=>patch(i,{gain:Number(e.target.value)})} onPointerUp={e=>save(i,{gain:Number(e.currentTarget.value)})} onKeyUp={e=>save(i,{gain:Number(e.currentTarget.value)})}/>
    <strong style={{minWidth:62,textAlign:'right'}}>{Number(i.gain).toFixed(1)} dB</strong>
   </div>
   <div className="ls-row">{[-6,-3,0,3].map(g=><button disabled={locked} key={g} className="ls-line" onClick={()=>save(i,{gain:g?clamp(i.gain+g,-60,12):0})}>{g===0?'归零':(g>0?'+':'')+g+' dB'}</button>)}</div>
  </>}
  {visual(i.kind)&&<>
   <div className="ls-cols">{field('x','水平位置',0,width)}{field('y','垂直位置',0,height)}</div>
   {geometry(i.kind)&&<div className="ls-cols">{field('w','宽度',4,2*width)}{field('h','高度',4,2*height)}</div>}
   {geometry(i.kind)&&<div className="ls-cols">{field('rotation','旋转角度',-360,360,'number',.1)}{i.kind==='overlay'&&field('z','叠放顺序',0,100)}</div>}
   {i.kind==='overlay'?<>
    {field('opacity','不透明度（0 至 1）',0,1,'number',.01)}
    <div className="ls-cols">{field('fadeIn','淡入帧数',0,i.end-i.start)}{field('fadeOut','淡出帧数',0,i.end-i.start)}</div>
   </>:<div className="ls-cols">{i.kind==='ring'?field('size','线宽',1,128):field('size','字号',6,512)}{field('color','颜色',0,1,'color')}</div>}
   {i.accent&&<div className="ls-cols">{field('accent','强调色',0,1,'color')}{field('focus','强调词（逗号隔开）',0,1,'text')}</div>}
   {i.kind==='label'&&field('background','图注底色',0,1,'color')}
   {i.kind==='caption'&&<button className="ls-line" disabled={locked} onClick={()=>edit(doc.items.filter(x=>x.kind==='caption'&&!x.locked&&x.y!==i.y).map(x=>({op:'set',id:x.id,fields:{y:i.y}})))}>统一未锁定字幕高度</button>}
  </>}
  <div className="ls-cols">{field('start','开始帧',0,i.end-1)}{field('end','结束帧（不含）',i.start+1,frames)}</div>
  {i.source&&<div className="ls-cols">{field('offset','素材入点帧',0,doc.media[i.source].frames-(i.end-i.start))}<label><span>时长</span>{((i.end-i.start)/fps).toFixed(2)} 秒</label></div>}
  {i.protected?.length>0&&<details className="ls-protection"><summary>人工保护 · {i.protected.length} 项</summary><p>点选一项，允许 AI 再次调整。</p><div className="ls-row" style={{flexWrap:'wrap'}}>{i.protected.map(x=><button key={x} className="ls-line" disabled={locked} onClick={()=>edit([{op:'release',id:i.id,fields:[x]}])}>{fieldNames[x]||x}<X size={12}/></button>)}</div><button className="ls-line" disabled={locked} onClick={()=>edit([{op:'release',id:i.id,fields:i.protected}])}>解除全部字段保护</button></details>}
 </>
}
function Proposals({doc,action,busy,item,select,seek,frame,data,audition,previewId}){
 const audio=item&&audioKind(item.kind)
 const possible=item&&(audio||visual(item.kind))
 const reason=audio?'选中音轨降低 3 dB':'选中图层上移 40 像素'
 const range=findSection(doc.items,frame)
 const ops=moveAndDuck(doc.items,range,doc.height)
 const batchReason='本段字幕上移 '+Math.round(doc.height/15)+' 像素，配乐降低 6 dB'
 return <>
 <p>AI 提案经确认后写入工程。已锁定或受保护的改动需要先解除保护。</p>
 {doc.proposals.map(p=><div key={p.id} className="ls-suggestion">
  <strong>{p.reason||'协同提案'}</strong>
  {p.ops.map((op,n)=>{
   const i=doc.items.find(x=>x.id===op.id)
   return <div key={n}><button disabled={!i} onClick={()=>{select(i.id);seek(i.start)}} className="ls-clip">{i?titleOf(i):op.item?.name||op.op}</button>
    {op.op==='set'?Object.entries(op.fields).map(([k,v])=><p key={k}>{fieldNames[k]||k}　{k==='track'||k==='arcs'?(i?.[k]?.length||0)+' 帧':String(i?.[k])} → <b>{k==='track'||k==='arcs'?v.length+' 帧':String(v)}</b></p>):<p>{op.op==='add'?'新增'+(lanes[op.item.kind]?.[0]||'')+' · '+titleOf(op.item)+' · '+op.item.start+'–'+op.item.end+' 帧':op.op==='remove'?'删除此片段':'在第 '+op.frame+' 帧分割'}</p>}
   </div>
  })}
  {p.conflicts?.map((c,n)=><div className="ls-warn" key={n}>{c}</div>)}
  <div className="ls-row"><button className="ls-line" disabled={busy||!!p.conflicts?.length} onClick={()=>audition(p)}>{previewId===p.id?'看原版':'试播提案'}</button><button className="ls-cta" disabled={busy||!!p.conflicts?.length} onClick={()=>action('accept',{id:p.id})}>接受</button><button className="ls-line" disabled={busy} onClick={()=>action('reject',{id:p.id})}>拒绝</button></div>
 </div>)}
 {!doc.proposals.length&&<h3>暂无待审提案</h3>}
 <hr/><h3>本地规则演示</h3><p>{possible?reason:'请选中字幕、标记或音轨片段。'} 只生成提案，不调用云端模型。</p>
 <button className="ls-line" disabled={busy||previewId||!possible} onClick={()=>action('propose',{reason:'本地规则 · '+reason,ops:[{op:'set',id:item.id,fields:audio?{gain:Math.max(-60,item.gain-3)}:{y:Math.max(0,item.y-40)}}]})}>生成本地提案</button>
 {range&&ops.length>0&&<><p>{batchReason}。仅含 {clock(range.start,doc.fps)} 至 {clock(range.end,doc.fps)} 内的完整片段。</p>
 <button className="ls-line" disabled={busy||previewId||ops.length>512} onClick={()=>action('propose',{reason:'本地规则 · '+batchReason,ops})}>生成本段提案 · {ops.length} 项</button></>}
 {data.changes?.length>0&&<><hr/><h3>最近改动</h3>{data.changes.slice().reverse().map(c=><p key={c.version}>v{c.version} · {({propose:'提交提案',accept:'采纳提案',reject:'拒绝提案',edit:'手动编辑',import:'导入原片',track:'逐帧跟踪',anchor:'校准轨迹',undo:'撤销',redo:'重做'})[c.action]}　{c.reason||c.time}</p>)}</>}
 </>
}
function Overview({data,doc,select,seek,frame,action,busy}){
 const list=doc.items.filter(i=>activeAt(i,frame)).sort((a,b)=>Object.keys(lanes).indexOf(a.kind)-Object.keys(lanes).indexOf(b.kind))
 return <>
  <h3>当前帧 · {frame}</h3>
  {list.map(i=><button className="ls-overview" key={i.id} onClick={()=>select(i.id)}>
    <span style={{color:lanes[i.kind][2]}}>{lanes[i.kind][0]}</span><span className="ls-clip ls-flex">{titleOf(i)}</span>{i.hidden&&<EyeOff size={14}/>}{i.locked&&<LockKeyhole size={14}/>}
  </button>)}
  {!list.length&&<p>此处没有片段。</p>}
  <hr/>
  <OriginPanel {...{data,doc,seek,frame,action,busy}}/>
  <h3>分层导出 · {data.renders?.length||0}</h3>
  {data.renders?.slice().reverse().map(r=><div key={r.id||r.url}>
   <a className="ls-link" href={r.url} target="_blank" rel="noopener">{r.name}</a>
   <button onClick={()=>seek(r.start)}>定位</button>
   {r.pipeline&&<p className="ls-dim">{r.pipeline}</p>}
   {r.clipped&&<p className="ls-warn">音轨峰值超限</p>}
  </div>)}
  <hr/>
  <h3>来源 · 原工程 r{data.base}</h3>
  <p>此时间线独立保存在本机，修改不会覆盖原工程。双击画面可显示安全框。</p>
  {data.notes?.map((n,i)=><p key={i}>{n}</p>)}
 </>
}
function Studio({data,action,busy:waiting,fail,choose,pid}){
 const [camera,setCamera]=useState(false)
 const [colorOpen,setColorOpen]=useState(false)
 const [bits,bitsTo]=useState(10)
 const [gpuExport,exportGPU]=useState(true)
 const [useGPU,enableGPU]=useState(true)
 const [nativeOn,enableNative]=useState(true)
 const [nativePlan,setPlan]=useState(null)
 useEffect(()=>{
  const p=catalogFor(pid,data.doc.version)
  let live=true
  setPlan(p)
  p.ready.then(count=>{if(live)setPlan({...p,count})})
  return ()=>{live=false;p.close()}
 },[pid,data.doc.version])
 const [gpuReady,gpuWarm]=useState(false),[why,setWhy]=useState('')
 const render=(start,end)=>action('render',{depth:bits,start,end,...(gpuExport?{gpu:true}:{})})
 const [anchor,calibrate]=useState(null),[proxy,preferProxy]=useState(true)
 const [trial,setTrial]=useState(null)
 const previewId=trial?.version===data.doc.version?trial.id:null
 const busy=waiting||!!previewId
 const base=useMemo(()=>previewId?{...data.doc,items:trial.items}:data.doc,[previewId,trial,data.doc])
 async function audition(p){
  if(p.id===previewId){play(false);setTrial(null);return}
  unlock()
  const result=await action('preview',{id:p.id})
  if(!result)return
  calibrate(null)
  const first=p.ops[0]
  const target=data.doc.items.find(i=>i.id===first.id)||first.item
  setDraft(null);setTrial(result);setTab(1)
  if(target)seek(first.frame??target.start)
  play(true)
 }
 const [frame,setFrame]=useState(0),[playing,switchPlay]=useState(false),[serial,jump]=useState(0),[muted,mute]=useState(false)
 const [tab,setTab]=useState(0),[selected,setSelected]=useState(()=>base.items.find(i=>i.kind==='caption')?.id||base.items[0]?.id),[draft,setDraft]=useState(null)
 const doc=useMemo(()=>!draft?base:{...base,items:base.items.map(i=>i.id===draft.id?{...i,...draft.fields}:i)},[base,draft])
 const item=doc.items.find(i=>i.id===selected)
 useEffect(()=>{if(anchor&&anchor.version!==doc.version)calibrate(null)},[doc.version,anchor])
 const {fps,frames}=doc
 useEffect(()=>{if(frame>=frames){play(false);setFrame(frames-1)}},[frames,frame])
 const play=value=>{switchPlay(value);gpuWarm(false)}
 const gpuRun=playing&&useGPU,playingGPU=gpuRun&&gpuReady
 const catalog=nativeOn&&!proxy&&nativePlan?.version===doc.version?nativePlan:null
 const nativePath=useRef(null)
 const engine={catalog,warm:useGPU&&!colorOpen&&!camera&&!draft&&!busy&&!anchor,epoch:serial,update:(n,path)=>{nativePath.current=path;setFrame(n)},ready:()=>gpuWarm(true),
  finish:()=>{setFrame(frames-1);play(false)},
  fallback:msg=>{setWhy(msg);enableGPU(false);gpuWarm(false);jump(n=>n+1)}}
 const [unlock,buffers,ready,decoding]=useSound(doc,playing&&(!gpuRun||gpuReady),frame,muted,serial,fail)
 const seek=n=>{calibrate(null);play(false);setFrame(clamp(n,0,frames-1));jump(x=>x+1)}
 const select=id=>{if(anchor&&anchor.id!==id)calibrate(null);setSelected(id);if(!previewId)setTab(0)}
 const toggle=()=>{calibrate(null);if(!playing){unlock();if(frame>=frames-1)setFrame(0)}play(!playing)}
 const patch=(i,fields)=>setDraft(prev=>i?{id:i.id,fields,version:prev?.id===i.id?prev.version:base.version}:null)
 const edit=async (ops,expected=base.version)=>{
  if(!ops.length)return
  if(expected!==base.version){fail('编辑时工程已更新，请对照最新内容再修改。');setDraft(null);return}
  const result=await action('edit',{ops,version:expected})
  setDraft(null)
  return result
 }
 const save=(i,fields)=>{
  const old=base.items.find(x=>x.id===i.id)
  if(!old||Object.keys(fields).every(k=>JSON.stringify(old[k])===JSON.stringify(fields[k]))){setDraft(null);return}
  edit([{op:'set',id:i.id,fields}],draft?.id===i.id?draft.version:base.version)
 }
 useEffect(()=>{
  if(!playing||gpuRun)return
  let raf
  const t=performance.now()-frame*1000/fps
  function step(){
   const n=Math.floor((performance.now()-t)*fps/1000)
   if(n>=frames){play(false);setFrame(frames-1);return}
   setFrame(n);raf=requestAnimationFrame(step)
  }
  step();return()=>cancelAnimationFrame(raf)
 },[playing,gpuRun,fps,frames])
 useEffect(()=>{
  function key(e){
   if(colorOpen||camera)return
   if(e.target.closest('input,textarea,select,[contenteditable]'))return
   if((e.ctrlKey||e.metaKey)&&['z','y'].includes(e.key.toLowerCase())){
    e.preventDefault()
    const redo=e.shiftKey||e.key.toLowerCase()==='y'
    if(!busy&&!draft&&!anchor&&(redo?base.canRedo:base.canUndo))action(redo?'redo':'undo')
    return
   }
   if(e.key===' ')toggle()
   else if(e.key==='ArrowLeft')seek(frame-1)
   else if(e.key==='ArrowRight')seek(frame+1)
   else return
   e.preventDefault()
  }
  window.addEventListener('keydown',key);return()=>window.removeEventListener('keydown',key)
 })
 const showSources=()=>{play(false);calibrate(null);setTab(3)}
 const scrubDeck=useRef({})
 const common={scrubDeck,doc,frame,select,seek,selected,patch,save,edit,action,busy,playing,item,fail,buffers,data,ready,proxy,anchor,calibrate,showSources,choose:fn=>{expand(false);choose(fn)}}
 const hasProxy=useMemo(()=>Object.values(doc.media).some(m=>m.proxyUrl),[doc.media])
 const forced=!proxy&&doc.items.some(i=>!i.hidden&&i.source&&activeAt(i,frame)&&doc.media[i.source]?.forceProxy)
 const video=doc.items.find(i=>i.kind==='video'&&activeAt(i,frame))
 const liveProxy=video&&pictureUrl(doc.media[video.source],proxy)===doc.media[video.source].proxyUrl
 async function add(kind){
  const id=uid()
  const start=frame,end=Math.min(frames,start+Math.round(fps*2),kind==='caption'?Math.min(frames,...doc.items.filter(i=>i.kind===kind&&i.start>start).map(i=>i.start)):frames)
  const item=kind==='panel'?newPanel(doc,id,start,end):{id,start,end,kind,...(kind==='ring'?{end:Math.min(end,video?.end??end)}:kind==='grade'?{name:'主画面调色',brightness:0,contrast:1,saturation:1,...(video?{start:video.start,end:video.end}:{})}:{text:'新'+lanes[kind][0]})}
  if(kind==='grade'){
   for(const i of doc.items.filter(i=>i.kind==='grade')){
    if(activeAt(i,frame)){select(i.id);return}
    if(i.end<=frame)item.start=Math.max(item.start,i.end)
    if(i.start>frame)item.end=Math.min(item.end,i.start)
   }
  }
  play(false)
  if(await edit([{op:'add',item}]))select(id)
 }
 const [focus,expand]=useState(false)
 const last=data.renders?.at(-1)
 return <div className={'ls50'+(focus?' ls-focus':'')}>
  <div className="ls-bar">
   <Layers3 size={18} color="#c4f285"/><h2>分层剪辑</h2>
   {previewId?<button className="ls-cta" onClick={()=>{play(false);setTrial(null)}}>试播中 · 返回原版</button>:<span className="ls-chip">v{doc.version} · {draft?'预览中':busy?'处理中':'已保存'}</span>}
   <Tool i={Undo2} t="撤销" disabled={busy||!!anchor||!doc.canUndo} onClick={()=>action('undo')}/>
   <Tool i={Redo2} t="重做" disabled={busy||!!anchor||!doc.canRedo} onClick={()=>action('redo')}/>
   <span className="ls-gap"/>
   <Tool i={FolderOpen} t="原片素材" aria-pressed={tab===3} disabled={busy} onClick={showSources}>素材</Tool>
   <Tool i={Video} t="相机原片直读" disabled={busy||!!draft||!!anchor} onClick={()=>{play(false);setCamera(true)}}>源监视器</Tool>
   <Tool i={PictureInPicture2} t="添加参数卡片" disabled={busy} onClick={()=>add('panel')}>卡片</Tool>
   {['caption','label','ring','grade'].map(kind=><Tool key={kind} i={lanes[kind][1]} t={kind==='grade'&&doc.items.some(i=>i.kind==='grade'&&activeAt(i,frame))?'选中当前调色':'添加'+lanes[kind][0]} disabled={busy||kind==='caption'&&doc.items.some(i=>i.kind===kind&&activeAt(i,frame))} onClick={()=>add(kind)}>{kind==='grade'?'调整层':lanes[kind][0]}</Tool>)}
   <Tool i={Palette} t="调色台" className="ls-line" disabled={busy||!!draft||!!anchor||!doc.items.some(i=>i.kind==='video')} onClick={()=>{play(false);setColorOpen(true)}}>调色台</Tool>
   <span className="ls-end"/>
   {last&&<a className="ls-link" href={last.url} target="_blank" rel="noopener">回看 v{last.version}</a>}
   <Tool t="GPU 合成导出" className="ls-mode ls-gpu-export" disabled={busy} aria-pressed={gpuExport} onClick={()=>exportGPU(v=>!v)}>{gpuExport?'GPU 合成':'常规合成'}</Tool>
   <select style={{fontSize:12,maxWidth:'108px',padding:'4px',background:'#181e20',color:'#dce7e1',border:'1px solid #404848',borderRadius:6}} title="导出位深 · 10 位用 HEVC，原片与图形的精度受来源限制" aria-label="导出位深" value={bits} onChange={e=>bitsTo(+e.target.value)}><option value="8">8 位导出</option><option value="10">10 位 HEVC</option></select>
   {item&&<Tool i={Download} t="按选中片段的时间范围导出所有图层" className="ls-line" disabled={busy||!!draft||!!anchor} onClick={()=>render(item.start,item.end)}>导出片段</Tool>}
   <Tool i={Download} t="导出全片" className="ls-cta" disabled={busy||!!draft||!!anchor} onClick={()=>render(0,frames)}>导出全片</Tool>
   <Tool i={focus?Minimize2:Maximize2} t={focus?'退出专注':'专注模式'} onClick={()=>expand(!focus)}/>
  </div>
  {(data.stale||data.task?.state==='running'||data.task?.state==='error')&&<div className="ls-warn">{data.stale?'原工程发生变化，请确认当前分层版本。 ':''}{data.task?.message} {data.task?.state==='running'?Math.round(data.task.progress||0)+'%':''}</div>}
  {why&&<div className="ls-warn ls-why">{why}，当前为浏览器兼容预览。<button onClick={()=>setWhy('')}>关闭</button></div>}
  <div className="ls-upper">
   <div className="ls-frame ls-monitor">
    <Monitor {...common} {...{gpuRun,playingGPU,engine}}/>
    <div className="ls-transport">
     <div className="ls-row"><span className="ls-tc">{clock(frame,fps)}</span><span className="ls-dim"> / {clock(frames,fps)}</span></div>
     <div className="ls-row"><Tool i={ChevronLeft} t="上一帧" onClick={()=>seek(frame-1)}/><Tool i={playing?Pause:Play} className="ls-play" t={playing?'暂停':'播放'} onClick={toggle}/><Tool i={ChevronRight} t="下一帧" onClick={()=>seek(frame+1)}/></div>
     <div className="ls-row ls-end">
      <span className="ls-chip"><i/>{doc.width} × {doc.height} · {Number(fps.toFixed(2))} fps</span>
      {!proxy&&useGPU&&<Tool t="原生时间线合成" className="ls-mode ls-native" aria-pressed={nativeOn} onClick={()=>{play(false);enableNative(v=>!v)}}>{!nativeOn?'缓存':nativePlan?.count===0?'仅缓存':gpuRun?(nativePath.current==='native'?'原生帧':nativePath.current==='host'?'本机合成':'缓存帧'):'原生优先'}</Tool>}
      <Tool t="GPU 时间线预览" className="ls-mode" aria-pressed={useGPU} onClick={()=>{play(false);enableGPU(v=>!v);setWhy('')}}>{useGPU?gpuRun&&!gpuReady?'预载中':'GPU':'兼容'}</Tool>
      {hasProxy&&<Tool className={'ls-mode'+(forced?' ls-forced':'')} t={proxy?'切换到原片':'切换到代理'} aria-pressed={proxy} onClick={()=>{play(false);preferProxy(!proxy)}}>{forced?'强制代理':proxy?(liveProxy?'代理':'代理优先'):'原片'}</Tool>}
      {decoding&&<small className="ls-loading">载入声音</small>}<Tool i={muted?VolumeX:Volume2} t={muted?'开启声音':'预览静音'} onClick={()=>mute(!muted)}/></div>
    </div>
   </div>
   <div className="ls-frame ls-inspector">
    <div className="ls-tabs"><Tool t="画面素材库" aria-pressed={tab===3} onClick={showSources}>原片</Tool><Tool i={Layers3} t="片段属性" aria-pressed={!tab} onClick={()=>setTab(0)}>片段属性</Tool><Tool i={Sparkles} t="AI 协同" aria-pressed={tab===1} onClick={()=>{calibrate(null);setTab(1)}}>AI 协同 {doc.proposals.length||''}</Tool><Tool t="工程与分层导出" aria-pressed={tab===2} onClick={()=>{calibrate(null);setTab(2)}}>工程</Tool></div>
    <div className="ls-properties" key={tab+'-'+selected}>{tab===3?<SourceShelf {...common}/>:tab===2?<Overview {...common}/>:tab===1?<Proposals {...common} doc={data.doc} busy={waiting} previewId={previewId} audition={audition}/>:<Inspector {...common}/>}</div>
   </div>
  </div>
  <TrackArea {...common} busy={busy||!!anchor}/>
  {camera&&<CameraReader {...{pid,video,frame,doc,seek}} close={()=>setCamera(false)}/>}
  {colorOpen&&<ColorStudio {...{doc,data,frame,action,seek,busy}} close={()=>setColorOpen(false)}/>}
 </div>
}
export default function LayerStudio({project,api,busy,choose}){
 const [data,load]=useState(null),[error,fail]=useState(''),[saving,working]=useState(false)
 const path='/projects/'+project.id+'/layers'
 const serial=useRef(0),guard=useRef(false)
 const reload=useCallback(async()=>{
  if(guard.current)return
  const n=++serial.current
  try{const d=await api(path);if(n===serial.current)load(old=>old?.doc&&d.doc?.version===old.doc.version?{...d,doc:old.doc}:d)}
  catch(e){if(n===serial.current)fail(e.message)}
 },[api,path])
 useEffect(()=>{reload();return()=>{serial.current++}},[reload])
 const running=data?.task?.state==='running'
 useEffect(()=>{const h=setInterval(reload,running?1150:5000);return()=>clearInterval(h)},[running,reload])
 async function action(action,extra={},signal){
  // Read-only scopes and matching may be superseded by another frame or slider move.
  if(['colorPreview','colorMatch','colorTrack','colorLive','colorSegment'].includes(action))return api(path,{method:'POST',signal,body:{action,version:data?.doc?.version??0,...extra}})
  if(guard.current)return
  serial.current++;guard.current=true;working(true);fail('')
  try{
   const d=await api(path,{method:'POST',body:{action,version:data?.doc?.version??0,...extra}})
   if(!['preview','audit','originFrame','compoundFrame'].includes(action))load(d)
   return d
  }catch(e){if(extra.colors)throw e;fail(e.message)}
  finally{guard.current=false;working(false)}
 }
 return <>
  {error&&<div role="alert" className="ls-error">{error}<button onClick={()=>{fail('');reload()}}>刷新</button><button onClick={()=>fail('')}>关闭</button></div>}
  {data?.doc?<Studio pid={project.id} data={data} choose={choose} action={action} busy={saving||running||!!busy} fail={fail}/>:<div className="ls50">
   <div className="ls-frame ls-center"><Layers3 size={32} color="#c4f285"/><h2>建立分层时间线</h2>
    <p>{!data?'正在读取工程…':data.task?.message||'从当前剪辑建立画面、图文和声音轨道，在本地预览修改。'}</p>
    {!project.scenes?.length?<><p>从一条视频开始剪辑，同期声会单独放在音效轨。也可从一张照片建立五秒的时间线。</p>
    <Tool i={Plus} t="从本机原片起剪" className="ls-cta" disabled={!data||running||saving||!!busy}
       onClick={()=>choose(path=>action('prepare',{direct:true,path}))}>{running?'正在准备素材…':'从本机原片起剪'}</Tool></>:<>
    <Tool i={Plus} t="建立分层时间线" className="ls-cta" disabled={!data||running||saving||!!busy} onClick={()=>action('prepare',{direct:true})}>{running?'处理中 '+Math.round(data.task.progress||0)+'%':'原片直接上时间线'}</Tool>
    <button className="ls-line" disabled={!data||running||saving||!!busy} onClick={()=>action('prepare')}>兼容模式 · 预渲染底片</button></>}
   </div>
  </div>}
 </>
}
