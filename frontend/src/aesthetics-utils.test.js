import {test} from 'node:test';
import assert from 'node:assert/strict';
import {aestheticsEntry,similarShots} from './aesthetics-utils.js';
import {sequenceGroups,sequenceProject} from './sequence-utils.js';
import {reviewPlayback} from './director-utils.js';

const base={name:'动作',start_frame:30,shots:2,frames:30};
const clear={score:90,penalties:{节奏:0},notes:[],novelty:{frames:0,pairs:[]}};
const pair={shot:1,prior_section:0,prior_shot:0,frames:6,similarity:.962};
const proposal={score:93,penalties:{构图:7},notes:[{frame:25,text:'主体贴边'}],novelty:{frames:6,pairs:[pair]}};
const record={decision:'保留初剪',reasons:['动作更完整'],candidates:2,chosen:clear,previous:clear,proposed:proposal};
const section={...base,aesthetics:record};

test('old and mixed reports preserve section numbers and pending counts',()=>{
 const old={...base,joint:{summary:'待核对',flags:[]}};
 assert.deepEqual(sequenceGroups([old,{aesthetics:null},{aesthetics:{}}]).map(g=>g.key),['joint']);
 const [group]=sequenceGroups([old,section,{...base,aesthetics:{...record,chosen:proposal}}]);
 assert.equal(group.key,'aesthetics');
 assert.equal(group.missing,1);
 assert.equal(group.flagged,1);
 assert.equal(group.rows[0],null);
 assert.equal(group.rows[1].pending,false);
 assert.equal(group.rows[2].notes[0].frame,25);
 assert.equal(group.rows[1].history[0][0],'提案');
 assert.equal(group.rows[2].history.length,0);
});
test('a higher proposal never overrides the decision or creates a playback marker for another cut',()=>{
 const e=aestheticsEntry(section);
 assert.deepEqual(e.columns.map(([name,data])=>[name,data.score]),[['初剪',90],['提案',93],['当前',90]]);
 assert.deepEqual(e.deductions,['节奏','构图']);
 assert.equal(e.decision,'保留初剪');
 assert.equal(e.summary,'保留初剪 · 动作更完整');
 assert.equal(e.chosen.penalties.节奏,0);
 assert.equal(e.chosen.similar,0);
 assert.equal(e.notes.length,0);
 assert.equal(e.columns[1][1].notes[0].text,'主体贴边');
 assert.equal(e.columns[1][1].pairs[0].similarity,.962);
 const first=aestheticsEntry({...base,aesthetics:{decision:'首轮选优',chosen:{score:0},previous:null,candidates:0}});
 assert.equal(first.chosen.score,0);
 assert.equal(first.columns.length,1);
 assert.equal(first.candidates,0);
 assert.equal(aestheticsEntry({...base,aesthetics:{...record,rejected:1}}).rejected,1);
 assert.equal(aestheticsEntry({...base,aesthetics:{...record,rejected:3}}).rejected,null);
});
test('missing data never creates a chosen score, invalid frames stay visible without seeking',()=>{
 const invalid=aestheticsEntry({...base,aesthetics:{...record,chosen:{score:110,notes:[null],penalties:[]}}});
 assert.equal(invalid.chosen,null);
 assert.equal(invalid.pending,true);
 assert.deepEqual(invalid.notes,[]);
 const notes=[0,29,30,-1,'2',null].map(frame=>({frame,text:'复核位置'}));
 const item=aestheticsEntry({...base,aesthetics:{...record,reasons:['有效',42],chosen:{score:88,notes}}});
 const project=sequenceProject({fps:30,revision:2,exports:[{id:'v',sha256:'verified',revision:2,start:1,duration:1}]},
   true,'verified',false);
 assert.deepEqual(item.reasons,['有效']);
 assert.deepEqual(item.notes.map(n=>reviewPlayback(project,base,n.frame)?.absolute??null),[30,59,null,null,null,null]);
 assert.equal(aestheticsEntry({...base,aesthetics:{decision:[],reasons:[null],chosen:[]}}),null);
});
test('paired shots use only a timed selected plan and respect the earlier shot order',()=>{
 const selection={selected:true,plan:{shots:[['a',0,12],['b',0,18]]}};
 const current={...base,narrative:{choices:[selection]}};
 const sections=[{...current,start_frame:0},current];
 assert.deepEqual(similarShots(sections,1,{...pair,prior_shot:1}),{frame:12,previous:12});
 assert.deepEqual(similarShots(sections,1,{...pair,prior_section:1}),{frame:12,previous:0});
 for(const patch of [{shot:2},{prior_section:2},{prior_shot:3},{prior_section:1,prior_shot:1}]){
   assert.equal(similarShots(sections,1,{...pair,...patch}),null);
 }
 assert.equal(similarShots([base,current],1,pair),null);
 assert.equal(similarShots([current,{...current,frames:31}],1,pair),null);
 assert.equal(aestheticsEntry({...base,aesthetics:{...record,chosen:{...proposal,notes:[]}}}).pending,true);
});
