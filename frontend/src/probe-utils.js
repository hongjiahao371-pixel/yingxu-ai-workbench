import {clockTime} from './picture-check-utils.js';

const validTime=value=>Number.isFinite(value)&&value>=0;
const validCount=value=>Number.isSafeInteger(value)&&value>=0;

// Resolve by shot, not by asset. The same take may have multiple in-points and speeds.
export function probeChoices(project){
 const assets=new Map((project.assets||[]).map(a=>[a.id,a]));
 const scenes=[],renders=[];
 let frame=0;
 for(const [i,s] of (project.scenes||[]).entries()){
   if(!validCount(s.frames)||!Number.isFinite(project.fps)||project.fps<=0)break;
   const asset=assets.get(s.asset_id);
   if(s.id&&s.frames&&!s.mosaic&&asset?.kind==='video'){
     scenes.push({source:'scene',id:s.id,media:asset.id,fps:asset.fps,
       label:'镜头 '+(i+1)+' · '+clockTime(frame/project.fps)+' · '+(asset.name||'视频')});
   }
   frame+=s.frames;
 }
 for(const item of project.exports||[]){
   if(item.id&&item.revision===project.revision&&validTime(item.start??0)&&Number.isFinite(item.duration)&&item.duration>0)
     renders.unshift({source:'export',id:item.id,media:item.id,fps:project.fps,
       label:(item.kind||'导出')+' · '+clockTime(item.start??0)+' · '+(item.name||item.id)});
 }
 return {scene:scenes,export:renders};
}

export async function probeRequest(api,project,choice,signal){
 const {id,source}=choice;
 const r=await api('/projects/'+encodeURIComponent(project.id)+'/revision-probe',{
   method:'POST',body:{id,source,expected_revision:project.revision},signal
 });
 if(!r||r.revision!==project.revision||r.id!==id||r.source!==source)
   throw Error('工程或镜头已变化，请刷新后重新抽样。');
 const t=r.timing;
 if(![t?.start,t?.end,t?.timeline,t?.speed].every(validTime)||t.end<=t.start||!t.speed||
    !validCount(r.samples)||!validCount(r.cuts)||!Array.isArray(r.notes)||!r.notes.every(n=>typeof n==='string')||
    !Array.isArray(r.flags)||!r.flags.every(f=>validTime(f?.at)&&typeof f.kind==='string'&&typeof f.detail==='string')||
    !Array.isArray(r.windows)||!r.windows.every(w=>validTime(w?.start)&&validTime(w.end)&&w.end>w.start&&
      Number.isFinite(w.quality)&&typeof w.phase==='string'&&typeof w.detail==='string'))
   throw Error('抽样记录不完整，请检查视频后重试。');
 return r;
}

export function probePlayback(project,choice,result,at){
 if(result.id!==choice.id||result.source!==choice.source||result.revision!==project.revision||
    !validTime(at)||!(project.fps>0)||!Number.isFinite(project.fps))return null;
 const {start,end,speed,timeline}=result.timing;
 // Never search for another export that happens to cover this time.
 if(at<start||at>=end)return null;
 const seconds=timeline+(at-start)/speed;
 const absolute=Math.floor(seconds*project.fps+.001);
 const file=encodeURIComponent(choice.media),rendered=choice.source==='export';
 const url='/api/projects/'+encodeURIComponent(project.id)+(rendered?'/exports/'+file:'/assets/'+file+'/media');
 const step=Number.isFinite(choice.fps)&&choice.fps>0?1/choice.fps:speed/project.fps;
 return {source:rendered?'export':'video',url,seconds,absolute,offset:Math.min(end-.00001,at+.1*step),step};
}

export function probeBox(region){
 if(!Array.isArray(region)||region.length!==4||!region.every(x=>validTime(x)&&x<=1))return null;
 const [x,y,w,h]=region;
 if(!w||!h||x+w>1.002||y+h>1.002)return null;
 return {left:x*100+'%',top:y*100+'%',width:w*100+'%',height:h*100+'%'};
}
