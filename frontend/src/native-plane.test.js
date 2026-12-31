import {test} from 'node:test'
import assert from 'node:assert/strict'
import {liveWindow} from './native-plane.js'

const clip=(i)=>({id:'v'+i,source:'s',start:100+i*10,end:110+i*10,offset:5,kind:'video'})
function fixture(t,count,art=false){
 const workers=[],stats={}
 const Saved=globalThis.Worker
 globalThis.Worker=class {
  constructor(){workers.push(this)}
  postMessage(x){this.msg=x}
  terminate(){this.closed=true}
  emit(data){this.onmessage({data})}
 }
 t.after(()=>{if(Saved)globalThis.Worker=Saved;else delete globalThis.Worker})
 const r={ids:Array.from({length:15},(_,i)=>i*2),...(art?{artUrl:'fixture'}:{screenUrl:'fixture'})}
 const main=Array.from({length:count},(_,i)=>clip(i))
 const window=liveWindow({clips:{s:r}},main,stats,30)
 t.after(()=>window.close())
 return {window,workers,main,stats}
}
test('backpressure is not completion and premature reads remain bounded',t=>{
 const {window:w,workers,main}=fixture(t,5)
 for(let j=0;j<26;j++)w.advance(j)
 assert.equal(workers.length,2)
 workers[0].emit({full:true,buffered:3,total:90*1024*1024})
 w.advance(26)
 assert.equal(workers.length,2)
 assert.equal(w.take(main[0],assert.fail),null)
 assert.equal(workers[0].closed,true)
 w.advance(27);w.advance(38)
 assert.equal(workers.length,3)
})
test('a repeated plane is retained only until the last requested occurrence',t=>{
 const {window:w,workers,main}=fixture(t,1,true)
 w.advance(0);w.advance(12)
 workers[0].emit({complete:true,buffered:10})
 const a=w.take(main[0],assert.fail)
 a.request(5,11)
 assert.equal(workers[0].msg.high,9)
 workers[0].emit({plane:{n:5,until:9,x:0,y:0,w:0,h:0}})
 assert.equal(a.frame(5),a.frame(8));assert.equal(a.ready(9),false)
 a.request(8,10);assert.equal(a.ready(5),false);assert.equal(a.ready(8),true)
 a.request(9,12);assert.equal(a.ready(8),false)
 a.close();assert.equal(workers[0].closed,true)
})
test('mismatched camera identity never reaches the surface',t=>{
 const {window:w,workers,main}=fixture(t,1)
 w.advance(0);w.advance(12)
 workers[0].emit({complete:true,buffered:10})
 let error,closed=0
 const dec=w.take(main[0],e=>error=e.message,{add:assert.fail},{})
 dec.request(100,3)
 workers[0].emit({frame:{timestamp:5,close(){closed++}},sourceId:11,sourcePts:200})
 assert.equal(closed,1);assert.ok(error);assert.equal(dec.ready(),false)
})
