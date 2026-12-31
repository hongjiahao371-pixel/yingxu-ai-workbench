import {shotStart} from './continuity-utils.js';

const count=v=>Number.isSafeInteger(v)&&v>=0;
const text=v=>typeof v==='string'&&v.trim().length>0;
const array=v=>Array.isArray(v)?v:[];
const record=v=>v&&typeof v==='object'&&!Array.isArray(v);

function evaluation(data,frames){
 if(!record(data))return null;
 const score=Number.isFinite(data.score)&&data.score>=0&&data.score<=100?data.score:null;
 const penalties=Object.entries(record(data.penalties)?data.penalties:{})
   .filter(([key,value])=>text(key)&&Number.isFinite(value)&&value>=0);
 const notes=array(data.notes).filter(n=>text(n?.text)).map(n=>({
   text:n.text,frame:count(n.frame)&&n.frame<frames?n.frame:null,level:'review'
 }));
 const similar=count(data.novelty?.frames)?data.novelty.frames:null;
 const pairs=array(data.novelty?.pairs).filter(p=>p&&[p.shot,p.prior_section,p.prior_shot,p.frames].every(count))
   .map(({shot,prior_section,prior_shot,frames,similarity})=>({
     shot,prior_section,prior_shot,frames,
     similarity:Number.isFinite(similarity)&&similarity>=0&&similarity<=1?similarity:null
   }));
 if(score==null&&!penalties.length&&!notes.length&&similar==null&&!pairs.length)return null;
 return {score,penalties:Object.fromEntries(penalties),notes,similar,pairs,
   incomplete:score==null||notes.length!==array(data.notes).length||pairs.length!==array(data.novelty?.pairs).length};
}

// Only the chosen cut has a timeline in the current project. Never substitute
// a proposal, even if it has the same score or the decision is missing.
export function aestheticsEntry(section){
 const data=section.aesthetics;
 if(!record(data))return null;
 const decision=text(data.decision)?data.decision.trim():'';
 const reasons=array(data.reasons).filter(text);
 const chosen=evaluation(data.chosen,section.frames);
 const previous=evaluation(data.previous,section.frames);
 const proposed=evaluation(data.proposed,section.frames);
 if(!decision&&!reasons.length&&!chosen&&!previous&&!proposed)return null;
 const columns=[['初剪',previous],['提案',proposed],['当前',chosen]].filter(([,value])=>value);
 const deductions=[...new Set(columns.flatMap(([,item])=>Object.keys(item.penalties)))];
 const notes=chosen?.notes||[];
 // The selected candidate often repeats the current notes verbatim. Keep
 // any different historical notes, including those from a rejected proposal.
 const details=item=>JSON.stringify([item?.notes,item?.pairs]);
 const history=columns.filter(([,item])=>item!==chosen&&(item.notes.length||item.pairs.length)&&details(item)!==details(chosen));
 const incomplete=!decision||!chosen||chosen.incomplete;
 return {decision,reasons,columns,history,deductions,chosen,notes,incomplete,
   candidates:count(data.candidates)?data.candidates:null,
   rejected:count(data.rejected)&&count(data.candidates)&&data.rejected<=data.candidates?data.rejected:null,
   summary:[decision,...reasons].filter(Boolean).join(' · ')||'审美复核',
   pending:incomplete||notes.length>0||chosen?.similar>0||chosen?.pairs.length>0};
}

// An earlier shot may belong to this very section. Only offer the two
// jumps when both indices are in order and match the recorded cut.
export function similarShots(sections,index,{shot,prior_section:prior,prior_shot:earlier}){
 if(![index,shot,prior,earlier].every(count)||prior>index||prior===index&&earlier>=shot)return null;
 const frame=shotStart(sections[index],shot),previous=shotStart(sections[prior],earlier);
 return frame==null||previous==null?null:{frame,previous};
}
