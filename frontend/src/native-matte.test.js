import test from 'node:test'
import assert from 'node:assert/strict'
import {crc32,deflateSync} from 'node:zlib'
import {grayPNG} from './native-matte-png.js'
import {validMatte,openMatte,matteFrame} from './native-matte.js'

function subject(ch='a'){
 const token=ch.repeat(16)
 return {width:3,height:2,frames:20,offset:7,token,url:'/api/projects/abc/layers/files/color55/subject-'+token}
}
const source=masks=>({color:{masks}})
function mock(masks){
 const pending=[],errors=[],record={}
 let closed=0
 const spawn=()=>({
  postMessage({id,path,w,h,reuse}){
   pending.push({path,send:(props={})=>this.onmessage({data:{id,pixels:reuse||new Uint8Array(w*h),bytes:77,...props}})})
  },
  terminate(){closed++}
 })
 const job=openMatte(source(masks),5,31,e=>errors.push(e),record,spawn)
 return {job,pending,errors,stats:record.matte,closed:()=>closed}
}

test('only exact local resources and valid native dimensions are accepted',()=>{
 const s=subject()
 assert.ok(validMatte(s))
 for(const patch of [{url:'https://site'+s.url},{token:'b'.repeat(16)},{width:0},{height:2.2},
   {offset:-1},{frames:901},{width:4096,height:2161},{url:s.url+'/../other'}])
  assert.equal(validMatte({...s,...patch}),false)
 assert.equal(openMatte(null),null)
 assert.equal(openMatte(source([{enabled:false,subject:s}])),null)
 assert.throws(()=>mock(['a','b','c','d'].map(ch=>({subject:subject(ch)}))))
 assert.throws(()=>matteFrame(source([{subject:s}]),7))
})

test('trim, inverse mask outside the tracked interval and distinct same-shot streams',()=>{
 const s=subject(),masks=[{}, {subject:s},{subject:{...s},invert:true},{subject:subject('b'),enabled:false}]
 const {job,pending,stats,closed}=mock(masks)
 const other=mock(masks)
 job.request(5,9)
 assert.equal(job.ready(5),true)
 assert.deepEqual(matteFrame(job.recipe,5).slots,[-1,-2,-2,-1])
 assert.deepEqual(pending.map(p=>p.path),[s.url+'/frames/0',s.url+'/frames/1'])
 assert.throws(()=>matteFrame(job.recipe,7))
 pending[1].send()
 assert.ok(!job.ready(7)&&job.ready(8)&&!other.job.ready(8))
 pending[0].send()
 assert.deepEqual(matteFrame({...job.recipe},7).slots,[-1,0,0,-1])
 assert.equal(stats.heldBytes,12)
 job.request(8,10)
 assert.equal(stats.reused,1)
 assert.equal(job.ready(7),false)
 job.request(27,30)
 assert.ok(job.ready(27))
 assert.equal(matteFrame(job.recipe,27).frames[0],null)
 job.close();job.close();other.job.close()
 pending[2].send()
 assert.equal(closed(),2);assert.equal(stats.heldBytes,0)
 assert.equal(stats.decoded,2)
})

test('all masks must arrive at the same frame, including a fully occluded plane',()=>{
 const {job,pending,stats}=mock(['a','b','c'].map(ch=>({subject:subject(ch)})))
 job.request(12,14)
 assert.equal(pending.length,4)
 pending[0].send();pending[2].send()
 assert.equal(job.ready(12),false)
 pending[1].send()
 assert.equal(job.ready(12),true)
 assert.deepEqual(matteFrame(job.recipe,12).slots,[0,1,2])
 assert.equal(stats.decoded,3)
 job.close()
})

test('stale responses cannot satisfy a new window and a broken frame falls back once',()=>{
 for(const error of [{pixels:new Uint8Array(1)},{error:'missing'},{id:5000}]){
  const {job,pending,errors,closed}=mock([{subject:subject()}])
  job.request(7,9);job.request(12,14)
  pending[0].send();pending[1].send()
  assert.ok(!job.ready(12)&&!job.ready(7))
  pending[2].send(error);pending[3].send()
  assert.equal(errors.length,1);assert.equal(closed(),2)
  assert.ok(!job.ready(12)&&!job.ready(13))
 }
})

// A standards-compliant fixture independent of the worker, with two IDATs.
function png(rows,width){
 const u32=n=>{const b=Buffer.alloc(4);b.writeUInt32BE(n);return b}
 const chunk=(type,payload)=>{
  const data=Buffer.concat([Buffer.from(type),payload])
  return Buffer.concat([u32(payload.length),data,u32(crc32(data))])
 }
 const ihdr=Buffer.concat([u32(width),u32(rows.length),Buffer.from([8,0,0,0,0])])
 const z=deflateSync(Buffer.from(rows.flat()))
 return Uint8Array.from(Buffer.concat([
  Buffer.from('89504e470d0a1a0a','hex'),chunk('IHDR',ihdr),chunk('IDAT',z.subarray(0,5)),
  chunk('IDAT',z.subarray(5)),chunk('IEND',Buffer.alloc(0))
 ])).buffer
}
test('lossless R8 reconstructs all PNG filters, modulo arithmetic and odd row widths',async ()=>{
 const bytes=png([[0,0,128,255],[1,255,2,2],[2,2,3,4],[3,0,0,0],[4,0,0,0]],3)
 const reuse=new Uint8Array(15).fill(255)
 const result=await grayPNG(bytes,3,5,reuse)
 assert.equal(result,reuse)
 assert.deepEqual([...result],[0,128,255,255,1,3,1,4,7,0,2,4,0,2,4])
 await assert.rejects(grayPNG(bytes,4,5))
 await assert.rejects(grayPNG(bytes.slice(0,-3),3,5))
 await assert.rejects(grayPNG(png([[5,0,1,2]],3),3,1))
 await assert.rejects(grayPNG(png([[1,0,1,2,3]],3),3,1))
})
