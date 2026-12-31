import test from 'node:test'
import assert from 'node:assert/strict'
import {firstKey} from './play-key.js'
import {layout,sourceIndex} from './play-queue.js'
import {mainRect,highlightRanges} from './play-surface.js'

test('预解码从最近关键帧开始，越界与无前置关键帧拒绝',()=>{
 const track=['delta','key','delta','key','delta'].map(type=>({type}))
 assert.equal(firstKey(track,4),3)
 assert.equal(firstKey(track,2),1)
 assert.equal(firstKey(track,3),3)
 for(const n of [-1,0,5])assert.throws(()=>firstKey(track,n))
})
test('同一素材切除中间 13 帧后保持独立的原帧号',()=>{
 assert.equal(sourceIndex({start:1879,offset:0},2023),144)
 assert.equal(sourceIndex({start:2024,offset:158},2024),158)
 assert.equal(sourceIndex({start:2024,offset:158},2027),161)
})
test('画面与图层按 Z 顺序合成，跳过隐藏项和非画面项',()=>{
 const inputs=['grade','voice','overlay','label','ring','caption','overlay','video','ring'].map((kind,id)=>({id,kind,z:-id,hidden:id===8}))
 assert.deepEqual(layout(inputs).map(i=>i.id),[6,2,4,3,5,0])
})
test('主镜头的裁切坐标相对原始画幅，不随代理尺寸变化',()=>{
 const size={width:3840,height:2160}
 const crop={crop:[1920,0,1920,2160]}
 assert.deepEqual(mainRect(crop,{...size,fit:'contain'},size),{box:[1920,1080,1920,2160,0],uv:[.5,0,.5,1]})
 assert.deepEqual(mainRect(crop,{...size,fit:'cover'},size),{box:[1920,1080,3840,4320,0],uv:[.5,0,.5,1]})
})
test('高亮重复的中文关键词和交叉命中的文字，不拆散英文及表情',()=>{
 const s='猫咪喝水，猫咪🐱'
 const ranges=highlightRanges(s,['猫咪','咪喝水',''])
 assert.equal(ranges.filter(x=>x.hot).map(x=>s.slice(x.start,x.end)).join(''),'猫咪喝水猫咪')
 assert.equal(ranges.map(x=>s.slice(x.start,x.end)).join(''),s)
})