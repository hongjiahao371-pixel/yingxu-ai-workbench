import test from 'node:test'
import assert from 'node:assert/strict'
import {activeBox,motionAt,overlayOpacity} from './layer-time.js'

const keys=[[0,0,-20,.9,0,.5,'out'],[12,0,0,1,0,1,'linear']]
const layer={x:100,y:50,w:80,h:40,start:2,end:17,keyframes:keys,opacity:1}

test('0.52 matching local clock and interpolation for motion and opacity',()=>{
 assert.deepEqual(activeBox(layer,8),[100,47.5,79,39.5,0,1])
 assert.equal(overlayOpacity(layer,8),.9375)
 assert.deepEqual(motionAt(keys,-10),keys[0].slice(1,6))
 assert.deepEqual(motionAt(keys,18),keys[1].slice(1,6))
 assert.deepEqual(activeBox({...layer,keyframes:[]},8),[100,50,80,40,0,1])
})

test('0.52 keyframe transform stacked on tracked geometry and fades',()=>{
 let i={...layer,track:Array.from({length:15},(_,n)=>[100+n,50,80,40,2*n,.8]),fadeIn:12}
 assert.deepEqual(activeBox(i,8),[106,47.5,79,39.5,12,.8])
 assert.equal(overlayOpacity(i,8),.46875)
})

test('0.52 hold, smooth and split inside eased motion',()=>{
 const k=[[0,0,0,1,0,1,'hold'],[6,4,0,1,0,1,'smooth'],[10,8,0,1,0,1,'out']]
 assert.equal(motionAt(k,5)[0],0)
 assert.equal(motionAt(k,6)[0],4)
 assert.equal(motionAt(k,7)[0],4.625)
 const right=keys.map(([frame,...rest])=>[frame-7,...rest])
 assert.deepEqual(motionAt(keys,9),motionAt(right,2))
})