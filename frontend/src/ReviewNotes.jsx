import React,{useLayoutEffect,useRef,useState} from 'react';
import {Check,Focus,Trash2,X} from 'lucide-react';
import {clockTime,decisions} from './picture-check-utils.js';
import {categories,dragRect,point,rectStyle,videoBox} from './review-utils.js';

export function Region({video,draft,setDraft,note,now,disabled}){
  const [box,setBox]=useState(null),[temp,setTemp]=useState(null);
  const start=useRef(null);
  useLayoutEffect(()=>{
    const v=video.current;
    if(!v)return;
    const update=()=>setBox(videoBox(v.clientWidth,v.clientHeight,v.videoWidth,v.videoHeight));
    const obs=new ResizeObserver(update);
    obs.observe(v);v.addEventListener('resize',update);v.addEventListener('loadedmetadata',update);update();
    return ()=>{obs.disconnect();v.removeEventListener('resize',update);v.removeEventListener('loadedmetadata',update)};
  },[video]);
  const rect=draft?(temp||draft.rect):note?.rect;
  if(!box||(!draft&&(!rect||now<note.at-.12||now>Math.max(note.end,note.at+.55))))return null;
  const coords=e=>point(e.currentTarget.getBoundingClientRect(),e.clientX,e.clientY);
  function begin(e){
    if(!draft||disabled||!e.isPrimary||e.button!==0)return;
    e.preventDefault();e.currentTarget.setPointerCapture(e.pointerId);
    video.current.pause();start.current=coords(e);setTemp(null);
  }
  function move(e){if(e.isPrimary&&start.current)setTemp(dragRect(start.current,coords(e)))}
  function end(e){
    if(!start.current||!e.isPrimary)return;
    const r=dragRect(start.current,coords(e));start.current=null;setTemp(null);
    if(r[2]*box.width>=5&&r[3]*box.height>=5)setDraft(d=>({...d,rect:r}));
  }
  return <div className={'rv-plane'+(draft?' drawing':'')} style={box}
    onPointerDown={begin} onPointerMove={move} onPointerUp={end}
    onLostPointerCapture={()=>{start.current=null;setTemp(null)}} onClick={e=>e.stopPropagation()}>
    {rect&&<div className="rv-box" style={rectStyle(rect)}/>}
  </div>;
}

export function NoteForm({draft:d,setDraft,exists,commit,saving,now,offset,duration}){
  const [deleting,setDeleting]=useState(false);
  const patch=obj=>setDraft(n=>({...n,...obj}));
  return <form className="rv-form" onSubmit={e=>{e.preventDefault();if(!deleting&&d.text.trim()&&!saving)commit({...d,text:d.text.trim()})}}>
    <fieldset disabled={saving}>
      <div className="pc-line">
        <strong>{exists?'编辑批注':'添加批注'}</strong>
        <span>{clockTime(d.at+offset)}{d.end>d.at?' – '+clockTime(d.end+offset):''}</span>
        <button type="button" className="rv-link" disabled={now<=d.at+.01} onClick={()=>patch({end:Math.min(duration,now)})}>当前帧作结束</button>
        {d.end>d.at&&<button type="button" className="rv-link" onClick={()=>patch({end:d.at})}>仅起点</button>}
        <button className="pc-tool" type="button" aria-label="取消批注" onClick={()=>setDraft(null)}><X size={16}/></button>
      </div>
      <div className="rv-fields">
        <select aria-label="批注类型" value={d.category} onChange={e=>patch({category:e.target.value})}>
          {categories.map(c=><option key={c}>{c}</option>)}
        </select>
        <textarea maxLength={500} rows={2} aria-label="返修意见" autoFocus value={d.text}
          placeholder="写下要改的地方，可在画面上拖框定位" onChange={e=>patch({text:e.target.value})}
          onKeyDown={e=>{if(e.ctrlKey&&e.key==='Enter'&&!e.nativeEvent.isComposing)e.currentTarget.form.requestSubmit()}}/>
        <select aria-label="批注状态" value={d.status} onChange={e=>patch({status:e.target.value})}>
          {Object.entries(decisions).map(([k,v])=><option value={k} key={k}>{v}</option>)}
        </select>
      </div>
      <div className="pc-line rv-end">
        <Focus size={15}/>{d.rect?<button className="rv-link" type="button" onClick={()=>patch({rect:null})}>清除框选</button>:<span>在画面上拖动框选</span>}
        {exists&&!deleting&&<button type="button" className="pc-tool" aria-label="删除批注" onClick={()=>setDeleting(true)}><Trash2 size={15}/></button>}
        {deleting?<><button type="button" className="rv-link" onClick={()=>setDeleting(false)}>取消</button>
          <button className="button small rv-danger" type="button" onClick={()=>commit(null)}>确认删除</button></>:
          <button className="button small primary" type="submit" disabled={!d.text.trim()} title="Ctrl + Enter"><Check size={14}/>{saving?'正在保存':'保存批注'}</button>}
      </div>
    </fieldset>
  </form>;
}
