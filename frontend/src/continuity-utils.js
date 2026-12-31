const index=v=>Number.isSafeInteger(v)&&v>=0;
const array=v=>Array.isArray(v)?v:[];

// Never jump to a neighbouring shot when the recorded motion extends past a cut.
function motion(event,frames){
 const {start_frame:start,end_frame:end}=event;
 function inside(frame){
   return index(start)&&index(end)&&end<=frames&&index(frame)&&start<=frame&&frame<end?frame:null;
 }
 return {word:event.word,complete:event.complete===true,
   moments:[['起势',event.entered===true?inside(event.enter_frame):null],
     ['接触',inside(event.actual)],['撤离',event.cleared===true?inside(event.clear_frame):null]]};
}

// The reuse report indexes the earlier shot. Recover its in-point only when
// the selected plan is unambiguous and accounts for the whole section.
export function shotStart(section,shot){
 const selected=array(section?.narrative?.choices).filter(c=>c?.selected===true);
 if(selected.length!==1||!index(shot))return null;
 const shots=array(selected[0].plan?.shots);
 if(shots.length!==section.shots||shot>=shots.length||
   !shots.every(x=>Array.isArray(x)&&index(x[2])&&x[2]>0))return null;
 const sum=list=>list.reduce((total,s)=>total+s[2],0);
 return sum(shots)===section.frames?sum(shots.slice(0,shot)):null;
}

export function continuityFields(key,packet,frames){
 if(key==='action')return {events:array(packet.events).filter(e=>typeof e?.word==='string').map(e=>motion(e,frames))};
 if(key==='reuse'){
   const {overlap_frames:overlap,saved_frames:saved}=packet;
   const items=array(packet.items).filter(x=>typeof x?.asset==='string'&&index(x.frame)&&x.frame<frames&&index(x.frames))
     .map(x=>({...x,first:array(x.earlier).find(pair=>Array.isArray(pair)&&pair.length===2&&pair.every(index))}));
   return {overlap:index(overlap)?overlap:null,saved:Number.isSafeInteger(saved)?saved:null,items};
 }
 if(key!=='emotion')return {};
 // The two series may have different sampling times. Match exact frame numbers
 // only. An unsampled value stays absent even where the chart joins two points.
 const byFrame=new Map();
 function collect(points,series){
   if(!Array.isArray(points))return;
   for(const point of points){
     if(!Array.isArray(point))continue;
     const [frame,value]=point;
     if(!Number.isSafeInteger(frame)||frame<0||frame>=frames||!Number.isFinite(value))continue;
     if(!byFrame.has(frame))byFrame.set(frame,{frame});
     byFrame.get(frame)[series]=value;
   }
 }
 collect(packet.points,'plan');
 collect(packet.measured?.points,'actual');
 const summary=packet.measured?.summary;
 const marks=array(packet.marks).filter(m=>typeof m?.text==='string'&&m.text.trim()&&
   Array.isArray(m.range)&&m.range.length===2&&m.range.every(index)&&m.range[0]<m.range[1]&&m.range[1]<=frames);
 return {samples:Array.from(byFrame.values()).sort((a,b)=>a.frame-b.frame),
   measuredSummary:typeof summary==='string'?summary:'',marks};
}

// Keep a common dB axis for the whole report, including while filtering.
export function musicScale(rows){
 let low=0,high=0;
 for(const {samples} of rows){
   for(const {plan,actual} of samples){
     low=Math.min(low,plan??0,actual??0);
     high=Math.max(high,plan??0,actual??0);
   }
 }
 return low===high?[-1,1]:[Math.floor(low),Math.ceil(high)];
}

export function nearestSample(samples,frame){
 return samples.reduce((best,p,i)=>
   Math.abs(p.frame-frame)<Math.abs(samples[best].frame-frame)?i:best,0);
}
