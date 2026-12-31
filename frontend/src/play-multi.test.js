import {test} from 'node:test'
import assert from 'node:assert/strict'
import {multiPlan,frameBudget,MAX_DECODERS} from './play-budget.js'
import {prepareTimeline} from './play-queue.js'

test('three 4K tracks can prefetch three simultaneous cuts without taking presentation slots',()=>{
 const b=frameBudget(3840,2160)
 const p=multiPlan(b,3,3)
 assert.equal(p.slots,3)
 assert.equal(p.depth,6)
 assert.equal(multiPlan(b,3,3,true).depth,3)
 assert.equal(multiPlan(b,5,5).slots,MAX_DECODERS-5)
 assert.throws(()=>multiPlan(b,6,0))
})

test('three live tracks, staggered prefetch, exact PTS, no double-count on warmup, complete release',t=>{
 let count=0,closed=0
 const requests=[]
 const save={Worker:globalThis.Worker,location:globalThis.location}
 t.after(()=>Object.assign(globalThis,save))
 globalThis.location=new URL('http://127.0.0.1/')
 globalThis.Worker=class{
  postMessage(data){
   if(data.url){this.next=data.first;return}
   requests.push(data.high)
   while(this.next<data.high){
    const frame={timestamp:this.next++,displayWidth:3840,displayHeight:2160,
     codedWidth:3840,codedHeight:2160,close(){closed++}}
    count++
    this.onmessage({data:{frame}})
   }
  }
  terminate(){}
 }
 const items=[],media={}
 for(let j=0;j<6;j++){
  const start=j<3?0:40
  const id='c'+j
  items.push({id,start,end:start+40,source:id,kind:j%3?'overlay':'video',offset:j})
  media[id]={kind:'video',url:'/video/'+id,frames:80}
 }
 const stats={width:3840,height:2160,loads:[]}
 const surface={prepare(){},evict(){},stage(){return true}}
 const q=prepareTimeline({items,media,fps:30},0,false,surface,stats,e=>{throw e})
 q.prepare(0,true);q.prepare(0,true)
 assert.deepEqual(requests,[3,4,5])
 for(let n=0;n<80;n++){
  const {clip,layers,frameFor}=q.prepare(n,false)
  assert.equal(layers.length,2)
  for(const i of [clip,...layers])assert.equal(frameFor(i).timestamp,n-i.start+i.offset)
  q.ahead(n)
 }
 q.close()
 assert.equal(stats.multitrack.peakWorkers,6)
 assert.equal(stats.multitrack.validated,240)
 assert.equal(stats.multitrack.preuploads,156)
 assert.deepEqual(stats.loads.slice(3).map(v=>v.openedAt),[16,17,18])
 assert.equal(stats.queue.held,0)
 assert.equal(count,closed)
})
