// Decision metadata is optional. Missing or damaged rows must not turn into
// successful repairs, nor hide the other three review views.
const count=n=>Number.isSafeInteger(n)&&n>=0;
const valid=m=>m&&[m.actions,m.targets,m.passed,m.total,m.errors].every(count)&&
 m.actions<=m.targets&&m.passed<=m.total;

export const decisionTitles={kept:'保留原方案',repaired:'已调整',review:'需复核'};

export function decisionMetrics(before,after){
 if(!valid(before)||!valid(after))return null;
 const ratio=(m,part,total)=>m[total]?m[part]+' / '+m[total]:'—';
 return [
   ['动作对齐',m=>ratio(m,'actions','targets')],
   ['关键句达标',m=>ratio(m,'passed','total')],
   ['错误数',m=>String(m.errors)]
 ].map(([title,format])=>({title,before:format(before),after:format(after)}));
}

export function decisionEntry(section){
 const a=section.automation;
 if(!a||typeof a.status!=='string'||!Object.hasOwn(decisionTitles,a.status))return null;
 const metrics=decisionMetrics(a.before,a.after);
 if(!metrics||!Array.isArray(a.remaining)||!Array.isArray(a.edits)||
    a.remaining.some(text=>typeof text!=='string')||
    a.edits.some(edit=>typeof edit?.text!=='string'))return null;
 const pending=a.status==='review'||a.remaining.length>0||a.after.errors>0;
 // A missing position should not discard the explanation, and cannot be
 // replaced by the start frame of a different clip.
 const notes=a.edits.map(({frame,text,kind})=>({
   frame:count(frame)&&frame<section.frames?frame:null,text,level:'edit',kind:typeof kind==='string'?kind:''
 }));
 return {status:a.status,candidates:count(a.candidates)?a.candidates:null,metrics,remaining:a.remaining,notes,pending,
   summary:decisionTitles[a.status]+' · '+notes.length+' 条调整记录'};
}

export function decisionGroup(sections){
 const rows=sections.map(decisionEntry);
 const recorded=rows.filter(Boolean);
 if(!recorded.length)return null;
 return {key:'automation',label:'自动决策',rows,
   missing:rows.length-recorded.length,
   adjusted:recorded.filter(r=>r.notes.length||r.status==='repaired').length,
   flagged:recorded.filter(r=>r.pending).length};
}