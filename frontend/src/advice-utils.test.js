import test from 'node:test';
import assert from 'node:assert/strict';
import {cueRows,order,referenceFor,overview} from './advice-utils.js';
const expected={term:'NAS',begin:47.047,end:49.48,expected:60.594,detail:'<script>5</script>',evidence:'标注'};
const a={start:45,end:47.15,state:'early',expected,text:'摄像头',title:'行为与过程',evidence:[],alternatives:[]};
const b={...a,start:47.28,end:49.45,text:'将报告发送给我',evidence:[{text:'手机日报'}]};
const c={...a,start:30,state:'unknown',need:'相关录屏',text:'安装',expected:null};
test('prioritize longest overlap within flagged shot without mutating cue order',()=>{
 const rows=[c,a,b];
 assert.deepEqual(order(rows),[b,a,c]);assert.deepEqual(rows,[c,a,b]);
});
test('search caption, visual description or product within filter',()=>{
 assert.deepEqual(cueRows([c,a,b],' 日报 ','early'),[b]);
 assert.deepEqual(cueRows([c,a,b],'nas',''),[a,b]);
 assert.deepEqual(cueRows([c,a,b],'','gap'),[c]);
 assert.deepEqual(cueRows([c,a,b],'摄像头','check'),[]);
});
test('choose actual reference and accept manual zero time',()=>{
 const n={name:'NAS',reference:61.494},x={name:'镜头',reference:0},terms=[n,x];
 assert.equal(referenceFor(a,terms,''),n);
 assert.equal(referenceFor(c,terms,''),undefined);
 assert.equal(referenceFor(a,terms,'镜头'),x);
});
test('offline report escapes evidence, shows shot counts and keeps timecodes',()=>{
 const s=overview({name:'<em>示例</em>',revision:1},{rows:[a,b,c],early_shots:1,gaps:1,score:{sections:[]}});
 assert.match(s,/&lt;script&gt;/);assert.doesNotMatch(s,/<script>|<em>/);
 assert.match(s,/1 个镜头/);assert.match(s,/01:00.594/);
});

test('sample the clip midpoint unless a verified moment exists, even at zero',async()=>{
 const {previewTime,allChecks}=await import('./advice-utils.js');
 const meta={source_in:0,source_out:4,kind:'video'};
 assert.equal(previewTime(meta),2);
 assert.equal(previewTime({...meta,observed_at:0}),0);
 assert.equal(previewTime({...meta,observed_at:4}),2);
 const extra={...a,state:'protected',start:38};
 const list=allChecks({rows:[c,a],extra_checks:[extra]});
 assert.deepEqual(cueRows(list,'','early'),[extra,a]);
 assert.match(overview({revision:1},{rows:[],extra_checks:[extra],settings:{term:'<x>'},score:{sections:[]}}),/&lt;x&gt;/);
});
