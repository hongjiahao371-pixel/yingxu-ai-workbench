import test from 'node:test';
import assert from 'node:assert/strict';
import {visibility,moveLabel} from './visual-labels.js';
const style={fade_in_seconds:.24,fade_out_seconds:.18};
test('random seek gives same opacity and reveal, with no motion coordinates',()=>{
 const l={animation:'reveal',start:1,end:3},glyph={delay:.12};
 const first=visibility(l,glyph,1.3,4,style);
 for(const t of [3.8,0,2.5,1])visibility(l,glyph,t,4,style);
 assert.deepEqual(visibility(l,glyph,1.3,4,style),first);
 assert.deepEqual(visibility(l,glyph,2,4,style),{opacity:1,reveal:1});
 assert.deepEqual(visibility(l,glyph,3,4,style),{opacity:0,reveal:0});
});
test('none respects temporal trim; fade remains invisible before secondary delay',()=>{
 assert.equal(visibility({animation:'none',start:1},{delay:.12},0,3,style).opacity,0);
 assert.equal(visibility({animation:'none'},{delay:.12},0,3,style).opacity,1);
 assert.equal(visibility({},{delay:.12},.1,3,style).opacity,0);
});
test('drag uses displayed stage dimensions rather than source pixel coordinates',()=>{
 const a={primary:'X',x:.5,y:.1};
 assert.deepEqual(moveLabel(a,96,54,960,540),{primary:'X',x:.6,y:.2});
 assert.deepEqual(a,{primary:'X',x:.5,y:.1});
});
