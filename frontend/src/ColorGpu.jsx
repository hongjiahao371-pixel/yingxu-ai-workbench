import React,{useLayoutEffect,useRef} from 'react'
import {shaderGrade} from './color-gpu.js'
import {decodeMatte} from './color-matte.js'

function start(canvas,ref){
 const ctrl=new AbortController(),{signal}=ctrl
 const video=document.createElement('video')
 const {id,version,quality,low,high,action,cfg}=ref.current
 const data=canvas.dataset
 const planes=new Map()
 video.muted=true;video.playsInline=true;video.preload='auto'
 let engine,meta,frame=-1,cb=null,frames=0,draws=0,lastCount=0,fps=0,lastTime=0
 let requested=-1,lastSample=0,timer,refresh,buffered=false
 Object.assign(data,{ready:false,frames:0,draws:0,dropped:0,fps:0})
 function error(e){
  if(signal.aborted)return
  ctrl.abort()
  ref.current.onError(e.message||'无法启动实时调色')
 }
 function status(ready){
  if(signal.aborted)return
  const device={ready,renderer:engine.renderer,width:canvas.width,height:canvas.height,fps}
  Object.assign(data,device)
  ref.current.onStatus(device)
 }
 function draw(n,source,forceSample=false){
  if(signal.aborted||!engine||!buffered||n<0)return
  try{
   const {mode,wipe,cfg,subjectIndex,onSample,playing}=ref.current
   const now=performance.now()
   const sample=forceSample||now-lastSample>550
   const pixels=engine.render(source,n,cfg,planes,mode,wipe,subjectIndex,sample)
   frame=n
   Object.assign(data,{draws:++draws,frames,frame,dropped:video.getVideoPlaybackQuality().droppedVideoFrames})
   if(pixels){lastSample=now;onSample(pixels)}
   if(!source&&!playing&&!forceSample){
    clearTimeout(refresh)
    refresh=setTimeout(()=>draw(frame,null,true),140)
   }
   if(data.ready!=='true')status(true)
   if(playing&&now-lastTime>=1000){
    fps=+((frames-lastCount)*1000/(now-lastTime)).toFixed(1)
    lastTime=now;lastCount=frames;status(true)
   }
  }catch(e){error(e)}
 }
 function schedule(){
  if(signal.aborted||cb!==null||!ref.current.playing)return
  cb=video.requestVideoFrameCallback((_,info)=>{
   cb=null
   if(!ref.current.playing||signal.aborted)return
   const n=Math.round(info.mediaTime*meta.fps)
   if(n>high){seek(low);return}
   if(!video.seeking&&requested===-1&&n>=low&&n!==frame){
    frames++
    draw(n,video)
    ref.current.onFrame(n)
   }
   schedule()
  })
 }
 function cancel(){
  if(cb!==null)video.cancelVideoFrameCallback(cb)
  cb=null
 }
 function play(){
  if(!meta||signal.aborted||!buffered)return
  if(!ref.current.playing){
   cancel();video.pause();return
  }
  if(video.paused){
   lastTime=performance.now();lastCount=frames
   video.play().catch(e=>{if(e.name!=='AbortError')error(e)})
  }
  schedule()
 }
 function seek(n){
  if(!buffered||signal.aborted)return
  cancel()
  requested=n
  video.currentTime=(n+.18)/meta.fps
 }
 async function load(){
  if(!video.requestVideoFrameCallback)throw Error('浏览器不支持视频逐帧回调')
  meta=await action('colorLive',{id,version,quality},signal)
  if(signal.aborted)return
  if(!meta.url||!(meta.fps>0)||meta.version!==version||meta.offset!==low)throw Error('底片或工程版本已变化')
  const url=new URL(meta.url,location.href)
  if(url.origin!==location.origin)throw Error('底片应来自本地工程')
  video.src=url.href
  const ready=new Promise((resolve,reject)=>{
   video.addEventListener('loadeddata',resolve,{once:true,signal})
   video.addEventListener('error',()=>reject(Error('浏览器无法解码底片')),{once:true,signal})
  })
  await ready
  if(signal.aborted)return
  if(Math.round(video.duration*meta.fps)<=high)throw Error('底片时长不足，无法定位该镜头')
  canvas.width=video.videoWidth;canvas.height=video.videoHeight
  engine=shaderGrade(canvas)
  status(false)
  for(const {subject} of cfg.masks||[]){
   if(subject&&!planes.has(subject.url))planes.set(subject.url,await decodeMatte(subject,signal))
  }
  if(signal.aborted)return
  video.addEventListener('seeked',()=>{
   if(video.seeking||requested<0)return
   const n=requested
   requested=-1;clearTimeout(timer)
   if(ref.current.playing){frames++;ref.current.onFrame(n)}
   draw(n,video);play()
  },{signal})
  video.addEventListener('ended',()=>{if(ref.current.playing)seek(low)},{signal})
  video.addEventListener('error',()=>error(Error('底片播放中断')),{signal})
  buffered=true;seek(ref.current.n)
 }
 canvas.addEventListener('webglcontextlost',()=>error(Error('GPU 连接中断')),{signal})
 timer=setTimeout(()=>error(Error('等待底片或蒙版超时')),120000)
 load().catch(error)
 return {
  stop(){
   ctrl.abort();cancel();clearTimeout(timer);clearTimeout(refresh)
   video.pause();video.removeAttribute('src');video.load()
   engine?.dispose();planes.clear()
  },
  redraw(){draw(frame,null)},
  sync(){
   if(!buffered||signal.aborted)return
   const {playing,n}=ref.current
   if(!playing&&(n!==frame||requested>=0)&&requested!==n)seek(n)
   play()
  }
 }
}

export function LiveGrade(props){
 const canvas=useRef(),ref=useRef(),controller=useRef()
 ref.current=props
 const {id,version,quality,cfg,mode,wipe,subjectIndex,n,playing}=props
 const urls=JSON.stringify((cfg.masks||[]).filter(m=>m.subject).map(m=>m.subject.url))
 useLayoutEffect(()=>{
  ref.current.onStatus(null);ref.current.onSample(null)
  const player=controller.current=start(canvas.current,ref)
  return ()=>player.stop()
 },[id,quality,version,urls])
 useLayoutEffect(()=>controller.current.redraw(),[cfg,mode,wipe,subjectIndex])
 useLayoutEffect(()=>controller.current.sync(),[n,playing])
 return <canvas ref={canvas} className="cs-gpu" aria-label="GPU 实时调色画面"/>
}
