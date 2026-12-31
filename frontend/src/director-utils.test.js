import {test} from 'node:test';
import assert from 'node:assert/strict';
import {filterSections,sectionAt,canAuto,canRepair,metricRows,directorRequest,revisionReviewRequest,textLength,playbackFor} from './director-utils.js';

const lead={id:'a',start:0,end:2.5,title:'开场',text:'先测试 AI 模型',kind:'开场',intent:'保持节奏',status:'issue',findings:['照片占比较高'],review:null,candidates:[{id:'c'}]};
const middle={id:'b',start:2.5,end:5,kind:'样本对比',status:'review',review:{verdict:'uncertain',reason:'第二个状态看不清'}};
const end={id:'c',start:6,end:9,status:'ok',review:{verdict:'pass',reason:'切点对齐节拍'}};
const rows=[lead,middle,end];
test('local flags never count as a confirmed verdict',()=>{
 const noVerdict={...end,review:null},revise={...lead,review:{verdict:'revise'}};
 const list=[...rows,noVerdict,revise];
 assert.deepEqual(filterSections(list,'pending'),[lead,middle,noVerdict]);
 assert.deepEqual(filterSections(list,'pass'),[end]);
 assert.deepEqual(filterSections(list,'issue'),[lead,revise]);
 assert.deepEqual(filterSections(list,'revise'),[revise]);
});
test('search combines status and caption, intent, finding, type or saved reason',()=>{
 for(const value of [' ai ','开场','保持节奏','占比'])assert.deepEqual(filterSections(rows,'issue',value),[lead]);
 assert.deepEqual(filterSections(rows,'pending','对比'),[middle]);
 assert.deepEqual(filterSections(rows,'all','看不清'),[middle]);
 assert.deepEqual(filterSections(rows,'pass','看不清'),[]);
});
test('copy or selected shot reopens by time with half-open intervals',()=>{
 assert.equal(sectionAt(rows,0),lead);
 assert.equal(sectionAt(rows,2.5),middle);
 assert.equal(sectionAt(rows,5),end);
 assert.equal(sectionAt(rows,12),end);
 assert.equal(sectionAt(rows,undefined),lead);
 assert.equal(sectionAt([],0),undefined);
});
test('manual repair needs candidates and automatic mode also needs an issue, both stop at two rounds',()=>{
 assert.equal(canAuto(lead),true);
 assert.equal(canAuto({...lead,status:'review'}),false);
 assert.equal(canRepair({...lead,round:1,status:'review'}),true);
 assert.equal(canAuto({...lead,round:2}),false);
 assert.equal(canRepair({...lead,round:2}),false);
 assert.equal(canRepair({...lead,candidates:[]}),false);
});
test('metrics retain real zeroes and omit absent or non-finite measurements',()=>{
 assert.deepEqual(metricRows({brightness:0,still_ratio:.625,peak_at:0,sharpness:null,mean_change:NaN}),
  [['平均亮度','0'],['变化峰值时间','00:00.000'],['近静止占比','62.5%']]);
 assert.equal(textLength('  红灯亮起后  '),5);
 assert.equal(textLength('🔵蓝光'),3);
});
test('segment playback follows the exact current render, respecting partial export offsets',()=>{
 const project={id:'p',revision:1,exports:[
   {id:'all',start:0,revision:1,duration:10},
   {id:'old',start:2,revision:0,duration:4},
   {id:'part',start:2,revision:1,duration:4}
 ]};
 const packet={source:'export',export_id:'part',offset:2};
 assert.deepEqual(playbackFor(project,middle,packet),{url:'/api/projects/p/exports/part',start:.5,end:3});
 assert.equal(playbackFor(project,middle,{...packet,source:'timeline'}),null);
 assert.equal(playbackFor(project,middle,{...packet,offset:0}),null);
 assert.equal(playbackFor(project,middle,{...packet,export_id:'old'}),null);
 assert.equal(playbackFor(project,end,packet),null);
 assert.equal(playbackFor(project,lead,null),null);
});
test('each action uses project-local POST and the current revision, including zero',async()=>{
 const signal=new AbortController().signal;
 const fields={section_id:'a',packet_id:'proof',expected_revision:99};
 for(const action of ['plan','inspect','review','observe','preview','repair','auto']){
   const input=action==='plan'?{}:action==='inspect'?{section_id:'a'}:fields;
   const [path,options]=await directorRequest(async(...args)=>args,'local/id',0,action,input,signal);
   assert.equal(path,'/projects/local%2Fid/director/'+action);
   assert.equal(options.method,'POST');
   assert.equal(options.signal,signal);
   assert.deepEqual(options.body,{...input,expected_revision:0});
 }
 assert.equal(fields.expected_revision,99);
});

const emptyReview={scope:'本工程没有复核数据',verified:false,sections:[],summary:{errors:0,warnings:0,changes:0}};
const reviewSection={name:'开场',frames:90,shots:2,labels:0,coverage:0,issues:[{level:'review',frame:0,text:'核对切点'}],changes:[]};
test('revision review supports empty projects and submits only the current version, including zero',async()=>{
 const signal=new AbortController().signal;
 const api=async(path,options)=>{
   assert.equal(path,'/projects/sample%2Fid/revision-review');
   assert.deepEqual(options,{method:'POST',body:{expected_revision:0},signal});
   return emptyReview;
 };
 assert.equal(await revisionReviewRequest(api,{id:'sample/id',revision:0},signal),emptyReview);
});
test('revision review keeps segment-relative frame zero and rejects outdated or malformed reports',async()=>{
 const project={id:'example',revision:3};
 const report={...emptyReview,sections:[reviewSection],summary:{errors:0,warnings:1,changes:0}};
 const review=patch=>revisionReviewRequest(async()=>({...report,...patch}),project);
 assert.deepEqual(await review({}),report);
 await assert.rejects(review({revision:2}),/版本/);
 for(const patch of [{coverage:101},{coverage:-1},{changes:null},{issues:[{level:'review',text:'缺少帧号'}]}]){
   await assert.rejects(review({sections:[{...reviewSection,...patch}]}),/数据不完整/);
 }
 await assert.rejects(review({summary:null}),/数据不完整/);
});

import {craftGroups,craftEntry,reviewPlayback} from './director-utils.js';
const choices={summary:'选镜检查',notes:[
  {frame:0,text:'开头',level:'review'},{frame:5,text:'机位',level:'info'},
  {frame:89,text:'最后一帧',level:'review'}
]};
const timed={...reviewSection,start_frame:30,craft:{selection:choices,timing:{summary:'切点',notes:[]},sound:{summary:'留白',notes:[{level:'info',frame:6,text:'听原声'}]}}};
test('craft view falls back for old reports and counts distinct sections, not individual notes',()=>{
 assert.deepEqual(craftGroups([reviewSection]),[]);
 const groups=craftGroups([reviewSection,timed,timed]);
 assert.deepEqual(groups.map(g=>[g.key,g.flagged]),[['selection',2],['timing',0],['sound',0]]);
 assert.equal(groups[0].rows[0],null);
 assert.deepEqual(craftEntry(timed,'selection'),choices);
 assert.equal(craftEntry(timed,'not_real'),null);
});
test('invalid clip notes cannot land on an adjacent section or break the technical list',()=>{
 const bad=[-1,90,NaN,Infinity,1.5,'0'].map(frame=>({frame,text:'越界',level:'review'}));
 bad.push(null,{text:{},level:'review',frame:1},{level:'none',text:'',frame:0});
 const entry=craftEntry({...timed,craft:{selection:{...choices,notes:bad}}},'selection');
 assert.deepEqual(entry.notes,[]);
 assert.equal(craftEntry({...timed,craft:{sound:{summary:'无'}}},'sound'),null);
});
const edit={id:'sample/id',fps:30,revision:3,exports:[
  {id:'partial/abc',start:1,duration:1.5,revision:3},
  {id:'old',start:0,duration:4,revision:2}
 ],scenes:[{asset_id:'a',frames:75,source_in:2,speed:2},{asset_id:'b',frames:45}],
 assets:[{id:'a',kind:'video',duration:8},{id:'b',kind:'image'}]};
test('playback seeks inside the requested frame using only a current covering render',()=>{
 const x=reviewPlayback(edit,timed,0);
 assert.equal(x.url,'/api/projects/sample%2Fid/exports/partial%2Fabc');
 assert.equal(x.absolute,30);
 assert.equal(x.seconds,1);
 assert.ok(Math.abs(x.offset-.005)<1e-6);
 assert.equal(reviewPlayback(edit,timed,44).source,'export');
 assert.equal(reviewPlayback(edit,timed,45).source,'image');
});
test('source lookup respects half-open cuts, source in-point, speed, and still photos',()=>{
 const p={...edit,exports:[]};
 const x=reviewPlayback(p,timed,2);
 assert.equal(x.url,'/api/projects/sample%2Fid/assets/a/media');
 assert.ok(Math.abs(x.offset-(2+32.15*2/30))<1e-6);
 assert.equal(x.step,2/30);
 assert.equal(reviewPlayback(p,timed,44).source,'video');
 assert.equal(reviewPlayback(p,timed,45).source,'image');
 assert.equal(reviewPlayback(p,timed,89).url,'/api/projects/sample%2Fid/assets/b/media');
});
test('no misleading source seeks for hidden, expired, missing, or out-of-bounds media',()=>{
 for(const frame of [-1,1.5,'1',90,NaN])assert.equal(reviewPlayback(edit,timed,frame),null);
 assert.equal(reviewPlayback(edit,reviewSection,0),null);
 for(const patch of [{fps:0},{assets:[]},{scenes:[]},{assets:[{id:'a',duration:1,kind:'video'}]},
   {scenes:[{...edit.scenes[0],mosaic:{block:16}}]},{scenes:[{...edit.scenes[0],speed:0}]}])
   assert.equal(reviewPlayback({...edit,exports:[],...patch},timed,0),null);
});
import {decisionEntry,decisionGroup,decisionMetrics} from './automation-utils.js';
const initial={actions:1,targets:3,passed:0,total:2,errors:2};
const final={actions:3,targets:3,passed:2,total:2,errors:0};
const auto={status:'repaired',before:initial,after:final,
 edits:[{kind:'timing',text:'后移出点',frame:0},{kind:'fx',text:'移除重复音效',frame:89}],remaining:[]};
const withDecision=patch=>({...timed,automation:{...auto,...patch}});
test('automatic decisions compare measured counts, including zero and missing targets',()=>{
 const comparison=decisionMetrics(initial,final);
 assert.deepEqual(comparison.map(x=>[x.before,x.after]),[['1 / 3','3 / 3'],['0 / 2','2 / 2'],['2','0']]);
 assert.equal(decisionMetrics({...initial,actions:0,targets:0},final)[0].before,'—');
 assert.equal(decisionMetrics(null,final),null);
 assert.equal(decisionMetrics(initial,{...final,passed:5}),null);
});
test('repairs can still need review and a marker at either boundary seeks to its own clip',()=>{
 const entry=decisionEntry(withDecision({remaining:['复听落桌声']}));
 assert.equal(entry.pending,true);
 assert.equal(entry.status,'repaired');
 assert.equal(entry.notes[0].kind,'timing');
 assert.equal(entry.candidates,null);
 assert.equal(decisionEntry(withDecision({candidates:0})).candidates,0);
 assert.equal(decisionEntry(withDecision({candidates:23})).candidates,23);
 assert.deepEqual(entry.notes.map(n=>reviewPlayback(edit,timed,n.frame).absolute),[30,119]);
 assert.equal(decisionEntry(withDecision({})).pending,false);
 assert.equal(decisionEntry(withDecision({after:initial})).pending,true);
});
test('decision filters keep original section indexes when some sections have no record',()=>{
 const group=decisionGroup([timed,withDecision({}),withDecision({status:'review',edits:[]}),withDecision({status:'kept',edits:[],before:final})]);
 assert.equal(group.missing,1);
 assert.equal(group.adjusted,1);
 assert.equal(group.flagged,1);
 assert.deepEqual(group.rows.map(r=>r?.status),[undefined,'repaired','review','kept']);
});
test('invalid decision locations keep their explanation, never seek into another section',()=>{
 const entry=decisionEntry(withDecision({edits:[-1,'0',90,Infinity,1.5,null].map(frame=>({frame,text:'需复听'}))}));
 assert.equal(entry.notes.length,6);
 assert.ok(entry.notes.every(n=>n.frame===null&&reviewPlayback(edit,timed,n.frame)===null));
});
test('no synthetic decision metadata on ordinary or malformed reports',()=>{
 assert.equal(decisionGroup([reviewSection,timed]),null);
 for(const patch of [{edits:[null]},{status:'other'},{remaining:[4]},{after:{...final,errors:NaN}}]){
   const section=withDecision(patch);
   assert.equal(decisionEntry(section),null);
   assert.equal(craftGroups([section]).length,3);
 }
});

import {probeChoices,probeRequest,probePlayback,probeBox} from './probe-utils.js';
const sampleProject={id:'test/id',fps:30,revision:0,
 assets:[{id:'v/1',name:'原片',kind:'video',fps:60},{id:'i',kind:'image'}],
 scenes:[{id:'a',asset_id:'v/1',frames:60,mosaic:{}},{id:'b',asset_id:'i',frames:30},
   {id:'c',asset_id:'v/1',frames:45,source_in:3.5,speed:2}],
 exports:[{id:'a',revision:0,start:2,duration:4},{id:'b',revision:1,duration:10},{id:'c',revision:0,duration:10}]};
const options=probeChoices(sampleProject);
const probe={source:'scene',id:'c',revision:0,timing:{start:3.5,end:6.5,speed:2,timeline:3},
 samples:7,cuts:0,notes:[],windows:[{start:3.5,end:4,phase:'平稳',detail:'细节稳定',quality:91}],flags:[]};
test('probe picker omits concealed clips, stills and stale exports, without shifting offsets',()=>{
 assert.deepEqual(options.export.map(c=>c.id),['c','a']);
 assert.deepEqual(options.scene.map(c=>c.id),['c']);
 assert.match(options.scene[0].label,/00:03.000/);
 const shot=probePlayback(sampleProject,options.scene[0],probe,4.5);
 assert.equal(shot.url,'/api/projects/test%2Fid/assets/v%2F1/media');
 assert.equal(shot.step,1/60);
 assert.equal(shot.absolute,105);
 assert.ok(shot.offset>4.5&&shot.offset<4.51);
 assert.equal(probePlayback(sampleProject,options.scene[0],probe,6.5),null);
});
test('render flags seek within the exact partial export and map across its start time',()=>{
 const result={...probe,id:'a',source:'export',timing:{start:0,end:4,speed:1,timeline:2}};
 const clip=probePlayback(sampleProject,options.export[1],result,1.03333);
 assert.equal(clip.url,'/api/projects/test%2Fid/exports/a');
 assert.equal(clip.absolute,91);
 assert.equal(probePlayback(sampleProject,options.export[0],result,1),null);
 assert.equal(probePlayback({...sampleProject,revision:1},options.export[1],result,1),null);
});
test('sample requests carry no paths and reject stale or malformed results',async()=>{
 const signal=new AbortController().signal;
 const echo=async(path,options)=>{
   assert.equal(path,'/projects/test%2Fid/revision-probe');
   assert.deepEqual(options,{method:'POST',body:{source:'scene',id:'c',expected_revision:0},signal});
   return probe;
 };
 assert.equal(await probeRequest(echo,sampleProject,options.scene[0],signal),probe);
 for(const patch of [{revision:1},{samples:NaN},{id:'e'},{timing:null},{notes:[null]},{flags:[{}]},{windows:[{}]}])
   await assert.rejects(probeRequest(async()=>({...probe,...patch}),sampleProject,options.scene[0]));
});
test('activity maps use only complete normalized regions',()=>{
 assert.deepEqual(probeBox([.2,0,.8,.5]),{left:'20%',top:'0%',width:'80%',height:'50%'});
 for(const x of [false,[],[0,0,0,0],[0,.1,1,1],[NaN,0,.1,.1]])assert.equal(probeBox(x),null);
});
import {sequenceGroups,sequenceProject,sectionPlayback,watchSectionEnd} from './sequence-utils.js';
const plan={name:'按句对齐',score:83.25,reason:'留足阅读时间',selected:true};
const alt={name:'错峰切换',score:81,reason:'收尾太早',selected:false};
const clipSection={...timed,
  narrative:{summary:'三张卡依次落桌',choices:[alt,plan],flags:[{frame:0,kind:'口播',detail:'第一句'}]},
  joint:{summary:'两次提示音',flags:[{frame:89,kind:'重复',detail:'核听末尾'}]}};

test('sequence comparison reflects the actual choice and retains missing section indexes',()=>{
 const [story,joint]=sequenceGroups([reviewSection,clipSection,{...timed,joint:{summary:'无记录',flags:[]}}]);
 assert.equal(story.rows[0],null);
 assert.equal(story.rows[1].winner.name,'按句对齐');
 assert.equal(story.rows[1].notes[0].frame,0);
 assert.equal(story.rows[1].pending,true);
 assert.equal(story.missing,2);
 assert.equal(joint.rows[1].notes[0].frame,89);
 assert.equal(joint.flagged,1);
 assert.equal(joint.missing,1);
 assert.equal(joint.rows[2].pending,false);
 assert.deepEqual(sequenceGroups([timed]),[]);
});
test('never elect a plan from scores, and retain valid notes even when the frame is unusable',()=>{
 const narrative={summary:'测试',choices:[plan,{...alt,selected:true},{score:NaN}],
                  flags:[null,{frame:90,detail:'越界'},{frame:-1,detail:'负数'}]};
 const [story]=sequenceGroups([{...timed,narrative}]);
 const item=story.rows[0];
 assert.equal(item.incomplete,true);
 assert.equal(item.winner,null);
 assert.deepEqual(item.notes.map(n=>n.frame),[null,null]);
 assert.ok(item.notes.every(n=>reviewPlayback(edit,timed,n.frame)===null));
 assert.deepEqual(sequenceGroups([{...timed,narrative:{...narrative,summary:[]}}]),[]);
});
test('joint playback matches the audited export, never a later re-render or an unverified mix',()=>{
 const movie={id:'render',revision:3,duration:4,start:0,sha256:'saved'};
 const project={...edit,exports:[movie,{...movie,id:'other',sha256:'newer'}]};
 const focus=sequenceProject(project,true,'saved',true);
 assert.equal(reviewPlayback(focus,timed,89).url,'/api/projects/sample%2Fid/exports/render');
 assert.equal(reviewPlayback(sequenceProject(project,false,'saved',true),timed,0),null);
 assert.equal(reviewPlayback(sequenceProject(project,true,'removed',true),timed,0),null);
 assert.equal(reviewPlayback(sequenceProject(project,true,'removed',false),timed,0).source,'video');
 assert.equal(reviewPlayback(sequenceProject(project,true,null,true),timed,0),null);
 assert.equal(project.exports.length,2);
});
test('whole section replay requires complete coverage and stops at the end of the section',()=>{
 assert.equal(sectionPlayback(edit,timed),null);
 const project={...edit,exports:[{id:'all',start:.5,revision:3,duration:6},...edit.exports]};
 const clip=sectionPlayback(project,timed);
 assert.match(clip.url,/exports\/all$/);
 assert.ok(Math.abs(clip.stop-3.5)<1e-9);
 assert.equal(clip.absolute,30);
 assert.equal(sectionPlayback({...project,revision:4},timed),null);
});
test('section playback tracks media time, stalls, seeks, and rate before the next cut',()=>{
 const video=Object.assign(new EventTarget(),{currentTime:1,paused:false,playbackRate:1,
   pause(){this.paused=true}});
 const clip={stop:3,step:1/30,offset:1};
 let next;
 const clock={
   clearTimeout(){next=null},
   setTimeout(fn,ms){next={fn,ms}}
 };
 const dispose=watchSectionEnd(video,clip,clock);
 assert.ok(Math.abs(next.ms-1000*(2-clip.step))<.001);
 video.currentTime=1.5;
 next.fn(); // Stall: the timer firing alone must not terminate playback.
 assert.ok(!video.paused&&Math.abs(next.ms-1000*(1.5-clip.step))<.001);
 video.seeking=true;
 video.dispatchEvent(new Event('seeking'));
 assert.equal(next,null);
 video.currentTime=2.9;
 video.seeking=false;
 video.dispatchEvent(new Event('seeked'));
 const planned=next.ms;
 video.playbackRate=2;
 video.dispatchEvent(new Event('ratechange'));
 assert.equal(next.ms,planned/2);
 video.currentTime=clip.stop-clip.step;
 next.fn();
 assert.ok(video.paused);
 assert.equal(Math.floor(video.currentTime*30),89);
 dispose();
 video.paused=false;
 video.currentTime=1;
 video.dispatchEvent(new Event('playing'));
 assert.equal(next,null);
});
test('point markers keep unrestricted playback and one-frame sections stay on their sole frame',()=>{
 const video=Object.assign(new EventTarget(),{currentTime:1.005,paused:false,playbackRate:1,
   pause(){this.paused=true}});
 const mark={step:1/30,offset:video.currentTime};
 assert.equal(watchSectionEnd(video,mark),undefined);
 assert.equal(video.paused,false);
 const dispose=watchSectionEnd(video,{...mark,stop:1+mark.step});
 assert.ok(video.paused);
 assert.equal(video.currentTime,mark.offset);
 dispose();
});
