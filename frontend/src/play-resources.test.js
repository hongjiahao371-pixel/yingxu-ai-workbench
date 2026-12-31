import test from 'node:test'
import assert from 'node:assert/strict'
import {createTextures} from './play-resources.js'

function fake(){
 const alive=new Set(),commands=[]
 const gl={
  NO_ERROR:0,getError:()=>0,getParameter:()=>8192,
  createTexture(){const t={};alive.add(t);return t},
  deleteTexture(t){assert(alive.delete(t))},
  bindTexture(_,t){if(t)assert(alive.has(t))},
  texParameteri(){},
  texImage2D(){commands.push('upload')}
 }
 const stats={}
 const bank=createTextures(gl,stats)
 return {bank,gl,alive,commands,c:stats.textures}
}

const img={displayWidth:3840,displayHeight:2160}
const bytes=3840*2160*4
test('连续切镜复用原纹理句柄，尺寸变化刷新显存估算',()=>{
 const {bank,c,commands}=fake()
 bank.bind('main',img)
 bank.bind('main',img)
 bank.bind('main',{displayWidth:1280,displayHeight:720})
 assert.deepEqual(commands,['upload','upload','upload'])
 assert.equal(c.created,1);assert.equal(c.handleReuses,1)
 assert.equal(c.definitions,2)
 assert.equal(c.peakBytes,bytes);assert.equal(c.liveBytes,bytes/9)
 bank.close()
})
test('画中画有独立纹理，不覆盖主画面，结束帧立即释放',()=>{
 const {bank,c,alive}=fake(),overlay={end:2},title={end:3}
 const background=bank.bind('main',img)
 const pip=bank.bind(overlay,{displayWidth:320,displayHeight:240})
 bank.bind(title,{width:1000,height:200})
 assert.notEqual(background.tex,pip.tex)
 assert.equal(background.width,3840)
 assert.equal(c.peakBytes,bytes+320*240*4+1000*200*4)
 bank.evict(1);assert.equal(c.active,3)
 bank.evict(2);assert(!alive.has(pip.tex));assert.equal(c.active,2)
 bank.evict(3);assert.equal(c.liveBytes,bytes)
 assert.equal(bank.bind('main'),background)
 bank.close();bank.close()
 assert.equal(alive.size,0);assert.equal(c.liveBytes,0)
 assert.equal(c.created,c.deleted);assert.equal(c.closed,true)
 assert.throws(()=>bank.bind('main',img))
})
test('纹理失败时可销毁已分配句柄，未就绪的画面不能当作空白帧提交',()=>{
 const {gl,bank,c,alive}=fake()
 assert.throws(()=>bank.bind('absent'))
 assert.throws(()=>bank.bind('large',{width:12000,height:12000}))
 assert.equal(c.created,0)
 gl.getError=()=>1285
 assert.throws(()=>bank.bind('main',img))
 bank.close()
 assert.equal(alive.size,0);assert.equal(c.liveBytes,0)
})
