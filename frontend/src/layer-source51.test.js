import test from 'node:test'
import assert from 'node:assert/strict'
import {pictureUrl,activeBox,overlayOpacity,ringArc,placeShot,videoSpans,stackClips,cropStyle} from './layer-time.js'
const uid=()=>String(Math.random())
const first={kind:'video',id:'a',start:2,end:22,source:'old',name:'raw',offset:4,crop:[0,140,3200,1800]}
const second={...first,id:'b',start:22,end:42,offset:24}
const cue={id:'c',kind:'caption',start:0,end:23}
const media={d:{kind:'video',frames:36,name:'new'}}
const doc={media,frames:60,items:[first,second,cue]}

test('Choosing original respects forceProxy and missing proxies',()=>{
 const m={url:'/original',proxyUrl:'/proxy'}
 assert.equal(pictureUrl(m,false),m.url)
 assert.equal(pictureUrl(m,true),m.proxyUrl)
 assert.equal(pictureUrl({...m,forceProxy:true},false),m.proxyUrl)
 assert.equal(pictureUrl({url:'/original'},true),m.url)
})
test('Trim-and-place retains both handles, source crop and unrelated audio/captions',()=>{
 const ops=placeShot(doc,'d',1,6,8,uid)
 assert.equal(ops.length,3)
 assert.deepEqual(ops[0],{op:'set',id:'a',fields:{end:6}})
 assert.deepEqual(ops[1].item.crop,first.crop)
 assert.equal(ops[1].item.offset,16)
 assert.equal(ops[1].item.start,14)
 assert.equal(ops.at(-1).item.end,14)
 assert.ok(!ops.some(op=>op.id==='c'))
 assert.equal(first.end,22)
})
test('Covering a cut avoids overlap and respects locks and source bounds',()=>{
 const ops=placeShot(doc,'d',1,6,26,uid)
 assert.deepEqual(ops[1].fields,{start:32,offset:34})
 assert.throws(()=>placeShot({...doc,items:[{...second,locked:true}]},'d',0,17,10,uid))
 assert.throws(()=>placeShot(doc,'d',1,2,36,uid))
})
test('Preloading merges only continuous media ranges and keeps layer stacks distinct',()=>{
 const list=videoSpans([second,first,cue])
 assert.equal(list.length,1)
 assert.deepEqual([list[0].start,list[0].end],[2,42])
 assert.equal(first.end,22)
 assert.equal(videoSpans([first,{...second,offset:25}]).length,2)
 assert.equal(stackClips(doc.items).rows,2)
})
test('Fade edges, rotations, elliptical arcs and live tracked offsets',()=>{
 const i={start:11,end:18,opacity:.5,fadeIn:2,fadeOut:2,x:4,y:3,w:25,h:35,rotation:10,
  track:[[1,2,20,30,0,.8],[2,4,21,32,1,.9]]}
 assert.deepEqual(activeBox(i,12),[5,5,26,37,11,.9])
 assert.deepEqual([11,12,13,17].map(n=>overlayOpacity(i,n)),[0,.25,.5,0])
 assert.equal(ringArc([90,90],2,5),'')
 assert.ok(ringArc([75,435],4,6).endsWith(' Z'))
 assert.ok(ringArc([45,315],4,6).includes('0 1 1'))
})
test('Crop uses the original coordinate system at any proxy resolution',()=>{
 const style=cropStyle(first.crop,{width:3840,height:2160,fit:'cover'},{width:3840,height:2160})
 assert.equal(style.width,'120%')
 assert.equal(style.height,'120%')
 assert.equal(style.left,'0%')
 assert.equal(style.top,'-7.777777777777778%')
})

test('adjacent shots with a different crop keep their cut',()=>{
 const a={...first,crop:[0,0,3200,1800]}
 assert.equal(videoSpans([a,second]).length,2)
 assert.equal(videoSpans([first,second]).length,1)
})
