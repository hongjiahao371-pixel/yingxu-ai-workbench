import {test} from 'node:test';
import assert from 'node:assert/strict';
import {continuityFields,musicScale,nearestSample,shotStart} from './continuity-utils.js';
import {sequenceGroups,sequenceProject} from './sequence-utils.js';
import {reviewPlayback} from './director-utils.js';

const old={name:'片头',start_frame:0,frames:30,joint:{summary:'声画',flags:[]}};
const empty={summary:'无待核对项',flags:[]};
const action={summary:'动作记录',flags:[{frame:0,detail:'起点'},{frame:29,detail:'终点'}]};
const emotion={...empty,points:[[0,0],[29,1.5]],measured:{points:[[29,2.2],[7,-7.2],[0,0]],summary:'实测音乐'}};
const reuse={...empty,overlap_frames:0,saved_frames:-4};
const row={name:'第二段',start_frame:30,frames:30,continuity:{action,emotion,reuse}};

test('old and mixed reports keep their original angles, indexes and counts',()=>{
 assert.deepEqual(sequenceGroups([old]).map(g=>g.key),['joint']);
 const groups=sequenceGroups([old,row,{...row,continuity:{action:empty}}]);
 assert.deepEqual(groups.map(g=>[g.key,g.flagged,g.missing]),[
   ['joint',0,2],['action',1,1],['emotion',0,2],['reuse',0,2]
 ]);
 assert.equal(groups[1].rows[0],null);
 assert.equal(groups[1].rows[1].notes.length,2);
 assert.deepEqual(groups[2].scale,[-8,3]);
 assert.deepEqual(sequenceGroups([{...old,joint:null,continuity:{action:{flags:[]},reuse:42,emotion:null}}]),[]);
});
test('invalid marks keep their note without a seek, and valid bounds stay in the current section',()=>{
 const bad=[-1,30,1.2,'0',null].map(frame=>({frame,detail:'越界'}));
 const [group]=sequenceGroups([{...row,continuity:{action:{...action,flags:[...action.flags,...bad]}}}]);
 const project={id:'p',fps:30,revision:1,exports:[{id:'a',revision:1,start:1,duration:1,sha256:'a'}]};
 const notes=group.rows[0].notes;
 assert.deepEqual(notes.map(n=>reviewPlayback(project,row,n.frame)?.absolute??null),[30,59,...bad.map(()=>null)]);
 assert.equal(group.flagged,1);
 for(const [verified,hash] of [[false,'a'],[true,null],[true,'b']]){
   assert.equal(reviewPlayback(sequenceProject(project,verified,hash,true),row,0),null);
 }
 const mix=sequenceProject(project,true,'a',true);
 assert.ok(Math.abs(reviewPlayback(mix,row,0).offset-.005)<.00001);
});
test('action phases must be visible inside their shot even if an earlier or later frame is in the same section',()=>{
 const event={word:'接触',start_frame:5,end_frame:22,enter_frame:5,actual:12,clear_frame:21,entered:true,cleared:true};
 const {events}=continuityFields('action',{events:[event,{...event,enter_frame:4,actual:22,clear_frame:23},
   {...event,entered:false,cleared:false},null,{word:1}]},30);
 assert.deepEqual(events.map(e=>e.moments.map(m=>m[1])),[[5,12,21],[null,null,null],[null,12,null]]);
});
test('reuse counts preserve a zero and distinguish added overlap from reduction',()=>{
 assert.deepEqual(continuityFields('reuse',reuse),{overlap:0,saved:-4,items:[]});
 assert.deepEqual(continuityFields('reuse',{overlap_frames:12,saved_frames:0}),{overlap:12,saved:0,items:[]});
 assert.deepEqual(continuityFields('reuse',{overlap_frames:-1,saved_frames:1.2}),{overlap:null,saved:null,items:[]});
 assert.deepEqual(continuityFields('reuse',{}),{overlap:null,saved:null,items:[]});
});
test('previous use jumps only to a definite selected shot in a fully timed section',()=>{
 const selected={selected:true,plan:{shots:[['a',0,15],['b',0,45]]}};
 const section={shots:2,frames:60,narrative:{choices:[selected]}};
 assert.equal(shotStart(section,0),0);
 assert.equal(shotStart(section,1),15);
 assert.equal(shotStart(section,2),null);
 assert.equal(shotStart(undefined,0),null);
 assert.equal(shotStart({...section,frames:59},0),null);
 assert.equal(shotStart({...section,narrative:{choices:[selected,selected]}},1),null);
});
test('dB samples retain exact source frames, both bounds and true zeroes without interpolating',()=>{
 const record=continuityFields('emotion',emotion,30);
 assert.equal(record.measuredSummary,'实测音乐');
 assert.deepEqual(record.samples,[{frame:0,plan:0,actual:0},{frame:7,actual:-7.2},{frame:29,plan:1.5,actual:2.2}]);
 assert.deepEqual([0,4,28.9].map(f=>nearestSample(record.samples,f)),[0,1,2]);
 const plan=continuityFields('emotion',{points:[[5,2],[5,0],null,[30,7],[-1,-2],[1.5,3],[3,null],[4,Infinity]]},30);
 assert.deepEqual(plan,{samples:[{frame:5,plan:0}],measuredSummary:'',marks:[]});
 assert.deepEqual(musicScale([plan]),[-1,1]);
 assert.deepEqual(musicScale([record,plan]),[-8,3]);
 assert.deepEqual(continuityFields('emotion',{measured:{points:null,summary:'无分轨'}},30),{samples:[],measuredSummary:'无分轨',marks:[]});
});
test('measured-only flags affect the pending section count without duplicating shared flags',()=>{
 const flag={detail:'核对实际电平',frame:8};
 const measured={...emotion.measured,flags:[flag]};
 const marks=[{text:'转折',range:[4,30]},{text:'越界',range:[0,31]}];
 const record={...emotion,measured,marks};
 const [group]=sequenceGroups([record,{...record,flags:[flag]}].map(emotion=>({...row,continuity:{emotion}})));
 assert.equal(group.flagged,2);
 assert.deepEqual(group.rows.map(r=>r.notes.length),[1,1]);
 assert.deepEqual(group.rows[0].marks,marks.slice(0,1));
});
