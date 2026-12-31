// Bounds apply to decoded frames held by the application, not internal
// driver surfaces. Reserve extra planes for the current clip before the next cut.
export function frameCost(w,h){
 return Math.ceil(w/2)*Math.ceil(h/2)*6
}
export function frameBudget(width,height){
 const cost=frameCost(width,height)
 // 4K: 7 active + 3 ready frames, typically ~119 MiB of NV12 data
 const units=Math.max(5,Math.min(30,Math.floor(128*1024*1024/cost)))
 const current=Math.min(8,Math.max(3,Math.ceil(units*.65)))
 return {units,cost,current,next:Math.min(4,Math.max(2,units-current))}
}
export function lookahead(fps,ms){
 // Cover the slowest recent start plus some extra time for contention.
 return Math.ceil(fps*Math.max(.78,Math.min(2.25,(ms*2+360)/1000)))
}
export function ledger(stats){
 const m=stats.queue={held:0,peak:0,bytes:0,peakBytes:0,released:0}
 return {
  add(frame){
   ++m.held
   m.bytes+=frameCost(frame.codedWidth,frame.codedHeight)
   m.peak=Math.max(m.peak,m.held);m.peakBytes=Math.max(m.peakBytes,m.bytes)
  },
  drop(frame){
   m.bytes-=frameCost(frame.codedWidth,frame.codedHeight)
   --m.held;++m.released;frame.close()
  }
 }
}


// Active and prefetch slots are distinct. A full prefetch queue must never
// kick a valid composition back to the browser's independent video clocks.
export const MAX_LIVE=5, MAX_DECODERS=8
export function multiPlan(budget,live,awaiting,initial=false){
 if(live>MAX_LIVE)throw Error('当前同时播放的视频层过多，切换兼容播放')
 const slots=Math.min(awaiting,MAX_DECODERS-live)
 // 24 4K NV12 picture equivalents, independent of the number of effects.
 // This is a target, not a bound on driver or in-flight allocations.
 const units=Math.max(15,Math.min(48,Math.floor(288*1024**2/budget.cost)))
 const reserve=budget.cost>=8000000?2:3
 const depth=Math.floor((units-reserve*slots)/Math.max(live,1))
 return {slots,units,depth:initial?3:Math.max(3,Math.min(budget.current,depth)),reserve}
}
