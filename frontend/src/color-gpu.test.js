import assert from 'node:assert/strict'
import test from 'node:test'
import {buildTable} from './color-gpu.js'
import {unpackMatte} from './color-matte.js'

test('neutral 2048-sample grading LUT preserves every channel at float precision',()=>{
 const a=buildTable({})
 assert.equal(a.length,2048*4)
 for(let i=0;i<2048;i++){
  assert.equal(a[i*4],Math.fround(i/2047))
  assert.equal(a[i*4],a[i*4+1])
  assert.equal(a[i*4],a[i*4+2])
  assert.equal(a[i*4+3],1)
 }
})
test('shoulder, exposure, white balance and channel wheels are applied before output quantization',()=>{
 const a=buildTable({exposure:1}),b=buildTable({temp:30}),c=buildTable({mid:[0,0,50]})
 assert.ok(Math.abs(a[4*490]-490/2047*2**(1/2.2))<1e-6)
 assert.equal(a.at(-4),1)
 assert.ok(b[4000]>b[4001]&&b[4001]>b[4002])
 assert.ok(c[4002]>c[4001]&&c[4001]===c[4000])
})
test('extreme curve, contrast and tonal controls never reverse channel ordering along a ramp',()=>{
 const a=buildTable({curve:[100,-100,100],contrast:100,shadows:-100,highlights:100,blacks:100,whites:-100,lift:[100,-100,25],mid:[-100,35,55],gain:[-10,90,-80]})
 for(let j=4;j<a.length;j++)assert.ok(a[j]>=a[j-4]&&a[j]<=1)
})
const uint=n=>[n>>>24,n>>>16&255,n>>>8&255,n&255]
const atom=(name,bytes)=>[...uint(bytes.length+8),...Buffer.from(name),...bytes]
function sampleMp4(ctts=false){
 const avc=atom('avc1',[...new Uint8Array(78),...atom('avcC',[1,100,0,40])])
 const stbl=atom('stbl',[
  ...atom('stsd',[...uint(0),...uint(1),...avc]),
  ...atom('stsz',[0,0,2,1,2].flatMap(uint)),
  ...atom('stsc',[0,1,1,2,1].flatMap(uint)),
  ...atom('stco',[0,1,8].flatMap(uint)),
  ...atom('stss',[0,1,1].flatMap(uint)),
  ...(ctts?atom('ctts',[0,0,0,0]):[])
 ])
 return Uint8Array.from([...atom('mdat',[91,90,89]),...['minf','mdia','trak','moov'].reduce((b,n)=>atom(n,b),stbl)]).buffer
}
test('single-track AVC matte addresses key and delta samples by frame, without clock drift',()=>{
 const {samples,codec}=unpackMatte(sampleMp4(),2)
 assert.equal(codec,'avc1.640028')
 assert.deepEqual(samples.map(x=>x.type),['key','delta'])
 assert.deepEqual(samples.map(x=>[...x.data]),[[91],[90,89]])
})
test('mismatches, fragmented or reordered masks are rejected instead of showing a wrong grade',()=>{
 assert.throws(()=>unpackMatte(sampleMp4(),1))
 assert.throws(()=>unpackMatte(sampleMp4(),901))
 assert.throws(()=>unpackMatte(sampleMp4(true),2))
 assert.throws(()=>unpackMatte(new ArrayBuffer(8),1))
})
