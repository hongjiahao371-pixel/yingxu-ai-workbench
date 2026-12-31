import test from 'node:test'
import assert from 'node:assert/strict'
import {compactIndex,packetPlan,windowAt,nativeRanges,NATIVE_BLOCK} from './native-packets.js'

const packets=[[100,6,0,-1,1],[107,9,3,0,0],[117,3,1,1,0],[120,3,2,2,0],[135,4,4,3,1]]
const meta={bytes:139,frames:5,packets}
test('native: trim in presentation order including repeated indices and B references',()=>{
 const ids=[null,1,1,2,3,null]
 const {runs:[r]}=compactIndex(meta,ids,1,5)
 assert.deepEqual(r.packets,packets.slice(0,4))
 assert.deepEqual([...r.positions],[2,2,3,1])
 const {targets,demand}=packetPlan(r,ids,meta.bytes)
 assert.deepEqual([...demand],[3,3,4,4])
 assert.deepEqual([...targets],[[1,1],[2,2],[3,3]])
})
test('native: start at sync PTS, retain the preceding sync for open GOP B frames',()=>{
 assert.equal(compactIndex(meta,[4],0,1).runs[0].key,4)
 const p=packets.map(a=>a.slice())
 p[1][4]=1
 const [run]=compactIndex({...meta,packets:p},[1],0,1).runs
 assert.equal(run.key,0)
})
test('native: sparse sampled ranges skip independent GOPs and stay within media extent',()=>{
 const p=Array.from({length:240},(_,i)=>[i*3,3,i,i,Number(i%30===0)])
 const ids=[2,7,100,228,229]
 const runs=compactIndex({packets:p,frames:p.length,bytes:720},ids,0,ids.length).runs
 assert.deepEqual(runs.map(r=>[r.first,r.end,r.key,r.stop]),[[0,2,0,8],[2,3,90,101],[3,5,210,230]])
 for(const r of runs)packetPlan(r,ids,720)
 assert.throws(()=>packetPlan(runs[2],ids,680))
})
test('native: anomalous recipes, duplicate PTS or unsorted bytes fail closed',()=>{
 for(const ids of [[2,1],[2,null],[1.5],[7],[-1],[0,NaN],[]]){
  assert.throws(()=>compactIndex(meta,ids,0,ids.length))
 }
 const p=packets.map(a=>a.slice())
 p[2][2]=0
 assert.throws(()=>compactIndex({...meta,packets:p},[1],0,1))
 const r=compactIndex(meta,[4],0,1).runs[0]
 assert.throws(()=>packetPlan({...r,packets:[[135,5,4,3,1]]},[4],139))
 assert.throws(()=>packetPlan({...r,packets:[...r.packets,...r.packets]},[4],139))
})
test('native: compressed windows allow interleaved audio, cap byte size',()=>{
 assert.deepEqual(windowAt(packets,0,20),{start:100,stop:120,until:3})
 assert.deepEqual(windowAt(packets,4,1),{start:135,stop:139,until:5})
 assert.throws(()=>windowAt(packets,-1))
})
test('native: range reader splits large IDR, checks ETag and Content-Range',async t=>{
 const total=NATIVE_BLOCK+100,meta={requests:0,readBytes:0,maxRequest:0,maxWindow:0}
 const ctrl=new AbortController()
 let etag='v1',totalReported=total
 t.mock.method(globalThis,'fetch',async(_,o)=>{
  assert.equal(o.signal,ctrl.signal)
  const [lo,hi]=o.headers.Range.slice(6).split('-').map(Number)
  return new Response(new Uint8Array(hi-lo+1),{status:206,headers:{etag,'content-range':'bytes '+lo+'-'+hi+'/'+totalReported}})
 })
 const read=nativeRanges('/media',total,meta,ctrl.signal)
 const b=await read({start:0,stop:total})
 assert.equal(b.byteLength,total)
 assert.equal(meta.requests,2);assert.equal(meta.maxRequest,NATIVE_BLOCK)
 etag='v2'
 await assert.rejects(read({start:1,stop:7}))
 etag='v1';totalReported=total+1
 await assert.rejects(read({start:1,stop:7}))
})
