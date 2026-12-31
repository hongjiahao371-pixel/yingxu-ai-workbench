import {clockTime} from './picture-check-utils.js';

export const reviewLabels={pass:'通过',revise:'需返工',uncertain:'待确认'};
export const statusLabels={issue:'有疑点',review:'需核对',ok:'暂无疑点'};
export const filters={all:'全部',issue:'有疑点',pending:'未确认',revise:'需返工',pass:'已通过'};

export function filterSections(sections,filter,search=''){
 const q=search.trim().toLowerCase();
 return sections.filter(s=>{
   const verdict=s.review?.verdict;
   if(filter==='issue'&&s.status!=='issue')return false;
   if(filter==='pending'&&['pass','revise'].includes(verdict))return false;
   if((filter==='revise'||filter==='pass')&&verdict!==filter)return false;
   return !q||[s.title,s.kind,s.intent,s.text,s.review?.reason,...(s.findings||[])]
    .some(value=>value?.toLowerCase().includes(q));
 });
}

// A copy can have new section IDs. Locate the same moment even if boundaries shift.
export function sectionAt(sections,start){
 if(!Number.isFinite(start))return sections[0];
 return sections.find(s=>s.start<=start&&start<s.end)||
   sections.find(s=>s.start>=start)||sections.at(-1);
}

export const textLength=text=>Array.from(text.trim()).length;
export const canRepair=section=>!!section.candidates?.length&&(section.round??0)<2;
export const canAuto=section=>canRepair(section)&&section.status==='issue';

// Use the precise export inspected by the server, even when several previews overlap.
export function playbackFor(project,section,packet){
 if(packet?.source!=='export'||!packet.export_id||!Number.isFinite(packet.offset))return null;
 const source=project.exports?.find(x=>x.id===packet.export_id&&x.revision===project.revision);
 if(!source||!Number.isFinite(source.duration)||Math.abs((source.start??0)-packet.offset)>.02)return null;
 const lo=section.start-packet.offset,hi=section.end-packet.offset;
 if(!(hi>lo&&lo>=-.02&&hi<=source.duration+.02&&hi>0&&lo<source.duration))return null;
 return {url:'/api/projects/'+encodeURIComponent(project.id)+'/exports/'+encodeURIComponent(source.id),
   start:Math.max(0,lo),end:Math.min(source.duration,hi)};
}

export function metricRows(m={}){
 const decimals=v=>Number(v.toFixed(2)).toString();
 const ratio=v=>Number((v*100).toFixed(1))+'%';
 return [
   ['分析样本',m.sampled_frames,v=>v+' 帧'],
   ['平均亮度',m.brightness,decimals],
   ['暗部占比',m.dark_ratio,ratio],
   ['清晰度参考',m.sharpness,decimals],
   ['平均变化',m.mean_change,decimals],
   ['最大变化',m.peak_change,decimals],
   ['变化峰值时间',m.peak_at,clockTime],
   ['近静止占比',m.still_ratio,ratio],
   ['最长近静止',m.longest_still_seconds,v=>decimals(v)+' 秒']
 ].filter(([,v])=>Number.isFinite(v)).map(([label,v,format])=>[label,format(v)]);
}

export function directorRequest(api,pid,revision,action,fields={},signal){
 return api('/projects/'+encodeURIComponent(pid)+'/director/'+action,{
   method:'POST',body:{...fields,expected_revision:revision},signal
 });
}

export async function revisionReviewRequest(api,{id,revision},signal){
 const result=await api('/projects/'+encodeURIComponent(id)+'/revision-review',{
   method:'POST',body:{expected_revision:revision},signal
 });
 if(result?.revision!=null&&result.revision!==revision)throw Error('工程版本已变化，请重新复核。');
 const count=value=>Number.isInteger(value)&&value>=0;
 if(!Array.isArray(result?.sections)||typeof result.scope!=='string'||typeof result.verified!=='boolean'||
    !['errors','warnings','changes'].every(key=>count(result.summary?.[key]))||
    !result.sections.every(s=>typeof s?.name==='string'&&[s.frames,s.shots,s.labels].every(count)&&
      Number.isFinite(s.coverage)&&s.coverage>=0&&s.coverage<=100&&
      Array.isArray(s.changes)&&s.changes.every(text=>typeof text==='string')&&
      Array.isArray(s.issues)&&s.issues.every(i=>['error','review'].includes(i?.level)&&typeof i.text==='string'&&Number.isInteger(i.frame)))){
   throw Error('复核数据不完整，请检查工程版本后重试。');
 }
 return result;
}

// Project frames and review notes are 0-based. A mark must lie inside its
// section. Reject malformed timing rather than silently showing another shot.
export const craftLabels={selection:'选镜',timing:'叙事时机',sound:'情绪音效'};
export function craftEntry(section,kind){
 if(!Object.hasOwn(craftLabels,kind))return null;
 const entry=section.craft?.[kind];
 if(!entry||typeof entry.summary!=='string'||!Array.isArray(entry.notes))return null;
 return {summary:entry.summary,notes:entry.notes.filter(n=>typeof n?.text==='string'&&
   ['review','info'].includes(n.level)&&Number.isSafeInteger(n.frame)&&n.frame>=0&&n.frame<section.frames)};
}
export function craftGroups(sections){
 return Object.entries(craftLabels).flatMap(([key,label])=>{
   const rows=sections.map(s=>craftEntry(s,key));
   if(!rows.some(Boolean))return [];
   return [{key,label,rows,flagged:rows.filter(row=>row?.notes.some(n=>n.level==='review')).length}];
 });
}
export function reviewPlayback(project,section,frame){
 const {fps}=project,start=section.start_frame;
 if(!Number.isFinite(fps)||fps<=0||!Number.isSafeInteger(start)||start<0||
   !Number.isSafeInteger(frame)||frame<0||frame>=section.frames)return null;
 const absolute=start+frame,seconds=absolute/fps,center=(absolute+.15)/fps;
 if(!Number.isSafeInteger(absolute)||!Number.isFinite(center))return null;
 const root='/api/projects/'+encodeURIComponent(project.id);
 // Partial exports may start mid-project. Ignore stale renders even if they are newer.
 const found=(project.exports||[]).findLast(x=>x.id&&x.revision===project.revision&&
   Number.isFinite(x.start??0)&&(x.start??0)>=0&&Number.isFinite(x.duration)&&
   center>=(x.start??0)&&center<(x.start??0)+x.duration);
 const common={seconds,absolute};
 if(found)return {...common,source:'export',url:root+'/exports/'+encodeURIComponent(found.id),
   offset:center-(found.start??0),step:1/fps};
 let at=0;
 for(const shot of project.scenes||[]){
   if(!Number.isSafeInteger(shot.frames)||shot.frames<0)return null;
   if(absolute<at+shot.frames){
     const asset=project.assets?.find(a=>a.id===shot.asset_id);
     if(!asset?.id||shot.mosaic||!['image','graphic','video'].includes(asset.kind))return null;
     const url=root+'/assets/'+encodeURIComponent(asset.id)+'/media';
     if(asset.kind!=='video')return {...common,source:'image',url};
     const speed=shot.speed??1,base=shot.source_in??0;
     if(!Number.isFinite(speed)||speed<=0||!Number.isFinite(base)||base<0)return null;
     const offset=base+(absolute-at+.15)*speed/fps;
     if(!Number.isFinite(offset)||(Number.isFinite(asset.duration)&&offset>=asset.duration))return null;
     return {...common,source:'video',url,offset,step:speed/fps};
   }
   at+=shot.frames;
 }
 return null;
}