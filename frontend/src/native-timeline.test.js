import {test} from 'node:test'
import assert from 'node:assert/strict'
import {nativeCandidate,attachSource,sourceOf} from './native-timeline.js'
const recipe={ids:[12,14,14,16],matrices:Array(4)}
const catalog={clips:{a:recipe}},clip={kind:'video',source:'a',start:60,end:62,offset:2}
test('prevents unsafe source substitution',()=>{
 assert.equal(nativeCandidate(catalog,clip,{}),recipe)
 for(const f of [{protected:[1]},{protected:true},{end:63},{offset:-1},{kind:'overlay'}])
  assert.equal(nativeCandidate(catalog,{...clip,...f},{}),null)
 assert.equal(nativeCandidate(catalog,clip,{forceProxy:true}),null)
 assert.equal(nativeCandidate(null,clip,{}),null)
 assert.equal(nativeCandidate({clips:{a:{...recipe,color:{masks:[{subject:{}}]}}}},clip,{}),null)
})
test('each frame carries validated source identity independent of the clip cursor',()=>{
 const a={timestamp:1},b={timestamp:2}
 attachSource(a,recipe,14,101,101);attachSource(b,recipe,14,101,101)
 assert.equal(sourceOf(a).sourceId,14)
 assert.equal(sourceOf(b).pts,101)
 assert.throws(()=>attachSource(b,recipe,14,102,101))
 assert.throws(()=>attachSource(b,recipe,16,101,101))
 assert.equal(sourceOf({timestamp:1}),undefined)
})
