const names=['初剪','复审'];
// Keep the supported report formats explicit. Unknown versions cannot inherit evidence.
const qualityEngines=['0.46','0.47'];
const evidenceEngines=['0.45',...qualityEngines];
const continuityEngines=['0.44',...evidenceEngines];
const localEngines=['0.43',...continuityEngines];
const panelEngines=['0.42',...localEngines];
const arcEngines=['0.41',...panelEngines];
const editorialEngines=['0.39','0.40',...arcEngines];
const carryoverEngines=['0.38',...editorialEngines];
const text=v=>typeof v==='string'&&v.trim().length>0;
const list=v=>Array.isArray(v)?v:[];
const rating=v=>Number.isFinite(v)&&v>=0&&v<=100?v:null;
const digest=v=>typeof v==='string'&&/^[a-f0-9]{64}$/i.test(v)?v.toLowerCase():null;
const localFrame=(frame,frames)=>Number.isSafeInteger(frame)&&frame>=0&&frame<frames?frame:null;
const count=n=>Number.isSafeInteger(n)&&n>=0;
const unit=n=>Number.isFinite(n)&&n>=0&&n<=1;

function validObject(o){
 if(!['camera','bowl'].includes(o?.kind)||!unit(o.score)||!Array.isArray(o.box)||
    o.box.length!==4||!o.box.every(unit))return false;
 const [x1,y1,x2,y2]=o.box;
 return x1<x2&&y1<y2;
}

function observation(item,frames){
 const {text:description,status,confidence,temporal,spatial}=item;
 const frame=localFrame(item.frame,frames);
 const objects=frame==null?[]:list(item.objects).filter(validObject);
 const incomplete=item.objects!==undefined&&(!Array.isArray(item.objects)||objects.length!==item.objects.length)||
    [temporal,spatial].some(v=>v!=null&&typeof v!=='string');
 return {frame,text:description,status,confidence,objects,incomplete,
         temporal:text(temporal)?temporal:'',spatial:text(spatial)?spatial:''};
}

function movement(data,frames,samples){
 if(!Array.isArray(data?.runs)||typeof data.summary!=='string'||
    !count(data.rescued)||data.rescued>samples)return null;
 // End is exclusive. Reject bad ranges instead of moving them to a nearby shot.
 const runs=data.runs.filter(r=>localFrame(r?.start,frames)!=null&&Number.isSafeInteger(r.end)&&
    r.start<r.end&&r.end<=frames&&text(r.subject)&&typeof r.confirmed==='boolean'&&
    count(r.count)&&r.count>0&&r.count<=samples);
 return {summary:data.summary,runs,rescued:data.rescued,incomplete:runs.length!==data.runs.length};
}

function locations(data,samples){
 if(typeof data?.summary!=='string')return null;
 const {summary,hits,unknown,conflicts}=data;
 // A frame can have both a detection and a caption conflict.
 if(![hits,unknown,conflicts].every(n=>count(n)&&n<=samples))return null;
 return {summary,hits,unknown,conflicts};
}

// Totals cover the full section. A report may only include selected examples.
function recognition(data,frames){
 if(!data)return null;
 const {samples,matched,uncertain,conflicts,summary}=data;
 if(![samples,matched,uncertain,conflicts].every(count)||
    matched+uncertain+conflicts!==samples)return null;
 const observations=samples?list(data.observations).filter(o=>text(o?.text)&&
   ['match','conflict','uncertain'].includes(o.status)&&unit(o.confidence))
   .map(o=>observation(o,frames)):[];
 const temporal=samples?movement(data.temporal,frames,samples):null;
 const spatial=samples?locations(data.spatial,samples):null;
 const incomplete=!Array.isArray(data.observations)||observations.length!==data.observations.length||
   observations.some(o=>o.frame==null||o.incomplete)||!!samples&&(
     data.temporal!==undefined&&(!temporal||temporal.incomplete)||data.spatial!==undefined&&!spatial);
 return {samples,matched,uncertain,conflicts,summary:samples&&text(summary)?summary:'',observations,
   temporal,spatial,incomplete};
}

// A plan can carry placeholder scores before any frames have been rendered.
// Only attach measurements to an identified file from a completed screening.
function measured(item,frames){
 const hash=digest(item?.hash);
 if(!hash)return null;
 const penalty=Number.isFinite(item.penalty)&&item.penalty>=0?item.penalty:null;
 const blocked=typeof item.blocked==='boolean'?item.blocked:null;
 const flags=list(item.flags).filter(f=>text(f?.text)).map(({frame,text})=>({
   frame:localFrame(frame,frames),text
 }));
 const content=recognition(item.content,frames);
 const incomplete=penalty==null||blocked==null||!Array.isArray(item.flags)||
   flags.length!==item.flags.length||flags.some(f=>f.frame==null)||
   item.content!==undefined&&(!content||content.incomplete);
 return {hash,penalty,blocked,flags,content,incomplete};
}

// The recorded winner, the preference based on movement and the final
// observation are separate. Don't infer one from another or from the score.
function compareActions(data,frames,chosen,final){
 if(!chosen||!Array.isArray(data?.items))return null;
 const {preferred,applied,summary}=data;
 const states=['已确认','待核对','证据不足'];
 if(![...names,''].includes(preferred)||typeof applied!=='boolean'||typeof summary!=='string'||
    applied&&preferred!==chosen.name||preferred&&!data.items.length)return null;
 const items=data.items.filter(row=>text(row?.text)&&localFrame(row.start,frames)!=null&&
   Number.isSafeInteger(row.end)&&row.start<row.end&&row.end<=frames&&
   states.includes(row.draft)&&states.includes(row.revision)&&
   (final?states.includes(row.final):!row.final));
 if(items.length!==data.items.length)return null;
 return {items,preferred,applied,summary};
}

// Show the rationale from the selected cut only. Match its final render and
// validate each local frame before making it a playback target.
function editorialNotes(record,frames){
 if(!Array.isArray(record?.items)||typeof record.summary!=='string'||!count(frames))return null;
 const items=record.items.filter(item=>text(item?.kind)&&text(item.text)&&
   ['apply','review','keep'].includes(item.action)&&localFrame(item.frame,frames)!=null)
   .map(({frame,kind,action,text})=>({frame,kind,action,text}));
 return {summary:record.summary.trim(),items,incomplete:items.length!==record.items.length};
}

function localSelection(record,winner){
 if(!record||record.picture!==winner||!names.includes(record.sound)||
    ![...names,'组合'].includes(record.labels)||!text(record.reason)||typeof record.changed!=='boolean')return null;
 const {picture,labels,sound,reason,changed}=record;
 return {picture,labels,sound,reason:reason.trim(),changed};
}

function continuitySelection(record){
 if(!text(record?.summary)||!text(record.decision)||!count(record.before)||!count(record.after)||
    typeof record.protected!=='boolean'||!Array.isArray(record.flags)||!record.flags.every(text))return null;
 const {summary,decision,before,after,flags}=record;
 return {summary:summary.trim(),decision:decision.trim(),before,after,protected:record.protected,
   flags:[...new Set(flags.map(flag=>flag.trim()))]};
}

// Each section carries the same full-film counts. Never add them up or pick
// one section as the authority when two records disagree.
export function continuityTotals(rows){
 const records=rows.map(row=>row?.continuity44).filter(Boolean);
 if(!records.length)return null;
 const {before,after}=records[0];
 return records.every(r=>r.before===before&&r.after===after)?{before,after}:{conflict:true};
}

// Evidence stays in the render it describes. Half-open local frame ranges
// are informational only; a candidate need not share the final cut's timing.
function spanEvidence45(render,frames){
 const span=render.content?.action_span45;
 if(!span||!count(frames)||typeof render.blocked!=='boolean')return null;
 const range=w=>localFrame(w?.start,frames)!==null&&count(w.end)&&w.start<w.end&&w.end<=frames;
 const windows=list(span.windows).filter(w=>range(w)&&text(w.text)&&Array.isArray(w.phases)&&
   w.phases.length===3&&w.phases.every((p,i)=>{
     const inPhase=f=>count(f)&&(f-w.start)*3>=i*(w.end-w.start)&&(f-w.start)*3<(i+1)*(w.end-w.start);
     return count(p?.samples)&&count(p.hits)&&p.hits<=p.samples&&p.samples<=Math.ceil((w.end-w.start)/3)&&
       (!p.hits?p.first==null&&p.last==null:inPhase(p.first)&&inPhase(p.last)&&p.last-p.first>=p.hits-1);
   }));
 const labels=list(span.labels).filter(w=>{
   if(!range(w)||!count(w.stop)||w.stop<w.end||w.stop>frames||!['leaving','passing'].includes(w.action)||
      ![w.review,w.grounded,w.motion?.valid].every(v=>typeof v==='boolean'))return false;
   const points=(a,b)=>Array.isArray(a)&&a.every((v,i)=>count(v)&&v>=w.start&&v<b&&(!i||v>a[i-1]));
   return points(w.tail,w.stop)&&points(w.hard,w.stop)&&points(w.opposed,w.end)&&
      (!w.review||w.grounded&&w.motion.valid&&!w.hard.length&&w.tail.length>=2&&w.opposed.length>=2&&
        w.opposed.at(-1)<w.tail[0]);
 });
 return windows.length||labels.length?{windows,labels,blocked:render.blocked}:null;
}

function reviewEvidence45(trace,linkage,data,frames){
 const supply=['applied','declined','keep'].includes(trace?.status)&&text(trace.reason)&&
   count(trace.alternatives)&&Array.isArray(trace.moves)?
   {status:trace.status,reason:trace.reason,alternatives:trace.alternatives,
    moved:trace.status==='applied'?trace.moves.length:0}:null;
 const protection=linkage.filter(x=>x.kind==='防误改'&&x.frame!==null&&['keep','move','apply','remove','review'].includes(x.action));
 const final=spanEvidence45(data.final,frames);
 const trials=data.winner==='单稿'?[]:names.flatMap(name=>{
   const span=spanEvidence45(data.candidates.find(c=>c.name===name),frames);
   return span?[{name,...span}]:[];
 });
 return supply||protection.length||final||trials.length?{supply,protection,final,trials}:null;
}

// These are explanations of the final decision. Never promote diagnostic
// frames (including a displaced shot's old frame) to timeline seek targets.
function qualitySelection46(record,frames){
 if(!record||!count(frames)||!frames)return null;
 const binding=list(record.binding).filter(b=>localFrame(b?.frame,frames)!==null&&
    text(b.label)&&text(b.text)&&['supported','unknown','conflict'].includes(b.state))
    .map(({frame,label,text,state})=>({frame,label:label.trim(),text:text.trim(),state}));
 // The change log includes both source scheduling and caption corrections.
 // A moved or withdrawn label describes an edit, not a remaining conflict.
 const allocation=list(record.allocation).filter(a=>localFrame(a?.frame,frames)!==null&&
    text(a.text)&&['apply','keep','review','move','remove'].includes(a.action))
    .map(({frame,text:message,action,kind})=>({frame,text:message.trim(),action,...(text(kind)?{kind:kind.trim()}:{} )}));
 const decision=text(record.decision)?record.decision.trim():'';
 const baseline=text(record.baseline)?record.baseline.trim():'';
 const risks=[...new Set(list(record.risks).filter(text).map(x=>x.trim()))];
 const blocked=typeof record.blocked==='boolean'?record.blocked:null;
 if(!decision&&!baseline&&!binding.length&&!allocation.length&&!risks.length&&blocked===null)return null;
 return {binding,allocation,decision,baseline,risks,blocked};
}

// Only show what the selected, verified timeline actually contains. A note
// without a frame may describe a whole section. Never invent a seek target.
function minimaxNotes(record,frames){
 if(!Array.isArray(record?.items)||!count(frames)||!frames)return null;
 const summary=text(record.summary)?record.summary.trim():'';
 const items=record.items.filter(item=>['opening','leader','prompt'].includes(item?.kind)&&
   ['apply','keep','review'].includes(item.action)&&text(item.text)&&
   (item.frame==null||localFrame(item.frame,frames)!==null))
   .map(({kind,action,text,frame})=>({kind,action,text:text.trim(),frame:frame??null}));
 return {summary,items,incomplete:items.length!==record.items.length};
}

export function screeningEntry({screening:data,frames,linkage:actions,editorial39,trials41,quality46:record46,minimax47:record47},context){
 if(!['待渲染','待合成','已复核'].includes(data?.stage))return null;
 const reviewed=data.stage!=='待渲染';
 const final=data.stage==='已复核'?measured(data.final,frames):null;
 const verifiedFinal=context?.verified===true&&!!final&&final.hash===digest(context.hash);
 const engine=context?.engine;
 const single=qualityEngines.includes(engine)&&verifiedFinal&&data.winner==='单稿'&&
   list(data.candidates).length===1&&data.candidates[0]?.name==='单稿';
 const candidates=(single?['单稿']:names).map(name=>{
   const matches=list(data.candidates).filter(c=>c?.name===name);
   const item=matches.length===1?matches[0]:null;
   const render=reviewed?measured(item,frames):null;
   const relevance=rating(item?.relevance),score=render?rating(item.score):null;
   const current=arcEngines.includes(engine)&&verifiedFinal&&render;
   const moments=list(item?.arc41?.responses).filter(beat=>count(beat?.moment)&&beat.moment<=frames);
   const suffix=moments.length?'。主角回应 '+moments.map(b=>b.moment).join(' / ')+' 帧，按主体角色统计。下方「回应时机」沿用原指定镜头类别，范围可能不同。':'';
   const v=item?.panel42;
   const trusted=current&&panelEngines.includes(engine)&&!!digest(v?.sheet)&&!!digest(v.packet)&&
     Number.isInteger(v.frame)&&v.frame>=0&&v.frame<frames&&text(v.reason)&&Array.isArray(v.grades)&&
     v.grades.length===3&&v.grades.every(g=>Number.isInteger(g)&&g>=1&&g<=5)&&v.total===v.grades.reduce((a,b)=>a+b,0);
   const narrative=current&&text(item?.arc41?.summary)?item.arc41.summary+suffix:'';
   const grades=trusted?'视觉复评 '+v.total+'/15　主体、叙事、清晰度各 '+v.grades.join(' / ')+' 分。第 '+v.frame+' 帧，'+v.reason:'';
   const arc=[narrative,grades].filter(Boolean).join('　')||null;
   return {name,relevance,score,render,...(arc?{arc}:{})};
 });
 const rendered=candidates.filter(c=>c.render);
 const reasons=list(data.reasons).filter(text);
 const guard=reviewed?list(data.guard).filter(text):[];
 const linkage=list(actions).filter(a=>text(a?.text)&&text(a.kind)&&text(a.action))
   .map(({kind,action,frame,text})=>({kind,action,frame:localFrame(frame,frames),text}));
 const winner=candidates.find(c=>c.name===data.winner)??null;
 const chosen=rendered.length===2||single?winner:null;
 const actionReview=reviewed?compareActions(data.action_review,frames,chosen,final):null;
 const bound=editorial39!==undefined&&editorialEngines.includes(engine)&&verifiedFinal&&!!chosen;
 const editorial=bound?editorialNotes(editorial39,frames):null;
 const editorialPending=editorial?.items.some(i=>i.action==='review');
 const hasLocal=!single&&localEngines.includes(engine)&&verifiedFinal&&!!chosen&&data.local43!==undefined;
 const local43=hasLocal?localSelection(data.local43,chosen.name):null;
 const hasContinuity=continuityEngines.includes(engine)&&verifiedFinal&&!!chosen&&data.continuity44!==undefined;
 const continuity44=hasContinuity&&list(data.candidates).length===2?continuitySelection(data.continuity44):null;
 const hasMiniMax=engine==='0.47'&&verifiedFinal&&!!chosen&&record47!==undefined;
 const minimax47=hasMiniMax?minimaxNotes(record47,frames):null;
 const miniPending=minimax47?.items.some(i=>i.action==='review');
 const incomplete=reviewed&&(
   hasMiniMax&&(!minimax47||minimax47.incomplete)||
   hasLocal&&!local43||hasContinuity&&!continuity44||
   bound&&(!editorial||editorial.incomplete)||!chosen||!single&&(list(data.candidates).length!==2||!reasons.length)||
   data.action_review!==undefined&&!actionReview||
   data.guard!==undefined&&(!Array.isArray(data.guard)||guard.length!==data.guard.length)||
   actions!==undefined&&(!Array.isArray(actions)||linkage.length!==actions.length||linkage.some(a=>a.frame==null))||
   !single&&candidates.some(c=>c.score==null||c.relevance==null||c.render?.incomplete)||
   data.final!=null&&(!final||final.incomplete));
 // The final pass supersedes the candidates. Never put a rejected cut's
 // markers on the timeline, even if its score exceeds the recorded winner's.
 const current=final||(!data.final&&chosen?.render);
 const notes=(current?.flags||[]).map(f=>({...f,level:'review',kind:final?'合成后疑点':'采用版疑点'}));
 const decision=single?'已复核单稿':chosen?(localEngines.includes(engine)?'画面采用':'采用')+chosen.name:reviewed?'择优记录不完整':'待渲染';
 const content=final?.content;
 const needsReview=content&&(!content.samples||content.conflicts>0||content.uncertain>0||content.spatial?.conflicts>0);
 const actionPending=actionReview?.items.some(row=>row.final!=='已确认');
 const verifiedPair=verifiedFinal&&chosen&&list(data.candidates).length===2;
 const evidence45=evidenceEngines.includes(engine)&&(verifiedPair||single)?
   reviewEvidence45(trials41?.supply45,linkage,data,frames):null;
 // A controlled replay can have only one candidate. The bound final is
 // authoritative here even when a pairwise preference is unavailable.
 const quality46=qualityEngines.includes(engine)&&verifiedFinal?qualitySelection46(record46,frames):null;
 const showMiniMax=minimax47&&(minimax47.summary||minimax47.items.length);
 return {...(showMiniMax?{minimax47}:{}),...(single?{single:true}:{}),...(quality46?{quality46}:{}),...(evidence45?{evidence45}:{}),reviewed,candidates,rendered,chosen,reasons,guard,linkage,final,notes,decision,incomplete,actionReview,editorial,local43,continuity44,
   summary:[decision,...(local43?['图注'+local43.labels,'声音'+local43.sound]:[]),...reasons].join(' · '),playbackHash:current?.hash??null,
   pending:incomplete||miniPending||editorialPending||!final||final.blocked||notes.length>0||!!needsReview||!!actionPending||linkage.some(a=>a.action==='review')};
}

export function matchesScreening(entry,hash){
 return !!entry.playbackHash&&entry.playbackHash===digest(hash);
}

// A short hold across a cut can be deliberate. Only surface the overlap
// for playback, leaving the recorded decision and review counts unchanged.
export function labelCarryovers(section,index,entry,project,verified,hash,engine){
 const {frames,media}=section, cuts=media?.cuts, fps=project.fps;
 if(verified!==true||!carryoverEngines.includes(engine)||!entry.final||!matchesScreening(entry,hash)||
    !Number.isFinite(fps)||fps<=0||!count(frames)||!count(section.start_frame)||
    media?.frames!==frames||media.offset!==section.start_frame||
    !Array.isArray(cuts)||cuts.length!==section.shots||cuts[0]!==0||
    cuts.some((f,i)=>localFrame(f,frames)==null||i>0&&f<=cuts[i-1]))return [];
 const segments=project.revision_inputs?.decision?.segments;
 const plan=segments?.[index];
 if(segments!=null){
   if(!Array.isArray(segments)||!Array.isArray(plan?.shots)||plan.shots.length!==cuts.length||
     !Array.isArray(plan.labels)||plan.labels.length!==section.labels||
     plan.shots.some((shot,i)=>!Array.isArray(shot)||shot[2]!==((cuts[i+1]??frames)-cuts[i])))return [];
 }
 const hits=new Map();
 for(const sample of entry.final.content?.observations||[]){
   if(sample.frame==null)continue;
   for(const [,name] of sample.text.matchAll(/已检出「([^「」]+)」/gu)){
     if(!hits.has(name))hits.set(name,[]);
     hits.get(name).push(sample.frame);
   }
 }
 const result=[],limit=Math.round(fps/2);
 for(let i=1;i<cuts.length;i++){
   const frame=cuts[i],next=cuts[i+1]??frames;
   for(const [name,samples] of hits){
     const tags=plan?.labels.filter(l=>Array.isArray(l)&&l[3]==='tag'&&l[4]===name&&
       count(l[0])&&count(l[1])&&l[0]>=cuts[i-1]&&l[0]<frame&&l[1]>frame&&
       l[1]<=next&&l[1]-frame<=limit);
     if(plan&&tags.length!==1)continue;
     const [start,end]=tags?.[0]??[cuts[i-1],next];
     if(samples.some(f=>f>=Math.max(start,frame-limit)&&f<frame)&&
        samples.some(f=>f>=frame&&f<Math.min(end,frame+limit))){
       result.push({name,frame,overlap:plan?end-frame:null});
     }
   }
 }
 return result;
}
