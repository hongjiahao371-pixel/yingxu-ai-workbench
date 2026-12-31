import test from 'node:test';
import assert from 'node:assert/strict';
import {reviewCsv, reviewMarkers} from './review-handoff.js';

const meta={name:'猫咪饮水 & NAS',source:'export',width:3840,height:2160,fps:30000/1001,duration:4.004,offset:10.01};
const point={id:'r1',at:1.001,end:1.001,manual:true,status:'repair',category:'标注',text:'圈住饮水机水面',rect:[0.12,0.43,0.35125,0.04]};
const span={id:'r2',start:1.5,at:2.002,end:3.003,manual:false,status:'repair',category:'卡顿',text:'景别突跳',rect:null};

test('CSV covers all statuses and annotates both clocks and relative regions',()=>{
  const rows=[span,point,{...point,status:'pending'},{...point,status:'keep'},{...point,status:'done'}];
  const csv=reviewCsv(rows,meta);
  assert.ok(csv.startsWith('\uFEFF'));
  for(const tag of ['待查','保留','需修','已修','手动批注','画面体检','12%','35.125%','00:01.001','00:11.011'])assert.ok(csv.includes(tag));
  assert.equal(csv.trim().split('\r\n').length,6);
  assert.ok(csv.includes('"00:01.500","00:02.002","00:03.003","00:11.510","00:12.012","00:13.013"'));
  assert.ok(csv.indexOf(point.text)<csv.indexOf(span.text));
  assert.equal(rows[0],span);
  assert.ok(!reviewCsv([point],{...meta,source:'asset'}).includes('00:11.011'));
});
test('CSV quotes multiline notes, escapes quotes, and neutralizes dangerous cells',()=>{
  const csv=reviewCsv([{...point,id:'=cmd',category:'\uFEFF@a',text:'  +SUM(42),"A"\n下一行'}],{...meta,name:'\t−.mp4'});
  for(const value of ["'=cmd","'\uFEFF@a","'\t−.mp4","'  +SUM(42),\"\"A\"\"\n下一行"])assert.ok(csv.includes(value));
});
test('CSV retains legacy scan metadata and appends note-specific columns',()=>{
  const data={...meta,stale:true,scan_id:'scan-42'};
  const csv=reviewCsv([point,{...span,scene_index:0,scene_id:'shot-7'}],data);
  const [header,note,auto]=csv.trim().split('\r\n');
  assert.ok(header.startsWith('"文件","来源","扫描编号","类型","复核状态","文件入点","文件疑点","文件出点","时间线入点","时间线疑点","时间线出点","镜头序号","镜头编号","提示","记录编号"'));
  assert.ok(note.includes('"旧版导出","","标注"'));
  assert.ok(auto.includes('"旧版导出","scan-42","卡顿"'));
  assert.ok(auto.includes('"1","shot-7","景别突跳","r2","画面体检"'));
  assert.ok(reviewCsv([span],{...data,stale:false}).includes('"导出","scan-42"'));
});
test('xmeml exports only repairs, sorts without mutation and rounds to NTSC frames',()=>{
  const rows=Object.freeze([span,{...point,status:'keep',text:'跳过'},point,{...span,status:'pending'}, {...point,status:'done'}]);
  const xml=reviewMarkers(rows,meta);
  assert.ok(xml.startsWith('<?xml version="1.0" encoding="UTF-8"?>'));
  assert.equal((xml.match(/<marker>/g)||[]).length,2);
  assert.ok(xml.includes('<timebase>30</timebase><ntsc>TRUE</ntsc>'));
  assert.ok(xml.includes('<duration>420</duration>'));
  assert.ok(xml.includes('<width>3840</width><height>2160</height>'));
  assert.ok(xml.includes('<in>330</in><out>-1</out>'));
  assert.ok(xml.includes('<in>360</in><out>390</out>'));
  assert.ok(xml.includes('35.125%')&&xml.includes('00:01.001'));
  assert.ok(xml.indexOf(point.text)<xml.indexOf(span.text));
  assert.ok(!/跳过|<file|<clipitem|<pathurl/.test(xml));
});
test('source markers use file time, sanitize XML, and keep emoji intact',()=>{
  const xml=reviewMarkers([{...point,category:'<marker>',text:'保留 🐈\ud800\u0000</comment>&"\''}],{...meta,source:'asset',fps:25});
  assert.ok(xml.includes('<timebase>25</timebase><ntsc>FALSE</ntsc>'));
  assert.ok(xml.includes('<in>25</in><out>-1</out>'));
  assert.ok(xml.includes('猫咪饮水 &amp; NAS')&&xml.includes('&lt;marker&gt;'));
  assert.ok(xml.includes('保留 🐈&lt;/comment&gt;&amp;&quot;&apos;'));
});
test('near-EOF, sub-frame ranges, and fractional NTSC metadata stay in bounds',()=>{
  const xml=reviewMarkers([{...point,at:4.003,end:4.004}],{...meta,offset:0,fps:59.94});
  assert.ok(xml.includes('<timebase>60</timebase><ntsc>TRUE</ntsc>'));
  assert.ok(xml.includes('<in>239</in><out>240</out>'));
  const long=reviewMarkers([{...point,at:3603.6,end:3603.6}],{...meta,offset:0,duration:3700,fps:23.976});
  assert.ok(long.includes('<in>86400</in>'));
});
test('invalid metadata or empty selection never silently produces misleading XML',()=>{
  assert.throws(()=>reviewMarkers([{...point,status:'keep'}],meta),/需修/);
  assert.throws(()=>reviewMarkers([point],{...meta,fps:29.4}),/帧率/);
  assert.throws(()=>reviewMarkers([point],{...meta,width:'42'}),/尺寸/);
  assert.throws(()=>reviewMarkers([point],{...meta,offset:-.1}),/起点/);
  assert.throws(()=>reviewMarkers([{...point,end:20}],meta),/时间范围/);
});
