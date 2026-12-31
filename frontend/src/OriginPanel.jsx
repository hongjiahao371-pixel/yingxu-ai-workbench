import {Compound} from './Compound.jsx'
import React,{useState} from 'react'
import {activeAt} from './layer-time.js'
const label={direct:'原片直连',recipe:'原片与配方',scene:'原工程配方',baked:'保留画面'}
export function OriginPanel({doc,data,frame,action,seek,busy}){
 const [photo,setPhoto]=useState(null)
 const [report,setReport]=useState(null),[confirm,setConfirm]=useState(null)
 const shots=doc.items.filter(i=>i.kind==='video'),shot=shots.find(i=>activeAt(i,frame))
 const spec=data.origins?.[shot?.source],mode=i=>data.origins?.[i.source]?.mode||'baked'
 const linked=i=>['recipe','scene'].includes(mode(i))&&!i.locked
 const pool=shots.filter(linked),straight=shots.filter(i=>mode(i)==='direct').length,keep=shots.filter(i=>mode(i)==='baked')
 const check=async()=>{const r=await action('audit');if(r)setReport({...r,version:doc.version})}
 function run(key){seek(frame);setConfirm({key,version:doc.version})}
 return <section style={{fontSize:12,lineHeight:1.6}}><hr/>
  <h3>原片重建 · {shots.length} 镜</h3>
  <div style={{color:'#c4f285'}}>直连 {straight}　可重建 {pool.length}　保留 {keep.length}</div>
  {spec&&<p style={{overflowWrap:'anywhere'}}><strong>{spec.rebuilt?'已重建':label[spec.mode]}</strong>　{spec.source}<br/>
    {Number.isFinite(spec.in_frame)&&<>素材入点 {spec.mode==='direct'?Math.floor((shot.offset||0)*(spec.fps||doc.fps)/doc.fps):spec.in_frame} 帧　</>}
    {spec.fps>0&&<>{Number(spec.fps.toFixed(3))} fps</>}<br/>{spec.notes}</p>}
  <div className="ls-row" style={{flexWrap:'wrap'}}>
   {spec?.mode==='recipe'&&!spec.parts&&<button className="ls-line" disabled={busy} onClick={async()=>{seek(frame);setPhoto(await action('originFrame',{id:shot.id,frame}))}}>对照源帧</button>}
   <button className="ls-line" disabled={busy} onClick={check}>检查文件</button>
   {shot&&linked(shot)&&<button className="ls-cta" disabled={busy} onClick={()=>run(shot.id)}>重建当前镜头</button>}
   {pool.length>1&&<button className="ls-line" disabled={busy} onClick={()=>run('*')}>批量重建 {pool.length} 镜</button>}
  </div>
  {shot&&spec&&['recipe','direct'].includes(spec.mode)&&<Compound key={shot.id+shot.source+doc.version} {...{shot,spec,doc,frame,action,seek,busy}}/>}
  {photo?.version===doc.version&&photo.frame===frame&&<div><img style={{width:'100%',borderRadius:5}} src={photo.image} alt="原始画面对照"/>原片第 {photo.index} 帧 · 时间线第 {frame} 帧</div>}
  {confirm?.version===doc.version&&(confirm.key==='*'||confirm.key===shot?.id)&&<div><p>将从原片另存{confirm.key==='*'?pool.length:1}个镜头，保留独立图层。批量任务需要额外磁盘空间，完成后可撤销。</p>
   <button className="ls-cta" disabled={busy} onClick={()=>{action('rebuild',{id:confirm.key});setConfirm(null)}}>确认重建</button><button className="ls-line" onClick={()=>setConfirm(null)}>取消</button></div>}
  {report?.version===doc.version&&<><p>已检查 {report.checked} 份画面源，{report.issues.length} 处异常</p>
    {report.issues.map(i=><button className="ls-line" key={i.id+i.role} onClick={()=>seek(i.frame)}>第 {i.frame} 帧 · {i.role==='master'?'原片':'剪辑画面'}需检查</button>)}</>}
  {keep.length>0&&<details><summary style={{cursor:'pointer'}}>定位保留画面</summary>
    {keep.map(i=><button className="ls-overview" key={i.id} onClick={()=>seek(i.start)}>{i.start} 帧 · {data.origins?.[i.source]?.source||i.name}</button>)}</details>}
  <p>锁定的镜头不会被重建。替换后请复核遮挡、颜色和画面上的文字。</p>
 </section>
}