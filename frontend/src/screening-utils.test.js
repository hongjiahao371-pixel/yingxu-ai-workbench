import {test} from 'node:test';
import assert from 'node:assert/strict';
import {continuityTotals,labelCarryovers,matchesScreening,screeningEntry} from './screening-utils.js';
import {sequenceGroups,sequenceProject} from './sequence-utils.js';
import {reviewPlayback} from './director-utils.js';

const check={hash:'a'.repeat(64),flags:[],blocked:false,penalty:0};
const draft={...check,name:'初剪',relevance:0,score:0};
const revision={...check,name:'复审',relevance:100,score:99,hash:'b'.repeat(64),penalty:1,
 blocked:true,flags:[{frame:9,text:'建议核对旧镜头'}]};
const final={...check,hash:'c'.repeat(64)};
const complete={stage:'已复核',winner:'初剪',reasons:['初剪保留了完整动作'],candidates:[revision,draft],final};
const section={name:'测试',frames:30,start_frame:30,aesthetics:{decision:'保留初剪',chosen:{score:80}}};
const get=patch=>screeningEntry({...section,screening:{...complete,...patch}});

test('valid screening takes precedence without losing legacy views or original section numbers',()=>{
 const old=[section,{screening:{}},{screening:{stage:'未知'}}];
 assert.deepEqual(sequenceGroups(old).map(g=>g.key),['aesthetics']);
 const [group,legacy]=sequenceGroups([...old,{...section,screening:complete},
   {...section,screening:{stage:'待渲染'}}]);
 assert.equal(legacy.key,'aesthetics');
 assert.equal(group.key,'screening');
 assert.equal(group.missing,3);
 assert.equal(group.flagged,1);
 assert.deepEqual(group.rows.slice(0,3),[null,null,null]);
 assert.equal(group.rows[3].decision,'采用初剪');
 assert.equal(group.rows[4].decision,'待渲染');
});
test('the recorded decision prevails over scores and rejected flags stay in history',()=>{
 const entry=get({});
 assert.equal(entry.pending,false);
 assert.deepEqual(entry.candidates.map(c=>[c.name,c.relevance,c.score,c.render.penalty]),
    [['初剪',0,0,0],['复审',100,99,1]]);
 assert.equal(entry.chosen,entry.candidates[0]);
 assert.deepEqual(entry.notes,[]);
 assert.equal(entry.candidates[1].render.flags[0].frame,9);
 assert.equal(get({final:{...final,blocked:true}}).pending,true);
 assert.equal(get({winner:'未知'}).chosen,null);
 assert.equal(get({candidates:[draft,draft,revision]}).chosen,null);
});
test('pending renders and invalid file identities cannot create measurements or an adopted candidate',()=>{
 const pending=get({stage:'待渲染'});
 assert.equal(pending.chosen,null);
 assert.equal(pending.final,null);
 assert.equal(pending.rendered.length,0);
 assert.deepEqual(pending.candidates.map(c=>[c.relevance,c.score]),[[0,null],[100,null]]);
 for(const hash of [null,42,'bad','x'.repeat(64),'a'.repeat(63)]){
   const partial=get({candidates:[{...draft,hash},revision],final:null});
   assert.equal(partial.chosen,null);
   assert.equal(partial.candidates[0].render,null);
   assert.equal(partial.rendered.length,1);
   assert.equal(partial.incomplete,true);
 }
 const invalid=get({reasons:[1,'说明'],candidates:[draft,{...revision,relevance:-2,score:101,penalty:-4}]});
 assert.deepEqual(invalid.reasons,['说明']);
 assert.equal(invalid.incomplete,true);
 assert.equal(invalid.candidates[1].relevance,null);
 assert.equal(invalid.candidates[1].render.penalty,null);
 assert.equal(invalid.candidates[1].score,null);
});
test('final markers replace candidate markers, keep both frame boundaries and require a matching verified export',()=>{
 const flags=[0,29,30,-1,3.3,null,'5'].map(frame=>({frame,text:'检查合成画面'}));
 const entry=get({winner:'复审',final:{...final,flags}});
 assert.equal(entry.pending,true);
 assert.equal(matchesScreening(entry,revision.hash),false);
 assert.equal(matchesScreening(entry,final.hash),true);
 assert.equal(matchesScreening(get({final:{...final,hash:null}}),draft.hash),false);
 const project={id:'demo',fps:30,revision:1,scenes:[{asset_id:'a',frames:90}],assets:[{id:'a',kind:'video'}],
   exports:[{id:'v',revision:1,start:1,duration:1,sha256:final.hash}]};
 const verified=sequenceProject(project,true,final.hash,true);
 assert.deepEqual(entry.notes.map(n=>reviewPlayback(verified,section,n.frame)?.absolute??null),[30,59,null,null,null,null,null]);
 assert.equal(reviewPlayback(sequenceProject(project,false,final.hash,true),section,0),null);
 assert.equal(reviewPlayback(sequenceProject(project,true,draft.hash,true),section,0),null);
 const unfinished=get({winner:'复审',final:null});
 assert.deepEqual(unfinished.notes.map(x=>x.frame),[9]);
 assert.equal(matchesScreening(unfinished,revision.hash),true);
 assert.equal(matchesScreening(unfinished,draft.hash),false);
 assert.equal(unfinished.pending,true);
});

const sample={frame:29,text:'动作与说明相符',confidence:0.9324,status:'match'};
const content={summary:'抽样记录',samples:4,matched:4,conflicts:0,uncertain:0,observations:[sample]};
const empty={summary:'无可用画面',samples:0,matched:0,conflicts:0,uncertain:0,observations:[]};
test('screening separates recognition by file, keeps the recorded guard and never borrows candidate samples',()=>{
 const guard=['减少了动作覆盖'];
 const conflict={...content,matched:3,conflicts:1,observations:[{...sample,status:'conflict',confidence:0}]};
 const candidates=[{...draft,content},{...revision,content:conflict}];
 const row=get({candidates,guard,final:{...final,content}});
 assert.deepEqual(row.guard,guard);
 assert.equal(row.candidates[1].render.content.observations[0].confidence,0);
 assert.equal(row.final.content.samples,4);
 assert.equal(row.final.content.observations[0].confidence,.9324);
 assert.equal(row.pending,false);
 for(const result of [empty,conflict,{...content,matched:3,uncertain:1}]){
   const reviewed=get({candidates,final:{...final,content:result}});
   assert.equal(reviewed.pending,true);
   assert.equal(reviewed.incomplete,false);
   assert.deepEqual(reviewed.notes,[]);
 }
 const waiting=get({stage:'待渲染',candidates,guard,final:{...final,content}});
 assert.equal(waiting.final,null);
 assert.deepEqual(waiting.guard,[]);
 assert.equal(waiting.candidates[0].render,null);
 assert.equal(get({candidates,final}).final.content,null);
});
test('invalid recognition counts, confidence and positions are never displayed as valid measurements',()=>{
 for(const data of [{...content,samples:-1},{...content,matched:3},{...content,uncertain:1.2}]){
   const row=get({final:{...final,content:data}});
   assert.equal(row.incomplete,true);
   assert.equal(row.final.content,null);
 }
 const malformed=[{confidence:-.1},{confidence:1.1},{confidence:'1'},{confidence:null},
   {status:'unknown'},{frame:30},{frame:0,confidence:1}].map(patch=>({...sample,...patch}));
 const row=get({final:{...final,content:{...content,observations:malformed}}});
 assert.equal(row.incomplete,true);
 assert.deepEqual(row.final.content.observations.map(o=>o.frame),[null,0]);
 const noSamples=get({final:{...final,content:{...empty,summary:'全部正确',observations:[sample]}}});
 assert.equal(noSamples.final.content.summary,'');
 assert.deepEqual(noSamples.final.content.observations,[]);
});
test('linkage uses section-local positions and flags review requests without polluting screening markers',()=>{
 const show=linkage=>screeningEntry({...section,linkage,screening:complete});
 const first={frame:0,kind:'图注',action:'move',text:'随动作提前'};
 const last={frame:29,kind:'声音',action:'remove',text:'撤下转场提示音'};
 assert.deepEqual(show([first,last]).linkage,[first,last]);
 assert.equal(show([first,last]).pending,false);
 assert.equal(show([{...first,action:'review'}]).pending,true);
 const row=show([null,{...first,frame:-1},{...last,frame:30},{text:'缺少操作类型'}]);
 assert.equal(row.incomplete,true);
 assert.deepEqual(row.linkage.map(a=>a.frame),[null,null]);
 assert.deepEqual(row.notes,[]);
});

const run={subject:'靠近水碗',start:0,end:30,count:3,confirmed:true};
const camera={kind:'camera',box:[0,.2,.31,1],score:.9812};
const bowl={kind:'bowl',box:[.61,0,1,.98],score:1};
const observation={...sample,objects:[camera,bowl],temporal:'前后动作一致',spatial:'右侧为水碗'};
const temporal={summary:'结合连续样本判断',runs:[run],rescued:1};
const spatial={summary:'三帧有定位',hits:3,conflicts:0,unknown:1};
const observed={...content,observations:[observation],temporal,spatial};
const withContent=data=>get({final:{...final,content:data}});

test('screening retains raw samples, keeps candidate evidence separate and flags final caption conflicts',()=>{
 const conflict={...observed,spatial:{...spatial,conflicts:2}};
 const entry=get({candidates:[{...draft,content:conflict},revision],final:{...final,content:observed}});
 assert.equal(entry.pending,false);
 assert.deepEqual(entry.final.content.spatial,spatial);
 assert.equal(entry.final.content.temporal.rescued,1);
 assert.deepEqual(entry.final.content.temporal.runs,[run]);
 const sample=entry.final.content.observations[0];
 assert.deepEqual(sample.objects,[camera,bowl]);
 assert.equal(sample.status,observation.status);
 assert.equal(sample.confidence,observation.confidence);
 assert.equal(sample.temporal,observation.temporal);
 assert.equal(sample.spatial,observation.spatial);
 assert.equal(entry.candidates[0].render.content.spatial.conflicts,2);
 assert.equal(entry.candidates[1].render.content,null);
 assert.equal(withContent(conflict).pending,true);
 assert.equal(withContent(conflict).incomplete,false);
 assert.deepEqual(withContent(conflict).notes,[]);
 for(const key of ['temporal','spatial']){
   assert.equal(withContent(content).final.content[key],null);
   assert.equal(withContent({...empty,temporal,spatial}).final.content[key],null);
 }
});

test('bad run bounds cannot target another segment and malformed totals cannot create evidence',()=>{
 const last={...run,start:29,end:30,count:1,confirmed:false};
 const bad=[{start:-1},{start:1.5},{end:31},{end:0},{end:2.2},{confirmed:'false'},
    {count:-1},{count:5},{count:0},{subject:' '}].map(patch=>({...run,...patch}));
 const row=withContent({...observed,temporal:{...temporal,runs:[run,null,...bad,last]}});
 assert.equal(row.incomplete,true);
 assert.deepEqual(row.final.content.temporal.runs,[run,last]);
 for(const data of [{temporal:{...temporal,rescued:5}},{temporal:{...temporal,runs:null}},
   {spatial:{...spatial,hits:-1}},{spatial:{...spatial,unknown:1.5}},{spatial:{...spatial,conflicts:5}}]){
   const entry=withContent({...observed,...data});
   assert.equal(entry.incomplete,true);
   assert.equal(entry.final.content[Object.keys(data)[0]],null);
   assert.equal(entry.final.content.observations[0].text,sample.text);
 }
});

test('only supported normalized positive-area detections may be drawn on an identified sample',()=>{
 const invalid=[{score:-.1},{score:1.2},{score:'1'},{kind:'other'},{box:[.1,.2,.3]},
   {box:[-.1,0,1,1]},{box:[0,0,1,1.1]},{box:[0,0,.5,NaN]},
   {box:[0,0,0,.1]},{box:[.2,.2,.1,.7]},{box:[.1,.5,.9,.5]}].map(p=>({...camera,...p}));
 const row=withContent({...observed,observations:[
   {...observation,objects:[null,...invalid,camera,bowl]},
   {...observation,frame:30},{...observation,objects:{},temporal:[],spatial:42}]});
 assert.equal(row.incomplete,true);
 const [valid,offscreen,malformed]=row.final.content.observations;
 assert.deepEqual(valid.objects,[camera,bowl]);
 assert.deepEqual(offscreen.objects,[]);
 assert.deepEqual(malformed.objects,[]);
 assert.equal(malformed.temporal,'');
 assert.equal(malformed.spatial,'');
});

const action={text:'抬头离开水碗',start:2,end:30,draft:'已确认',revision:'待核对',final:'已确认'};
const comparison={items:[action],preferred:'初剪',applied:true,summary:'初剪保留了起身的完整动作'};
test('movement evidence is independent of the winner and the combined observation drives review',()=>{
 const candidates=[draft,{...revision,score:draft.score}];
 const selected=get({candidates,action_review:comparison});
 assert.deepEqual(selected.actionReview,comparison);
 assert.equal(selected.pending,false);
 assert.equal(selected.chosen.name,'初剪');
 for(const state of ['证据不足','待核对']){
   const item={...action,final:state};
   const record=get({candidates,winner:'复审',action_review:{...comparison,applied:false,items:[item]}});
   assert.equal(record.chosen.name,'复审');
   assert.equal(record.actionReview.preferred,'初剪');
   assert.equal(record.incomplete,false);
   assert.equal(record.pending,true);
   assert.deepEqual(record.notes,[]);
 }
 assert.equal(get({}).actionReview,null);
 assert.equal(get({action_review:{items:[],preferred:'',applied:false,summary:''}}).pending,false);
});
test('invalid action comparisons are withheld and flagged without altering the recorded decision',()=>{
 const badRows=[{start:-1},{start:.5},{start:30},{end:2},{end:31},{end:6.5},{text:' '},
    {draft:'不明'},{revision:'未知'},{final:''}].map(p=>({items:[{...action,...p}]}));
 for(const patch of [...badRows,{items:null},{items:[null]},{preferred:'复审'},{preferred:''},{applied:'true'}]){
   const entry=get({action_review:{...comparison,...patch}});
   assert.equal(entry.chosen.name,'初剪');
   assert.equal(entry.actionReview,null);
   assert.equal(entry.incomplete,true);
   assert.equal(entry.pending,true);
 }
 assert.equal(get({action_review:comparison,final:{...final,hash:null}}).actionReview,null);
 assert.equal(get({action_review:comparison,candidates:[draft]}).actionReview,null);
});
test('no action decision before rendering and no final status borrowed from a candidate',()=>{
 const action_review={...comparison,items:[{...action,start:29,final:''}]};
 const waiting=get({stage:'待合成',final:null,action_review});
 assert.equal(waiting.incomplete,false);
 assert.equal(waiting.pending,true);
 assert.equal(waiting.actionReview.items[0].final,'');
 assert.equal(get({stage:'待合成',final:null,action_review:comparison}).actionReview,null);
 assert.equal(get({stage:'待渲染',action_review}).actionReview,null);
});

test('only confirmed short tag overlaps show duration, without changing the verdict',()=>{
 const media={offset:30,frames:30,cuts:[0,12]};
 const row={...section,media,shots:2,labels:1};
 const observations=[10,14].map(frame=>({...sample,frame,text:'近景，已检出「动作」'}));
 const entry=get({final:{...final,content:{...content,observations}}});
 const shots=[['a',0,12],['b',0,18]],labels=[[1,22,'TL','tag','动作']];
 const plan={shots,labels};
 const inspect=(segment,overrides={},verified=true,hash=final.hash,engine='0.38')=>
   labelCarryovers({...row,...overrides},0,entry,{fps:30,revision_inputs:segment&&{decision:{segments:[segment]}}},
     verified,hash,engine);
 assert.deepEqual(inspect(plan),[{frame:12,name:'动作',overlap:10}]);
 assert.deepEqual(inspect(plan,{},true,final.hash,'0.39'),inspect(plan));
 assert.deepEqual(inspect(plan,{},true,final.hash,'0.43'),inspect(plan));
 assert.deepEqual(inspect(plan,{},true,final.hash,'0.44'),inspect(plan));
 assert.deepEqual(inspect(null),[{frame:12,name:'动作',overlap:null}]);
 assert.equal(entry.pending,false);
 assert.deepEqual(entry.notes,[]);
 for(const label of [[1,12,'TL','tag','动作'],[1,28,'TL','tag','动作'],[1,22,'TL','title','动作'],
                     [1,22,'TL','tag','动'],[1,13,'TL','tag','动作']]){
   assert.deepEqual(inspect({shots,labels:[label]}),[]);
 }
 assert.deepEqual(inspect({...plan,shots:[['a',0,12],['b',0,17]]}),[]);
 for(const patch of [{offset:0},{frames:31},{cuts:[0,11]}])assert.deepEqual(inspect(plan,{media:{...media,...patch}}),[]);
 assert.deepEqual(inspect(plan,{},false),[]);
 assert.deepEqual(inspect(plan,{},true,draft.hash),[]);
 assert.deepEqual(inspect(plan,{},true,final.hash,'0.37'),[]);
 entry.final.content.observations[1].text='近景，未检出预期图注「动作」';
 assert.deepEqual(inspect(plan),[]);
 assert.deepEqual(inspect(null),[]);
});

const editorialContext={engine:'0.39',verified:true,hash:final.hash};
const editNotes={summary:'保留关键动作，复看替代画面',items:[
 {kind:'动作取舍',frame:0,action:'keep',text:'饮水动作需要完整呈现'},
 {kind:'素材复用',frame:14,action:'apply',text:'换用未重复的区间'},
 {kind:'实拍证据',frame:29,action:'review',text:'需补充操作录屏'}
]};
const cut={...section,screening:complete,editorial39:editNotes};

test('only verified editorial records from this final file are shown',()=>{
 const copy=structuredClone(cut);
 const [group]=sequenceGroups([cut],editorialContext);
 assert.deepEqual(group.rows[0].editorial,{...editNotes,incomplete:false});
 assert.equal(group.flagged,1);
 assert.equal(group.rows[0].decision,'采用初剪');
 assert.deepEqual(group.rows[0].notes,[]);
 assert.deepEqual(cut,copy);
 for(const patch of [{verified:false},{verified:'true'},{hash:draft.hash},{hash:null},{engine:'0.38'}]){
   const [g]=sequenceGroups([cut],{...editorialContext,...patch});
   assert.equal(g.rows[0].editorial,null);
   assert.equal(g.flagged,0);
 }
 for(const stage of ['待渲染','待合成']){
   const stale={...cut,screening:{...complete,stage,final:null}};
   assert.equal(screeningEntry(stale,editorialContext).editorial,null);
 }
});
test('optional rationale does not manufacture review flags or alter selection',()=>{
 const editorial39={...editNotes,items:editNotes.items.slice(0,2)};
 for(const data of [undefined,editorial39,{summary:'',items:[]}]){
   const row=screeningEntry({...cut,editorial39:data},editorialContext);
   assert.equal(row.pending,false);
   assert.equal(row.incomplete,false);
   assert.equal(row.chosen.name,'初剪');
 }
});
test('reject invalid editorial frames and preserve independent valid records',()=>{
 const ok=editNotes.items[0];
 const invalid=[{frame:30},{frame:-1},{frame:NaN},{frame:1.4},{frame:null},{kind:' '},
    {action:'auto'},{text:null}].map(item=>({...ok,...item}));
 const editorial39={summary:'待核对',items:[null,...invalid,ok]};
 const row=screeningEntry({...cut,editorial39},editorialContext);
 assert.equal(row.pending,true);
 assert.equal(row.incomplete,true);
 assert.deepEqual(row.editorial.items,[ok]);
 for(const patch of [null,{summary:{},items:[ok]},{summary:'待核对',items:null}]){
   const item=screeningEntry({...cut,editorial39:patch},editorialContext);
   assert.equal(item.pending,true);
   assert.equal(item.editorial,null);
 }
});

test('0.40 keeps verified cut notes at the exact marked frames',()=>{
 const note={frame:21,action:'review',kind:'前句字幕',text:'检查新动作与前句重叠'};
 const current={...editorialContext,engine:'0.40'};
 const original={...cut,editorial39:{summary:'动作对位',items:[note]}};
 const item=screeningEntry(original,current);
 assert.deepEqual(item.editorial.items,[note]);
 assert.equal(item.pending,true);
 assert.equal(item.chosen.name,'初剪');
 assert.equal(screeningEntry(original,{...current,verified:false}).editorial,null);
 assert.equal(screeningEntry(original,{...current,hash:'a'}).editorial,null);
});

test('0.41 binds subject response to the verified assembly and explains the legacy note',()=>{
 const current={...editorialContext,engine:'0.41'};
 const arc41={summary:'末句有连续落点',responses:[{moment:20}]};
 const original={...cut,screening:{...cut.screening,candidates:cut.screening.candidates.map(c=>({...c,arc41}))}};
 const item=screeningEntry(original,current);
 assert.match(item.chosen.arc,/主角回应 20 帧/);
 assert.equal(screeningEntry(original,{...current,verified:false}).chosen.arc,undefined);
 assert.equal(screeningEntry(original,{...current,hash:'a'}).chosen.arc,undefined);
});

test('0.42 only attaches a valid anonymous vote to the correct verified candidate',()=>{
 const current={...editorialContext,engine:'0.42'};
 const vote={sheet:draft.hash,packet:revision.hash,reason:'观察到对视',frame:8,total:14,grades:[5,4,5]};
 function sample(v,ctx=current){
  return screeningEntry({...cut,screening:{...cut.screening,candidates:cut.screening.candidates.map(c=>({...c,panel42:v}))}},ctx).chosen.arc;
 }
 assert.match(sample(vote),/视觉复评 14.*第 8 帧，观察到对视/);
 for(const item of [{frame:-1},{frame:30},{packet:'0'},{grades:[6,3,5]},{total:13}])assert.equal(sample({...vote,...item}),undefined);
 for(const patch of [{engine:'0.41'},{verified:false},{hash:'f'.repeat(64)}])assert.equal(sample(vote,{...current,...patch}),undefined);
});

const verified43={...editorialContext,engine:'0.43'};
const blend={picture:'初剪',labels:'组合',sound:'复审',reason:'保留低头动作，合并操作图注，提示音跟随按键。',changed:true};
const selection=(patch={},context={})=>screeningEntry({...section,screening:{...complete,local43:blend,...patch}},
 {...verified43,...context});

test('0.43 keeps picture, label and sound choices independent of each other and the panel scores',()=>{
 const panel42={sheet:draft.hash,packet:revision.hash,reason:'手部无遮挡',frame:8,total:14,grades:[5,4,5]};
 const arc41={summary:'保留动作',responses:[{moment:7}]};
 const candidates=[revision,{...draft,panel42,arc41}];
 const items=[{kind:'教程图注',frame:1,action:'keep',text:'按键图注保留至松手'},
   {kind:'调度记录',frame:22,action:'apply',text:'提示音对齐按键'}];
 const original={...section,screening:{...complete,local43:blend,candidates},editorial39:{summary:'按键操作',items}};
 const [group]=sequenceGroups([original],verified43);
 assert.deepEqual(sequenceGroups([original],{...verified43,engine:'0.44'})[0],group);
 const first=group.rows[0];
 assert.deepEqual(first.local43,blend);
 assert.equal(first.decision,'画面采用初剪');
 assert.match(first.summary,/图注组合.*声音复审/);
 assert.equal(first.chosen.name,blend.picture);
 assert.match(first.chosen.arc,/主角回应 7 帧.*视觉复评 14\/15/);
 assert.deepEqual(first.editorial.items,items);
 assert.equal(group.flagged,0);
 const single={picture:'复审',labels:'复审',sound:'复审',reason:'已完整呈现操作。',changed:false};
 assert.deepEqual(selection({winner:'复审',local43:single}).local43,single);
 assert.equal(selection({local43:{...blend,labels:'初剪'}}).local43.labels,'初剪');
 assert.deepEqual(selection().local43,blend);
});

test('local choices require the verified final file, both candidates and a supported report version',()=>{
 for(const patch of [{engine:'0.42'},{engine:'0.48'},{verified:false},{verified:'true'},{hash:draft.hash},{hash:null}]){
   const row=selection({},patch);
   assert.equal(row.local43,null);
   assert.doesNotMatch(row.summary,/图注组合|声音复审/);
   assert.equal(row.pending,false);
 }
 for(const patch of [{stage:'待渲染'},{stage:'待合成'},{final:null},{final:{...final,hash:'c'}},
   {winner:'未知'},{candidates:[draft]},{candidates:[draft,{...revision,hash:null}]}]){
   assert.equal(selection(patch).local43,null);
 }
 assert.equal(selection({local43:undefined}).pending,false);
});

test('0.43 hides inconsistent or malformed local choices without changing the picture winner',()=>{
 for(const patch of [{picture:'复审'},{labels:'混合'},{sound:'组合'},{changed:1},{reason:'  '},{reason:['理由']}]){
   const row=selection({local43:{...blend,...patch}});
   assert.equal(row.local43,null);
   assert.equal(row.pending,true);
   assert.equal(row.incomplete,true);
   assert.equal(row.chosen.name,'初剪');
 }
});

const crossing={summary:'第 4、5 段交界重用 62 帧',decision:'保留初剪，让起身动作只出现一次',
 before:62,after:0,protected:true,flags:['复审会重复起身动作']};
const crossingEntry=(patch={},context={})=>selection({continuity44:crossing,...patch},{engine:'0.44',...context});

test('0.44 continuity is explanatory, independent from the chosen cut, review flags and playback',()=>{
 const raw={...crossing,decision:' '+crossing.decision+' ',flags:[...crossing.flags,'  '+crossing.flags[0]]};
 const original=structuredClone(raw);
 const row=crossingEntry({continuity44:raw});
 assert.deepEqual(raw,original);
 assert.deepEqual(row.continuity44,crossing);
 assert.deepEqual(row.local43,blend);
 assert.equal(row.decision,'画面采用初剪');
 assert.deepEqual(row.reasons,complete.reasons);
 assert.deepEqual(row.notes,[]);
 assert.equal(row.playbackHash,final.hash);
 assert.equal(row.pending,false);
 assert.equal(crossingEntry({continuity44:undefined}).incomplete,false);
 const unchanged={...crossing,before:0,after:0,protected:false,flags:[]};
 assert.deepEqual(crossingEntry({continuity44:unchanged}).continuity44,unchanged);
});

test('0.44 hides continuity until the report, candidates and verified final agree',()=>{
 for(const patch of [{engine:'0.43'},{engine:'0.48'},{engine:'0.44.0'},{verified:false},{verified:1},
   {hash:draft.hash},{hash:null}])assert.equal(crossingEntry({},patch).continuity44,null);
 for(const patch of [{stage:'待渲染'},{stage:'待合成'},{final:null},{final:{...final,hash:'c'}},
   {winner:'未知'},{candidates:[draft]},{candidates:[draft,{...revision,hash:null}]},
   {candidates:[draft,revision,{...revision,name:'其他'}]}])assert.equal(crossingEntry(patch).continuity44,null);
});

test('0.44 rejects invalid fields without losing valid local choices or inventing counts',()=>{
 for(const patch of [{summary:' '},{decision:[]},{before:'2'},{after:-1},{before:1.2},{after:NaN},
   {before:Number.MAX_SAFE_INTEGER+1},{protected:1},{flags:'原因'},{flags:[null]},{flags:[' ']}]){
   const row=crossingEntry({continuity44:{...crossing,...patch}});
   assert.equal(row.continuity44,null);
   assert.deepEqual(row.local43,blend);
   assert.equal(row.incomplete,true);
   assert.equal(row.pending,true);
   assert.deepEqual(row.notes,[]);
 }
});

test('full-film counts are shown once without summing, even when greater than the section length',()=>{
 const row=crossingEntry();
 const stale=crossingEntry({},{verified:false});
 assert.equal(continuityTotals([null,stale,selection()]),null);
 assert.deepEqual(continuityTotals([row,null,row,stale]),{before:62,after:0});
 assert.deepEqual(continuityTotals([row,crossingEntry({continuity44:{...crossing,before:0}})]),{conflict:true});
});

test('0.45 preserves verified local and crossing review',()=>{
 assert.notEqual(crossingEntry({}, {engine:'0.45'}),null);
 assert.deepEqual(crossingEntry({}, {engine:'0.45'}),crossingEntry());
});

const verified45={engine:'0.45',verified:true,hash:final.hash};
const supply45={status:'declined',reason:'后段保持原取材',alternatives:2,moves:[{}]};
const window45={text:'持续饮水',start:0,end:30,
 phases:[0,10,20].map(f=>({samples:3,hits:2,first:f,last:f+1}))};
const label45={start:1,end:27,stop:30,action:'passing',motion:{valid:true},
 grounded:true,tail:[27,29],opposed:[13,14],hard:[],review:true};
const with45=(item,windows,labels)=>({...item,content:{samples:9,action_span45:{windows,labels}}});
const report45={...section,trials41:{supply45},linkage:[{kind:'防误改',frame:0,action:'keep',text:'持续同框'}],
 screening:{...complete,candidates:[with45(revision,[],[label45]),draft],final:with45(final,[window45],[])}};

test('0.45 binds explanatory evidence to verified final and two identified cuts',()=>{
 for(const context of [undefined,{...verified45,verified:false},{...verified45,hash:draft.hash},{...verified45,engine:'0.44'}])
   assert.equal(screeningEntry(report45,context).evidence45,undefined);
 const extra={...report45,screening:{...report45.screening,candidates:[draft,revision,draft]}};
 assert.equal(screeningEntry(extra,verified45).evidence45,undefined);
 const {evidence45:e,notes}=screeningEntry(report45,verified45);
 assert.equal(e.supply.moved,0);
 assert.equal(e.protection[0].frame,0);
 assert.deepEqual(e.final.windows,[window45]);
 assert.equal(e.final.blocked,false);
 assert.equal(e.trials[0].blocked,true);
 assert.equal(e.trials[0].labels[0].review,true);
 assert.deepEqual(notes,[]);
});

test('0.45 suppresses invalid phases, tail evidence, frames and unknown statuses',()=>{
 const bad={...section,trials41:{supply45:{...supply45,status:'offered'}},linkage:[{...report45.linkage[0],frame:30}],
   screening:{...complete,final:with45(final,[{...window45,start:1}],
     [{...label45,hard:[7]},{...label45,tail:[27,30]},{...label45,stop:31}])}};
 assert.equal(screeningEntry(bad,verified45).evidence45,undefined);
});

const verified46={...verified45,engine:'0.46'};
const quality46={
 binding:[{frame:0,state:'supported',label:'画面范围',text:'同镜内有标记'},
   {frame:6,state:'unknown',label:'路过',text:'缺少动作尾帧'},
   {frame:29,state:'conflict',label:'样本',text:'当前画面仅有摄像头'}],
 allocation:[{frame:4,action:'apply',text:'保留下一段实拍'}],
 baseline:'原稿 2 个动作',decision:'保留动作完整的初稿',blocked:true,risks:['结尾需要复看']
};
const paired46={...report45,screening:{...report45.screening,local43:blend,continuity44:crossing}};
const single46={...report45,quality46,
 screening:{stage:'已复核',winner:'单稿',candidates:[{name:'单稿'}],final:report45.screening.final}};

test('0.46 shows evidence only for verified matching finals and does not change comparison or playback',()=>{
 const record={...paired46,quality46};
 for(const ctx of [undefined,verified45,{...verified46,hash:draft.hash},{...verified46,verified:'true'},
   {...verified46,engine:'0.46.0'},{...verified46,engine:'0.48'}])
   assert.equal(screeningEntry(record,ctx).quality46,undefined);
 for(const stage of ['待渲染','待合成'])
   assert.equal(screeningEntry({...record,screening:{...record.screening,stage}},verified46).quality46,undefined);
 const {quality46:read,...rest}=screeningEntry(record,verified46);
 assert.deepEqual(read,quality46);
 assert.deepEqual(rest,screeningEntry(paired46,verified45));
 assert.deepEqual(rest.continuity44,crossing);
 assert.deepEqual(rest.evidence45.final.windows,[window45]);
 assert.equal(rest.playbackHash,final.hash);
});

test('0.46 renders one verified controlled replay without inventing a second candidate',()=>{
 const item=screeningEntry(single46,verified46);
 assert.equal(item.single,true);
 assert.deepEqual(item.quality46,quality46);
 assert.equal(item.chosen.name,'单稿');
 assert.equal(item.candidates.length,1);
 assert.equal(item.playbackHash,final.hash);
 assert.deepEqual(item.evidence45.final.windows,[window45]);
 assert.deepEqual(item.evidence45.trials,[]);
 assert.deepEqual(item.notes,[]);
 assert.equal(screeningEntry(single46,verified45).single,undefined);
 assert.equal(screeningEntry(single46,{...verified46,verified:false}).quality46,undefined);
 const simple=screeningEntry({...single46,screening:{...single46.screening,final}},verified46);
 assert.equal(simple.incomplete,false);
 assert.equal(simple.pending,false);
});

test('0.46 ignores invalid fields without fabricating original frame, count or quality state',()=>{
 const input=quality46=>screeningEntry({...single46,quality46},verified46).quality46;
 const [b]=quality46.binding,[a]=quality46.allocation;
 for(const bad of [null,{},'x',{blocked:'false'},{risks:[null,' ']},{decision:true,baseline:[]},
   {binding:[null,{...b,frame:30},{...b,frame:0.1},{...b,state:'rejected'},{...b,label:3}]},
   {allocation:[{...a,action:'delete'},{...a,frame:-1},{...a,text:null}]}])
   assert.equal(input(bad),undefined);
 const mixed={...quality46,binding:[b,{...b,frame:-1}],risks:['提示',' 提示 ']};
 const original=structuredClone(mixed);
 assert.deepEqual(input(mixed),{...quality46,binding:[b],risks:['提示']});
 assert.deepEqual(original,mixed);
 assert.equal(input({decision:'保留原稿'}).blocked,null);
 assert.equal(input({blocked:false}).blocked,false);
});

test('0.46 controlled replay shows moves and withdrawals alongside shot allocation, without adding timeline flags',()=>{
 const allocation=[...quality46.allocation,
   {frame:7,kind:'语义绑定',action:'move',text:'在示例画面上展示说明'},
   {frame:8,kind:'语义绑定',action:'remove',text:'撤下没有依据的图注'}];
 const record=screeningEntry({...single46,quality46:{allocation}},verified46);
 assert.deepEqual(record.quality46.allocation,allocation);
 assert.deepEqual(record.quality46.binding,[]);
 assert.deepEqual(record.notes,[]);
});

const verified47={...verified46,engine:'0.47'};
const opening47={kind:'opening',action:'apply',frame:0,text:'开场第二句换成抱猫画面'};
const leader47={kind:'leader',action:'keep',frame:29,text:'保留已定位的水面引线'};
const prompt47={kind:'prompt',action:'review',text:'核对样本来源'};
const minimax47={summary:'保留原片段时长',items:[opening47,leader47,prompt47]};
const miniSection={...section,screening:complete,minimax47};

test('0.47 displays MiniMax choices for the bound final only, preserving earlier checks',()=>{
 const rec={...paired46,quality46,minimax47};
 for(const ctx of [undefined,verified46,{...verified47,engine:'0.48'},{...verified47,engine:'0.47.0'},
   {...verified47,hash:draft.hash},{...verified47,verified:false},{...verified47,verified:'true'}])
   assert.equal(screeningEntry(rec,ctx).minimax47,undefined);
 for(const patch of [{stage:'待渲染'},{stage:'待合成'},{winner:'未知'},{final:null}])
   assert.equal(screeningEntry({...rec,screening:{...rec.screening,...patch}},verified47).minimax47,undefined);
 const item=screeningEntry(rec,verified47);
 assert.deepEqual(item.minimax47.items,[opening47,leader47,{...prompt47,frame:null}]);
 assert.equal(item.minimax47.incomplete,false);
 assert.equal(item.minimax47.summary,minimax47.summary);
 assert.deepEqual(item.quality46,quality46);
 assert.deepEqual(item.evidence45.final.windows,[window45]);
 assert.deepEqual(item.continuity44,crossing);
 assert.equal(item.playbackHash,final.hash);
 assert.equal(item.chosen.name,rec.screening.winner);
 assert.deepEqual(screeningEntry(single46,verified47),screeningEntry(single46,verified46));
});

test('0.47 filters section-level reviews without inserting guessed timeline markers',()=>{
 const first={...miniSection,minimax47:{items:[opening47,leader47]}};
 const [group]=sequenceGroups([first,miniSection],verified47);
 assert.equal(group.flagged,1);
 assert.equal(group.rows[0].pending,false);
 assert.equal(group.rows[1].pending,true);
 assert.deepEqual(group.rows[1].notes,[]);
 const [legacy]=sequenceGroups([first,miniSection],verified46);
 assert.equal(legacy.flagged,0);
 assert.equal(screeningEntry({...miniSection,minimax47:{items:[]}},verified47).minimax47,undefined);
});

test('0.47 skips invalid entries, never repairs invalid or stale timestamps, and flags incomplete records',()=>{
 const record={items:[...[-1,30,0.5,'5'].map(frame=>({...opening47,frame})),{...opening47,action:'go'},
   null,{...leader47,kind:'unknown'},{...leader47,text:' '},leader47]};
 const entry=screeningEntry({...miniSection,minimax47:record},verified47);
 assert.deepEqual(entry.minimax47.items,[leader47]);
 assert.equal(entry.incomplete,true);
 assert.equal(entry.pending,true);
 for(const obj of [null,{},'text',{items:'wrong'}]){
   const broken=screeningEntry({...miniSection,minimax47:obj},verified47);
   assert.equal(broken.minimax47,undefined);
   assert.equal(broken.incomplete,true);
 }
});
