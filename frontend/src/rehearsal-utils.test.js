import test from 'node:test';
import assert from 'node:assert/strict';
import {parseRehearsal,alignReports,readRehearsal,maxBytes,judgement,score} from './rehearsal-utils.js';

const row={id:'v',category:'vision',prompt:'选一个动作完整的镜头',gold:'A',reason:'动作完整',picks:['A','B']};
const other={...row,id:'r',category:'rhythm',picks:null};
const mix={source:'local',before_lufs:-17.4,after_lufs:-15.8,true_peak_dbtp:-1.6,passed:false};
const base={schema:'yingxu-rehearsal-1',suite:'同组',model:'m',created:'2026-12-26',requests:2,cases:[row,other],mix};

test('align related reports by id, ignore extra fields and reject different decks',()=>{
 const a=parseRehearsal({...base,external:'https://example.com'});
 assert.equal(a.external,undefined);
 const b=parseRehearsal({...base,cases:[other,{...row,picks:['A','A']}],mix:null});
 assert.deepEqual(alignReports([a,b])[1].cases.map(c=>c.id),['v','r']);
 assert.equal(b.cases[0].id,'r');
 for(const patch of [{suite:'另组'},{cases:[row]},{cases:[row,{...other,gold:'B'}]},{cases:[row,{...other,prompt:'改过题面'}]}]){
  assert.throws(()=>alignReports([a,parseRehearsal({...base,...patch})]));
 }
 assert.throws(()=>alignReports([a,b,b]));
});
test('unknown or missing fields are not successful tests',()=>{
 for(const patch of [{schema:'cut-1'},{requests:-1},{requests:1.2},{model:false},{suite:''},{cases:[row,row]},
 {mix:undefined},{mix:{...mix,source:'unknown'}},{mix:{...mix,passed:'true'}},{mix:{...mix,true_peak_dbtp:Infinity}}]){
  assert.throws(()=>parseRehearsal({...base,...patch}));
 }
 for(const patch of [{category:'__proto__'},{category:'missing'},{picks:[]},{picks:['A','B','A']},{picks:[true]},{picks:['??']},{gold:'a'},{reason:undefined}]){
  assert.throws(()=>parseRehearsal({...base,cases:[{...row,...patch}]}));
 }
});
test('compare measured and pure vision, flag an incomplete export',()=>{
 const a=parseRehearsal(base);
 const b=parseRehearsal({...base,method:'measured',complete:false,cases:[row,{...other,picks:[]}]});
 assert.deepEqual(alignReports([a,b]).map(x=>x.method),['visual','measured']);
 assert.equal(b.incomplete,true);
 assert.equal(judgement(b.cases[1]),'未测');
 assert.throws(()=>parseRehearsal({...base,method:'???'}));
});
test('missing and incomplete picks are not two-round hits',()=>{
 const rows=[null,['A'],['A',null],['A','A'],['B','A'],['B','B']].map(picks=>parseRehearsal({...base,cases:[{...row,picks}]}).cases[0]);
 assert.deepEqual(rows.map(judgement),['未测','单轮命中','单轮命中','两轮命中','换序分歧','两轮选偏']);
 assert.deepEqual(score(rows),{both:1,complete:3,total:6});
});
test('reject before reading oversized files and report damaged JSON safely',async()=>{
 let read=false;
 await assert.rejects(readRehearsal({size:maxBytes+1,text(){read=true}}),/1 MB/);
 assert.equal(read,false);
 await assert.rejects(readRehearsal(new Blob(['{'])),/读取 JSON/);
 assert.equal((await readRehearsal(new Blob([JSON.stringify(base)]))).model,'m');
});
