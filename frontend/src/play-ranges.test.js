import test from 'node:test'
import assert from 'node:assert/strict'
import {BLOCK,rangeReader,indexAVC,windowFor} from './play-ranges.js'
import {frameBudget,ledger,lookahead} from './play-budget.js'
test('4K 解码队列有界，关闭释放，超慢输入的预载时间受限',()=>{
 const stats={},memory=ledger(stats),frame={codedWidth:3840,codedHeight:2160,close(){this.closed=true}}
 assert.deepEqual(frameBudget(3840,2160),{units:10,cost:12441600,current:7,next:3})
 memory.add(frame);memory.drop(frame)
 assert.equal(stats.queue.held,0);assert.equal(stats.queue.peakBytes,12441600)
 assert.equal(stats.queue.bytes,0);assert(frame.closed)
 assert(lookahead(30,90)<lookahead(30,360));assert.equal(lookahead(30,20000),68)
})
test('从当前帧读到片尾之前，2 MiB 切窗且不重复相邻帧',()=>{
 const a=Array.from({length:18},(_,i)=>({start:i*524288,end:(i+1)*524288}))
 assert.deepEqual(windowFor(a,6,18),{start:6*524288,stop:10*524288,until:10})
 assert.equal(windowFor(a,10,11).until,11)
 assert.throws(()=>windowFor(a,19,18))
})
test('分段读取跨大帧，相邻范围严格拼接，拒绝媒体悄悄变动',async t=>{
 let tag='"a"',calls=[]
 t.mock.method(globalThis,'fetch',async(url,{headers})=>{
  let [a,b]=headers.Range.slice(6).split('-').map(Number)
  calls.push([a,b])
  const data=new Uint8Array(b-a+1);data.fill(calls.length)
  return new Response(data,{status:206,headers:{etag:tag,'Content-Range':'bytes '+a+'-'+b+'/'+(BLOCK+500)}})
 })
 const stats={requests:0,readBytes:0,maxRequest:0,maxWindow:0}
 const r=rangeReader('/clip',stats,()=>{}),s=[{start:5,end:BLOCK+19}]
 const w=await r.window(s,0,1)
 assert.deepEqual(calls,[[5,BLOCK+4],[BLOCK+5,BLOCK+18]])
 assert.equal(new Uint8Array(w.data)[BLOCK],2)
 assert.equal(stats.maxRequest,BLOCK)
 tag='"b"';await assert.rejects(()=>r.window(s,0,1))
})
test('不信任损坏索引或不支持范围读取的服务器',async t=>{
 t.mock.method(globalThis,'fetch',async()=>new Response('data'))
 await assert.rejects(()=>rangeReader('/clip',{},()=>{}).open(10))
 assert.throws(()=>indexAVC(new ArrayBuffer(50),3,10000))
 assert.throws(()=>indexAVC(new ArrayBuffer(10),-1,10000))
})
