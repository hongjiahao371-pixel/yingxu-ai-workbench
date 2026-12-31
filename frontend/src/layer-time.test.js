import test from 'node:test'
import assert from 'node:assert/strict'
import {activeAt,clock,dbGain,fraction,moveAndDuck,findSection,onFrame,rulerStep,snapDelta} from './layer-time.js'
const fps=30000/1001

test('Half-open frame intervals never share a boundary',()=>{
  const clips=[{start:0,end:54},{start:54,end:94}]
  assert.deepEqual(clips.map(x=>activeAt(x,54)),[false,true])
  for(let frame=0;frame<1460;frame++)assert.equal(onFrame(frame/fps,fps),frame)
})
test('Non-drop ruler and narrow zoom levels retain integer positions',()=>{
  assert.equal(clock(632,fps),'00:00:21:02')
  assert.equal(clock(108000,fps),'01:00:00:00')
  assert.equal(fraction(120,240),'50%')
  assert.ok(rulerStep(1460,fps,850)>=120)
  assert.equal(rulerStep(30,fps,3000),1)
})
test('Edge snapping chooses nearest in range, including end of moved clip',()=>{
  assert.equal(snapDelta(7,[10,30],[19,36],2),6)
  assert.equal(snapDelta(-2,[10],[6],1),-2)
})
test('Local sample proposal shifts contained subtitles and ducks music; leaves voice and effects untouched',()=>{
  const rows=[
   {kind:'video',id:'v',start:577,end:651},
   {kind:'voice',id:'voice',start:577,end:769},
   {kind:'caption',id:'a',start:577,end:632,y:940},
   {kind:'caption',id:'b',start:632,end:769,y:940},
   {kind:'caption',id:'c',start:769,end:800,y:940},
   {kind:'music',id:'music',start:577,end:769,gain:0},
   {kind:'fx',id:'drop',start:631,end:638,gain:0}
  ]
  const section=findSection(rows,632)
  assert.equal(section.id,'voice')
  assert.deepEqual(moveAndDuck(rows,section,1080).map(x=>[x.id,x.fields]),[
    ['a',{y:868}],['b',{y:868}],['music',{gain:-6}]
  ])
  assert.equal(rows[2].y,940)
  assert.equal(rows[5].gain,0)
  assert.ok(Math.abs(dbGain(-6)-.501187)<.000001)
})
