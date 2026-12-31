import test from 'node:test';
import assert from 'node:assert/strict';
import {videoBox,dragRect,point,reviewed,legacyMarks,changeStatus,handoffRows,makeNote,syncBase} from './review-utils.js';
import {rowKey,visibleRows} from './picture-check-utils.js';
import {sheetHtml,shotTimes} from './review-sheet.js';
const shot={start:1.09,end:3,peak:1.8,kind:'shake',score:89,detail:'复核机位'};
const report={fingerprint:'z',candidates:[shot]};
const note={at:2,end:2,id:'m',text:'这里不该出现产品',category:'画面',status:'repair',rect:[.1,.3,.6,.4]};
const book={version:0,source_fingerprint:'z',notes:[note],marks:{[rowKey(shot)]:'keep'}};
test('frame rectangle excludes letterbox and pillarbox margins',()=>{
 assert.deepEqual(videoBox(1000,900,1600,900),{left:0,top:168.75,width:1000,height:562.5});
 assert.deepEqual(videoBox(1200,600,900,1200),{left:375,top:0,width:450,height:600});
 assert.equal(videoBox(0,90,16,9),null);
});
test('reverse drag is normalized, clipped to the image and resolution independent',()=>{
 const box=videoBox(800,600,1600,900);
 assert.deepEqual(dragRect(point(box,640,595),point(box,-3,300)),[0,.5,.8,.5]);
});
test('manual notes are independent, even on the same frame and without a scan',()=>{
 const {all,marks}=reviewed(null,{...book,notes:[note,{...note,id:'2',status:'pending'}]});
 assert.equal(all.length,2);assert.notEqual(rowKey(all[0]),rowKey(all[1]));
 assert.equal(visibleRows(all,marks,'manual','pending','time')[0].note.id,'2');
});
test('old browser marks migrate only for first view of the same scan',()=>{
 const key=rowKey(shot), raw=JSON.stringify({[key]:'keep','bad':'repair'});
 assert.deepEqual(legacyMarks(report,book,raw),{[key]:'keep'});
 assert.deepEqual(legacyMarks(report,{...book,version:1},raw),{});
 assert.deepEqual(legacyMarks({...report,fingerprint:'new'},book,raw),{});
 assert.deepEqual(legacyMarks(report,book,'{'),{});
});
test('CSV and XML data keep manual annotations separate from automatic candidates',()=>{
 const {all,marks}=reviewed(report,book);
 const data=handoffRows(all,marks);
 assert.equal(data[0].text,shot.detail);
 assert.equal(data[1].manual,true); assert.deepEqual(data[1].rect,note.rect);
 assert.equal(changeStatus(book,all[0],'done').notes[0].status,'done');
 assert.deepEqual(changeStatus(book,shot,'pending').marks,{});
 assert.equal(book.notes[0].status,'repair');
});
test('NTSC frame and preview offset use file-relative timestamps',()=>{
 const fps=30000/1001;
 assert.ok(Math.abs(makeNote(85.055,fps,300,false).at*fps-2549)<.001);
 assert.equal(makeNote(85.055,fps,300,true).at,85.055);
 assert.equal(syncBase({source:'export',offset:22},{source:'export',offset:31}),-9);
 assert.equal(syncBase({source:'export',offset:22},{source:'asset'}),0);
});
test('offline sheet escapes comments, contains only repair rows, applies preview offset',()=>{
 const rows=[{...note,manual:true,text:'<script>fetch(1)</script>'},{...note,status:'keep',text:'exclude'}];
 const html=sheetHtml(rows,{name:'</title>',source:'export',offset:12,fps:30,width:1920,height:1080},
   [[['data:image/jpeg;base64,AAAA','批注位置']]]);
 assert.match(html,/00:14.000/);
 assert.ok(!html.includes('<script>')&&!html.includes('exclude')&&html.includes('width:60%'));
 assert.throws(()=>sheetHtml(rows,{fps:30},[[['https://example.invalid','text']]]));
});
test('jump comparison uses the actual adjacent pair and never invents a VFR frame',()=>{
 const row={at:85.052,end:85.085,id:'stutter|1|2|1'};
 const fps=30000/1001;
 assert.deepEqual(shotTimes(row,fps,300,false).map(([t])=>Math.floor(t*fps)),[2548,2549]);
 assert.equal(shotTimes(row,fps,300,true).length,1);
 assert.equal(shotTimes({...row,end:86},fps,300,false).length,1);
});
