import test from 'node:test'
import assert from 'node:assert/strict'
import {createJump,jumpFrame} from './seek-burst.js'

test('jump: trim offset maps to exact local frame',()=>{
 assert.equal(jumpFrame({start:311,offset:20},315),24)
 assert.equal(jumpFrame({start:311},311),0)
})
test('jump: advancing past an old target never claims a newer seek',()=>{
 const d=createJump(),canvas={style:{},dataset:{}}
 const prev=globalThis.VideoDecoder
 globalThis.VideoDecoder=class {}
 try {
  const item={id:'a',start:0},url='bad:'
  let next=0
  const video={requestVideoFrameCallback(cb){this.cb=cb;return ++next},cancelVideoFrameCallback(id){this.last=id}}
  d.begin(item,1,{},url)
  const first=d.run(canvas,video,item,1,{},url,30)
  d.begin(item,5,{},url)
  const second=d.run(canvas,video,item,5,{},url,30)
  assert.equal(video.last,1)
  first()
  assert.equal(video.last,1)
  video.cb(0,{mediaTime:2/30})
  assert.equal(video.last,1)
  video.cb(0,{mediaTime:5/30})
  assert.equal(video.last,3)
  second()
  assert.equal(canvas.style.visibility,'hidden')
 } finally {d.close();globalThis.VideoDecoder=prev}
})

test('one AVC decoder serves click, promoted drag and release without stale or leaked frames',async t=>{
 const restore=new Map()
 const fake=(k,v)=>{restore.set(k,globalThis[k]);globalThis[k]=v}
 t.after(()=>{for(const [k,v] of restore)v===undefined?delete globalThis[k]:globalThis[k]=v})
 const draws=[],queue=[],closed=[]
 fake('location',new URL('https://local.test/edit'))
 fake('EncodedVideoChunk',class {constructor(x){Object.assign(this,x)}})
 fake('VideoDecoder',class {
  constructor({output}){this.output=output}
  configure(){}
  decode({timestamp}){
   queue.push(()=>this.output({timestamp,displayWidth:3840,displayHeight:2160,
    clone(){return {...this,close(){closed.push('clone')}}},close(){closed.push('original')}}))
  }
  close(){this.state='closed'}
 })
 const reader=()=>({
  async open(){return {codec:'abc',description:[1,2],samples:Array.from({length:5},(_,i)=>({type:'key',start:i,end:i+1}))}},
  async window(samples,index){return {start:index,until:index+1,data:new ArrayBuffer(1)}}
 })
 const d=createJump(reader),wait=()=>new Promise(resolve=>setImmediate(resolve))
 const screen={dataset:{frame:'0'}}
 const v={isConnected:true,dataset:{clip:'cut1',role:'main'},closest:()=>screen,
  requestVideoFrameCallback(){return 1},cancelVideoFrameCallback(){}}
 const c={isConnected:true,dataset:{},style:{},getContext:()=>({drawImage:image=>draws.push(image.timestamp)})}
 const item={id:'cut1',start:0},m={frames:5,width:3840,height:2160},url='/clip.mp4'
 t.after(()=>d.close())
 const display=(n,mode)=>{
  d.begin(item,n,m,url,mode)
  screen.dataset.frame=String(n)
  d.run(c,v,item,n,m,url,30)
 }
 display(0,'click');await wait();queue.shift()()
 assert.equal(c.dataset.mode,'click')
 let signals=0
 const ready=d.prefetch(item,1,m,url,()=>signals++)
 await wait()
 assert(!ready());queue.shift()();assert(ready())
 assert.equal(signals,1);assert.equal(c.dataset.frame,'0')
 display(1,'drag')
 assert.equal(c.dataset.frame,'1')
 assert.equal(c.dataset.decoder,'1')
 d.prefetch(item,2,m,url,()=>signals++)
 await wait();d.discard()
 d.prefetch(item,3,m,url,()=>signals++)
 await wait();display(3,'release')
 queue.shift()();assert.equal(c.style.visibility,'hidden')
 queue.shift()()
 assert.equal(c.dataset.frame,'3')
 assert.equal(c.dataset.mode,'release')
 assert.equal(signals,1)
 assert.deepEqual(draws,[64,128,256])
 assert.equal(d.stats.opens,1);assert.equal(d.stats.reused,3)
 assert.equal(d.stats.adopted,2)
 assert.deepEqual(closed,['original','original','clone','original','original'])
 d.prefetch(item,4,m,url,()=>signals++)
 await wait();queue.shift()();d.discard()
 assert.deepEqual(closed.slice(-2),['original','clone'])
})

test('a failed speculative seek wakes the compatibility path',async()=>{
 const d=createJump(),item={id:'a',start:0}
 try{
  let notices=0
  const ready=d.prefetch(item,0,{},'bad:',()=>notices++)
  await new Promise(resolve=>setImmediate(resolve))
  assert.equal(ready(),null);assert.equal(notices,1)
 }finally{d.close()}
})
