// Drag preview uses one in-flight seek and one replaceable target. A slow
// decoder may skip intermediate *pointer requests*, never a playback frame.
// The real timeline frame is committed after the target decoder is ready;
// pointer-up always commits the original exact target, even under backpressure.
export function dragRuler(event,{bar,frameCount,origin,seek,prime,indicator}){
 const el=event.currentTarget,id=event.pointerId
 const root=el.closest('.ls50'),screen=root?.querySelector('.ls-screen')
 const position=e=>{
  const box=bar.getBoundingClientRect()
  return Math.min(frameCount-1,Math.max(0,Math.floor((e.clientX-box.left)*frameCount/box.width)))
 }
 const first=position(event)
 let lastX=event.clientX,desired=first,shown=first,inflight=null,stopped=false,raf=0,dragging=false,direction=0,compat=false
 function update(e){
  if(e.pointerId!==id||stopped||e.clientX===lastX)return
  lastX=e.clientX
  const next=position(e)
  if(next===desired)return
  const step=Math.sign(next-desired)
  // Discard the old speculative seek on a reversal, including its callback.
  if(direction&&direction!==step&&inflight?.warm){inflight=null;prime.discard?.()}
  direction=step;desired=next;dragging=true
  indicator(next)
  if(!raf)raf=requestAnimationFrame(tick)
 }
 function matches(video,n){
  if(!video||video.seeking||video.readyState<2)return false
  const source=n-Number(video.dataset.start)+Number(video.dataset.offset||0)
  return Math.abs(source-video.currentTime*prime.fps)<.5
 }
 function tick(){
  raf=0
  if(stopped)return
  const v=screen?.querySelector('video[data-role="main"]')
  if(inflight){
   const target=inflight.warm?screen.querySelector('video[data-role="seek-preload"]'):v
   const ready=inflight.exact?inflight.exact():target?.dataset.clip===inflight.id&&matches(target,inflight.frame)
   if(inflight.exact&&(ready===null||(!ready&&performance.now()-inflight.since>=145))){
    // Unsupported AVC layout, decode error or a stalled decoder. Keep this
    // gesture on the established video/preload path, including pointer-up.
    inflight=null;compat=true;prime.discard?.()
    tick();return
   }
   if(!ready&&performance.now()-inflight.since<145){
    raf=requestAnimationFrame(tick);return
   }
   if(inflight.warm&&(ready||desired===inflight.frame)){
    shown=inflight.frame
    if(inflight.exact)prime.commit?.(shown,'drag')
    seek(shown)
   }
   inflight=null
   if(shown!==desired)raf=requestAnimationFrame(tick)
   return
  }
  if(shown===desired)return
  const item=prime.prepare?.(desired,compat?null:()=>{
   if(stopped||!inflight?.exact||inflight.exact()===false)return
   cancelAnimationFrame(raf);tick()
  })
  if(!item){shown=desired;seek(shown);return}
  inflight={frame:desired,since:performance.now(),id:item.id,warm:item.warm,exact:item.exact}
  if(!item.warm){
   shown=desired;seek(shown)
  }
  raf=requestAnimationFrame(tick)
 }
 // A seek can complete between display refreshes. Wake the scheduler
 // immediately on the target decoder, but retain the rAF timeout for errors.
 function decoded(e){
  if(stopped||!inflight||e.target.dataset.clip!==inflight.id)return
  if(!matches(e.target,inflight.frame))return
  cancelAnimationFrame(raf);tick()
 }
 function finish(e,cancel=false){
  if(stopped||(e?.pointerId!=null&&e.pointerId!==id))return
  if(e?.type==='pointerup')update(e)
  stopped=true;cancelAnimationFrame(raf)
  el.removeEventListener('pointermove',update)
  el.removeEventListener('pointerup',finish)
  el.removeEventListener('pointercancel',cancelled)
  el.removeEventListener('lostpointercapture',cancelled)
  window.removeEventListener('blur',cancelled)
  screen?.removeEventListener('seeked',decoded,true)
  indicator(null)
  if(el.hasPointerCapture(id))el.releasePointerCapture(id)
  const final=cancel?origin:desired
  if(!cancel&&!compat&&dragging&&final!==shown)prime.commit?.(final,'release')
  if(dragging||cancel)prime.discard?.()
  if(final!==shown)seek(final)
 }
 const cancelled=e=>finish(e,true)
 el.setPointerCapture(id)
 el.addEventListener('pointermove',update)
 el.addEventListener('pointerup',finish)
 el.addEventListener('pointercancel',cancelled)
 el.addEventListener('lostpointercapture',cancelled)
 window.addEventListener('blur',cancelled)
 screen?.addEventListener('seeked',decoded,true)
 seek(first)
 return ()=>finish(null,true)
}
