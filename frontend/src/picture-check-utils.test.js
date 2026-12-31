import test from 'node:test';
import assert from 'node:assert/strict';
import {clockTime,stepTime,contextRange,reportCsv,rowKey,visibleRows} from './picture-check-utils.js';

test('timecode rounds correctly across minute and hour boundaries',()=>{
  assert.equal(clockTime(59.9996),'01:00.000');
  assert.equal(clockTime(3602.048),'01:00:02.048');
});
test('review context respects file start and EOF',()=>{
  assert.deepEqual(contextRange({start:.2,end:5.5},6),[0,6]);
  assert.deepEqual(contextRange({start:2,end:3},6),[1,4]);
});
test('forward and back step stay in neighboring frames at fractional frame rates',()=>{
  const fps=30000/1001, next=stepTime(1,1,fps,8);
  assert.equal(Math.floor(next*fps),30);
  assert.equal(Math.floor(stepTime(next,-1,fps,8)*fps),29);
  assert.ok(stepTime(8,1,fps,8)<8);
  assert.ok(stepTime(0,-1,fps,8)>=0);
});
const a={start:1,end:3,peak:2,kind:'soft',score:50,scene_id:'x',scene_index:0,detail:'轻微,"测试"'};
const b={...a,kind:'shake',score:90,start:1.5};
const marks={[rowKey(a)]:'repair'};
const report={scan_id:'abc',source:'export',name:'=a.mp4',offset:30,candidates:[a,b]};
test('filters respect manual marks and ordering never mutates result',()=>{
  assert.deepEqual(visibleRows(report.candidates,marks,'','pending',''),[b]);
  assert.deepEqual(visibleRows(report.candidates,marks,'soft','repair',''),[a]);
  assert.deepEqual(visibleRows(report.candidates,marks,'','','score'),[b,a]);
  assert.deepEqual(report.candidates,[a,b]);
});
test('CSV contains file times and shifted project times, escapes quotes and formulas',()=>{
  const csv=reportCsv(report,marks);
  assert.ok(csv.startsWith('\uFEFF'));
  assert.ok(csv.includes('需修')&&csv.includes('待查'));
  assert.ok(csv.includes('00:02.000')&&csv.includes('00:32.000'));
  assert.ok(csv.includes('""测试""')&&csv.includes("'=a.mp4"));
  assert.ok(!reportCsv({...report,source:'asset'},marks).includes('00:32.000'));
});
