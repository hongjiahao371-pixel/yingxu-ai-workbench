import {reviewPlayback} from './director-utils.js';
import {continuityFields,musicScale} from './continuity-utils.js';
import {aestheticsEntry} from './aesthetics-utils.js';
import {screeningEntry} from './screening-utils.js';

const text=v=>typeof v==='string'&&v.trim().length>0;
const titles={screening:'成片择优',aesthetics:'审美与取舍',narrative:'整段叙事',joint:'声画复核',action:'动作衔接',emotion:'情绪曲线',reuse:'素材复用'};

// A preference is the recorded editor decision. Do not infer it from totals
// or use a candidate from one section to fill in another.
function entry(section,key,context){
 if(key==='screening')return screeningEntry(section,context);
 if(key==='aesthetics')return aestheticsEntry(section);
 const packet=key==='narrative'||key==='joint'?section[key]:section.continuity?.[key];
 if(!text(packet?.summary)||!Array.isArray(packet.flags))return null;
 const flags=packet.flags.slice();
 if(key==='emotion'&&Array.isArray(packet.measured?.flags)){
   for(const f of packet.measured.flags){
     if(text(f?.detail)&&!flags.some(n=>n?.frame===f.frame&&n.detail===f.detail))flags.push({...f,kind:'实测配乐'});
   }
 }
 const notes=flags.filter(f=>text(f?.detail)).map(({frame,kind,detail})=>({
    frame:Number.isSafeInteger(frame)&&frame>=0&&frame<section.frames?frame:null,
    kind:text(kind)?kind:'待核对',text:detail,level:'review'
 }));
 const choices=key==='narrative'&&Array.isArray(packet.choices)?packet.choices.filter(c=>
   text(c?.name)&&Number.isFinite(c.score)&&typeof c.reason==='string'&&typeof c.selected==='boolean'):[];
 const selected=choices.filter(c=>c.selected);
 const incomplete=notes.length!==flags.length||key==='narrative'&&(
   !Array.isArray(packet.choices)||choices.length!==packet.choices.length||choices.length>0&&selected.length!==1);
 return {...continuityFields(key,packet,section.frames),summary:packet.summary,notes,choices,winner:selected.length===1?selected[0]:null,
         incomplete,pending:incomplete||notes.length>0};
}

export function sequenceGroups(sections,context){
 return Object.entries(titles).flatMap(([key,label])=>{
   const rows=sections.map(s=>entry(s,key,context)),items=rows.filter(Boolean);
   return items.length?[{key,label,rows,missing:rows.length-items.length,scale:key==='emotion'?musicScale(items):null,
      flagged:items.filter(e=>e.pending).length}]:[];
 });
}

// Prefer the actual file behind a sound check, even if the same revision
// later received a shorter export. A raw shot cannot reproduce the mix.
export function sequenceProject(project,verified,hash,needsMix){
 if(!verified||!text(hash))return needsMix?{...project,exports:[],scenes:[]}:project;
 const exports=(project.exports||[]).filter(e=>e.sha256===hash);
 return {...project,exports,scenes:needsMix?[]:project.scenes};
}

export function sectionPlayback(project,section){
 const {fps}=project;
 const start=section.start_frame/fps,end=(section.start_frame+section.frames)/fps;
 const exports=(project.exports||[]).filter(e=>(e.start??0)<=start&&
   (e.start??0)+e.duration+1e-5>=end);
 const clip=reviewPlayback({...project,exports,scenes:[]},section,0);
 if(!clip)return null;
 const stop=clip.offset+(section.frames-.15)/fps;
 return {...clip,stop};
}

// timeupdate alone can arrive a quarter second after a cut. Schedule from
// the media clock and land inside the last frame before the next shot plays.
export function watchSectionEnd(video,clip,clock=globalThis){
 if(!video||!Number.isFinite(clip.stop)||!(clip.step>0))return;
 const last=clip.stop-clip.step;
 const events=['playing','pause','seeking','seeked','ratechange','timeupdate'];
 let timer;
 function check(){
   clock.clearTimeout(timer);
   if(video.paused||video.seeking||!(video.playbackRate>0))return;
   const remaining=(last-video.currentTime)/video.playbackRate;
   if(remaining>0){
     timer=clock.setTimeout(check,Math.max(1,remaining*1000));
     return;
   }
   video.pause();
   video.currentTime=Math.max(clip.offset,last+clip.step*.15);
 }
 for(const evt of events)video.addEventListener(evt,check);
 check();
 return ()=>{
   clock.clearTimeout(timer);
   for(const evt of events)video.removeEventListener(evt,check);
 };
}
