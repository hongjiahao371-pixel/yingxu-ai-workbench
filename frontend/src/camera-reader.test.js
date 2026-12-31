import test from 'node:test'
import assert from 'node:assert/strict'
import {frameMap,precedingKey,byteRun,mappedUses,nearestUse} from './camera-reader.js'
const p=[[4,6,0,-1,1],[16,9,3,0,0],[25,3,1,1,0],[29,3,2,2,0],[32,12,4,3,1]]
test('source: B frames presented by PTS, keyframe by packet index',()=>{
 const m=frameMap(p)
 assert.deepEqual(m.order,[0,2,3,1,4])
 assert.equal(m.byPts.get(3),3)
 assert.equal(precedingKey(p,m.order[1]),0)
 assert.equal(precedingKey(p,4),4)
 assert.throws(()=>frameMap([p[0],p[0]]))
})
test('source: coalescing honors gaps, byte cap and long keyframes',()=>{
 assert.deepEqual(byteRun(p,0,24),{start:4,end:28,next:3})
 assert.deepEqual(byteRun(p,4,5),{start:32,end:44,next:5})
 assert.deepEqual(byteRun(p,2),{start:25,end:44,next:5})
})
test('source: skip missing frames, preserve offset and choose nearby reuse',()=>{
 const items=[5,20].map(start=>({kind:'video',source:'v',offset:1,start,end:start+3}))
 const list=mappedUses([...items,{...items[0],hidden:true}],{v:{ids:[0,5,null,9]}})
 assert.equal(list.length,4)
 assert.deepEqual(nearestUse(list,9,19),{i:22,n:9,delta:0})
 assert.deepEqual(nearestUse(list,6,3),{i:5,n:5,delta:1})
 assert.equal(nearestUse([],0,0),null)
})
