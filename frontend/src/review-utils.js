import {rowKey,types} from './picture-check-utils.js';

export const categories=['画面','字幕','口播','声音','标注','其他'];
export const rectStyle=([x,y,w,h])=>({left:x*100+'%',top:y*100+'%',width:w*100+'%',height:h*100+'%'});
export function videoBox(width,height,vw,vh){
  if(!width||!height||!vw||!vh)return null;
  const ratio=Math.min(width/vw,height/vh),w=vw*ratio,h=vh*ratio;
  return {left:(width-w)/2,top:(height-h)/2,width:w,height:h};
}
export function point(box,x,y){
  const norm=n=>Math.max(0,Math.min(1,n));
  return [norm((x-box.left)/box.width),norm((y-box.top)/box.height)];
}
export function dragRect(a,b){
  const [x,y]=a.map((v,i)=>Math.round(Math.min(v,b[i])*100000));
  const [u,v]=a.map((v,i)=>Math.round(Math.max(v,b[i])*100000));
  return [x,y,u-x,v-y].map(n=>n/100000);
}
export function makeNote(t,fps,duration,variable){
  const at=fps>0&&!variable ? Math.floor(t*fps+1e-5)/fps : t;
  const safe=+Math.min(Math.max(0,at),Math.max(0,duration-.001)).toFixed(6);
  const id=globalThis.crypto?.randomUUID?.()||'n'+Date.now()+'_'+Math.random().toString(36).slice(2);
  return {id,at:safe,end:safe,category:'画面',text:'',status:'repair',rect:null};
}
export function reviewed(report,book){
  const manual=(book?.notes||[]).map(n=>({
    kind:'manual',start:n.at,end:n.end,peak:n.at,detail:n.text,score:101,note:n
  }));
  const marks={...book?.marks};
  for(const r of manual)marks[rowKey(r)]=r.note.status;
  return {all:[...manual,...(report?.candidates||[])],marks};
}
export function handoffRows(all,marks){
  return all.map(r=>r.note ? {...r.note,manual:true} : {
    id:rowKey(r),at:r.peak,end:r.end,start:r.start,scene_index:r.scene_index,scene_id:r.scene_id,category:types[r.kind]||r.kind,
    text:r.detail,status:marks[rowKey(r)]||'pending',manual:false,rect:null
  }).sort((a,b)=>a.at-b.at);
}
// An old browser-only decision belongs to one exact scan. Do not overwrite a
// newer review or revive old marks after someone explicitly cleared them.
export function legacyMarks(report,book,raw){
  if(!report||!book||book.version!==0||report.fingerprint!==book.source_fingerprint)return {};
  const keys=new Set(report.candidates.map(rowKey));
  try{return Object.fromEntries(Object.entries(JSON.parse(raw||'{}')).filter(([k,v])=>keys.has(k)&&['keep','repair'].includes(v)))}
  catch{return {}}
}
export function changeStatus(book,active,status){
  if(active.note)return {notes:book.notes.map(n=>n.id===active.note.id?{...n,status}:n),marks:book.marks};
  const marks={...book.marks};
  if(status==='pending')delete marks[rowKey(active)];else marks[rowKey(active)]=status;
  return {notes:book.notes,marks};
}
export const syncBase=(a,b)=>(a.source==='export'&&b.source==='export'?(a.offset||0)-(b.offset||0):0);
