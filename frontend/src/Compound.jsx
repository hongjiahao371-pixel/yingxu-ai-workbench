import React,{useState} from 'react'

export function Compound({shot,spec,doc,frame,action,seek,busy}){
 const layers=spec.parts?.layers||[],at=frame-shot.start+shot.offset
 const [pick,setPick]=useState(null),[draft,draftTo]=useState({}),[thumb,show]=useState(null),[extra,choose]=useState('')
 const media=Object.entries(doc.media).filter(([k,m])=>['video','image'].includes(m.kind)&&k!==shot.source)
 const target=layers[pick],lock=busy||shot.locked
 function select(l){
   show(null);setPick(l.index)
   const edit={dx:0,dy:0,zoom:1,opacity:1,...l.edit}
   draftTo({op:'set',index:l.index,...(l.mode==='mask'?{box:l.box}:l.mode==='title'?{title:l.title}:{edit})})
   if(at<l.start||at>=l.end)seek(Math.min(shot.end-1,Math.max(shot.start,shot.start-shot.offset+l.start)))
 }
 function update(key,v){
   show(null)
   draftTo(prev=>({...prev,edit:{...prev.edit,[key]:v}}))
 }
 function field(k,label,min,max,step=1){
   return <label key={k}>{label}<input aria-label={label} type="number" value={draft.edit[k]??1} min={min} max={max} step={step} onChange={e=>update(k,+e.target.value)} disabled={lock}/></label>
 }
 function commit(adjust){
   seek(frame);action('rebuild',{id:shot.id,adjust})
 }
 async function test(adjust){
   seek(frame);show(await action('compoundFrame',{id:shot.id,frame,adjust}))
 }
 return <details className="ls-cmp53" open={!!spec.parts}>
   <summary>复合镜头　{layers.length?layers.length+' 层':'＋ 新建'}</summary>
   {layers.map(l=><button key={l.index} className="ls-overview" aria-pressed={pick===l.index} disabled={lock}
     style={{display:'block',width:'100%',overflow:'hidden',textOverflow:'ellipsis',whiteSpace:'nowrap',textAlign:'left',color:pick===l.index?'#c4f285':'',opacity:l.start<=at&&at<l.end?1:.65}}
     title={l.name+' · '+l.start+'–'+l.end} onClick={()=>select(l)}>{l.index+1}　{l.protected?'隐私保护 · ':''}{l.name}</button>)}
   {target&&<><p>源内第 {target.start}–{target.end-1} 帧 {target.protected?' · 保护层不可移除':!target.mode?' · 随底片重建':''}</p>
    {target.mode==='source'&&<>
     <div className="ls-cols">{field('dx','合成水平偏移',-8192,8192)}{field('dy','合成垂直偏移',-8192,8192)}{field('zoom','缩放倍数',.1,2,.05)}{field('opacity','图层不透明度',0,1,.05)}</div>
     {target.curve&&<details><summary>画面渐变慢放</summary><div className="ls-cols">{field('speed','初速倍数',.1,1,.05)}{field('tail','末速倍数',.1,1,.05)}</div><p>按源帧表线性减速或提速，保持剪点和分轨声音。低帧率素材可能重复帧。</p></details>}
    </>}
    {target.mode==='title'&&<input aria-label="图解标题" value={draft.title} maxLength={16} onChange={e=>{show(null);draftTo({...draft,title:e.target.value})}}/>}
    {target.mode==='mask'&&<div className="ls-cols">{['遮罩左','遮罩上','遮罩宽','遮罩高'].map((label,j)=><label key={label}>{label}<input type="number" value={draft.box[j]} onChange={e=>{show(null);draftTo({...draft,box:draft.box.map((v,k)=>k===j?+e.target.value:v)})}}/></label>)}</div>}
    <div className="ls-row ls-wrap">
      <button disabled={lock} className="ls-line" onClick={()=>test(target.mode?draft:null)}>试看合成帧</button>
      {target.mode&&<button disabled={lock} className="ls-cta" onClick={()=>commit(draft)}>应用并重建</button>}
      {target.user&&<button disabled={lock} className="ls-line" onClick={()=>commit({op:'remove',index:target.index})}>移除图层</button>}
    </div>
    {thumb?.frame===frame&&<><img style={{width:'100%',borderRadius:5}} src={thumb.image} alt="合成参数试看"/><p>第 {frame} 帧 · 合成底片，不含外层字幕与调色</p></>}
   </>}
   <div className="ls-row ls-wrap" style={{marginTop:8}}>
    <select aria-label="复合镜头素材" value={extra} disabled={lock} style={{maxWidth:'100%'}} onChange={e=>choose(e.target.value)}><option value="">选择项目内素材</option>{media.map(([k,m])=><option key={k} value={k}>{m.name}</option>)}</select>
    <button className="ls-line" disabled={lock||!extra} onClick={()=>commit({op:'add',source:extra})}>＋ 画中画</button>
    <button className="ls-line" disabled={lock} onClick={()=>commit({op:'mask'})}>＋ 马赛克</button>
   </div>
   <p>改动只应用于本镜头，新图层从当前片段入点起生效。重建后可撤销。</p>
 </details>
}