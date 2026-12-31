import {test} from 'node:test'
import assert from 'node:assert/strict'
import {dragRuler} from './seek-scrub.js'

function setup(t){
 const saved=new Map(),patch=(k,v)=>{saved.set(k,globalThis[k]);globalThis[k]=v}
 t.after(()=>{for(const [k,v] of saved)v===undefined?delete globalThis[k]:globalThis[k]=v})
 const pending=new Map()
 let id=1
 patch('window',new EventTarget())
 patch('requestAnimationFrame',fn=>{pending.set(id,fn);return id++})
 patch('cancelAnimationFrame',n=>pending.delete(n))
 function tick(){
  const batch=[...pending.values()]
  pending.clear()
  for(const fn of batch)fn()
 }
 const visits=[],hints=[],requests=[]
 const screen=new EventTarget(),bar=new EventTarget()
 let capture=false,hidden=null,left=0
 const fake=(n,warm)=>({dataset:{clip:String(Math.floor(n/100)),offset:'0',start:String(Math.floor(n/100)*100)},currentTime:(n%100)/30,seeking:warm,readyState:warm?1:4})
 let active=fake(10,false)
 screen.querySelector=q=>q.includes('seek-preload')?hidden:active
 bar.closest=()=>({querySelector:()=>screen})
 bar.getBoundingClientRect=()=>({left,width:500})
 bar.setPointerCapture=()=>{capture=true}
 bar.hasPointerCapture=()=>capture
 bar.releasePointerCapture=()=>{capture=false}
 const prime={
  fps:30,
  prepare(n){
   const v=fake(n,true),warm=active.dataset.clip!==v.dataset.clip
   requests.push(n);hidden=warm?v:null;return {id:v.dataset.clip,warm}
  },
  discard:()=>{hidden=null}
 }
 const start=(x=32)=>dragRuler({currentTarget:bar,pointerId:1,clientX:x},{
  bar,frameCount:500,origin:10,prime,
  seek:n=>{visits.push(n);active=fake(n,false)},
  indicator:n=>hints.push(n)
 })
 const send=(type,x,pointerId=1)=>bar.dispatchEvent(Object.assign(new Event(type),{pointerId,clientX:x}))
 return {prime,visits,requests,hints,start,tick,send,captured:()=>capture,hidden:()=>hidden,shift:x=>{left=x}}
}

test('ruler uses one seek in flight, retires a reversal and commits release exactly once',t=>{
 const d=setup(t);d.start()
 for(let x=102;x<=170;x++)d.send('pointermove',x)
 d.tick()
 const old=d.hidden()
 d.send('pointermove',210);d.tick()
 assert.deepEqual(d.requests,[170])
 d.send('pointermove',130)
 Object.assign(old,{readyState:4,seeking:false});d.tick()
 assert.deepEqual(d.visits,[32])
 assert.deepEqual(d.requests,[170,130])
 Object.assign(d.hidden(),{readyState:4,seeking:false});d.tick()
 assert.deepEqual(d.visits,[32,130])
 d.send('pointerup',306)
 d.send('pointermove',490);d.tick()
 assert.deepEqual(d.visits,[32,130,306])
 assert.equal(d.hints.at(-1),null);assert.equal(d.hidden(),null);assert.equal(d.captured(),false)
})

test('ruler ignores unrelated pointers and restores the original frame on cancellation',t=>{
 const d=setup(t);d.start()
 d.send('pointermove',150,4);d.send('pointerup',150,4);d.tick()
 assert.deepEqual(d.requests,[])
 d.send('pointermove',140);d.tick()
 d.send('pointercancel',160);d.send('pointerup',170);d.tick()
 assert.deepEqual(d.visits,[32,10]);assert.equal(d.hidden(),null)
 d.start(201)
 window.dispatchEvent(new Event('blur'));d.tick()
 assert.deepEqual(d.visits,[32,10,201,10])
})

test('ruler keeps a direct click stable if zoomed timeline scrolls before pointer-up',t=>{
 const d=setup(t);d.start(499);d.shift(-120)
 d.send('pointerup',499);d.tick()
 assert.deepEqual(d.visits,[499]);assert.deepEqual(d.requests,[])
})

test('ruler coalesces same-clip movement and clamps outside project bounds',t=>{
 const d=setup(t);d.start()
 for(let x=42;x<=76;x++)d.send('pointermove',x)
 d.tick()
 assert.deepEqual(d.visits,[32,76])
 d.send('pointermove',-8);d.tick();d.tick()
 assert.deepEqual(d.visits,[32,76,0])
 d.send('pointerup',530);d.tick()
 assert.deepEqual(d.visits,[32,76,0,499])
})

test('a decoded drag is committed before seeking, and pointer-up takes the last request',t=>{
 const d=setup(t),events=[]
 let wake,ready=false
 d.prime.prepare=(n,notify)=>{wake=notify;return {id:'v',warm:true,exact:()=>ready}}
 d.prime.commit=(n,mode)=>events.push([mode,n,d.visits.at(-1)])
 d.start();d.send('pointermove',76);d.tick()
 assert.deepEqual(d.visits,[32])
 ready=true;wake()
 assert.deepEqual(d.visits,[32,76])
 ready=false;d.send('pointermove',107);d.tick();d.send('pointerup',107)
 ready=true;wake();d.tick()
 assert.deepEqual(events,[['drag',76,32],['release',107,76]])
 assert.deepEqual(d.visits,[32,76,107])
})

test('unsupported decoding falls back to video for the rest of the gesture',t=>{
 const d=setup(t),prepare=d.prime.prepare
 let calls=0
 d.prime.prepare=(n,notify)=>notify?(calls++,{id:'v',warm:true,exact:()=>null}):prepare(n)
 d.prime.commit=()=>assert.fail('unsupported gesture should not force decoder on release')
 d.start();d.send('pointermove',61);d.tick();d.tick();d.tick()
 d.send('pointermove',80);d.tick();d.send('pointerup',81)
 assert.equal(calls,1)
 assert.deepEqual(d.visits,[32,61,80,81])
})
