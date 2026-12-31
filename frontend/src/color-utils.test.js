import {test} from 'node:test'
import assert from 'node:assert/strict'
import {regionDefaults,mediaFrame,dragGeometry,regionAt,removeKey,setGeometry,scopePixels,chroma709,vectorDensity} from './color-utils.js'
test('蒙版在媒体坐标上插值，剪点调整后位置稳定',()=>{
 const n=mediaFrame({start:210,offset:12},235)
 assert.equal(n,37)
 const m=setGeometry(setGeometry(regionDefaults,30,{rx:.2},true),44,{rx:.4})
 assert.equal(+regionAt(m,n).rx.toFixed(5),.3)
 assert.equal(regionAt(m,90).rx,.4)
 assert.equal(regionAt(m,0).rx,.2)
 const v=setGeometry(m,37,{angle:30})
 assert.equal(v.keys.length,3)
 assert.equal(regionAt(v,37).angle,30)
 assert.deepEqual(removeKey(v,37),m)
 assert.equal(removeKey(removeKey(m,44),30).rx,.2)
 assert.equal(regionDefaults.keys.length,0)
})
test('旋转蒙版在实际显示像素中拖动',()=>{
 const g={...regionDefaults,angle:90}
 assert.equal(dragGeometry(g,'width',10,20,200,100).rx,.32)
 assert.equal(dragGeometry(g,'height',10,20,200,100).ry,.16)
 assert.deepEqual(dragGeometry(g,'move',300,-200,200,100),{cx:1,cy:0})
})
test('不透明度继承默认值，跨 ±180° 使用短路径',()=>{
 const m={...regionDefaults,opacity:80,keys:[{frame:1,angle:179},{frame:5,angle:-179,opacity:10}]}
 assert.equal(regionAt(m,3).opacity,45)
 assert.equal(Math.abs(regionAt(m,3).angle),180)
 const key=setGeometry(m,3,{rx:.5}).keys[1]
 assert.equal(key.opacity,45)
 assert.equal(setGeometry(m,3,{opacity:20}).keys[1].opacity,20)
 assert.equal('opacity' in setGeometry(regionDefaults,3,{},true).keys[0],false)
})
test('亮度波形与 RGB 分量按位置计数',()=>{
 const pixels=Uint8ClampedArray.from([255,0,0,255,255,255,255,255,0,0,0,255])
 const y=scopePixels(pixels,3,1,false)
 assert.equal(y.raster[(255-54)*3],1)
 assert.equal(y.white,1)
 assert.equal(y.black,1)
 const rgb=scopePixels(pixels,3,1,true)
 assert.equal(rgb.size,9)
 assert.equal(rgb.raster[0],1)
 assert.equal(rgb.raster[255*9+3],1)
})
test('矢量示波的灰轴居中，红色向上，蓝色向右',()=>{
 const center=chroma709(142,142,142)
 assert.ok(center.every(x=>x===127||x===128))
 assert.equal(chroma709(255,0,0)[1],0)
 assert.equal(chroma709(0,0,255)[0],255)
 const bins=vectorDensity(Uint8ClampedArray.of(142,142,142,255,142,142,142,255))
 assert.equal(bins[center[1]*256+center[0]],2)
})
