import React,{useState,useMemo} from 'react'
import {clamp} from './layer-time.js'

const none=[]
export function useTimelineSelection(doc,selected,select){
 const [multi,setMulti]=useState(null)
 const {linked,live}=useMemo(()=>{
  const linked=new Map()
  for(const g of doc.timeline?.groups||none) for(const id of g) linked.set(id,g)
  return {linked,live:new Set(doc.items.map(i=>i.id))}
 },[doc.items,doc.timeline])
 const active=multi?.last===selected?multi.ids:null
 const picked=useMemo(()=>{
  const ids=new Set()
  for(const id of active||[selected])if(live.has(id))for(const key of linked.get(id)||[id])ids.add(key)
  return ids
 },[active,selected,linked,live])
 function choose(id,append=false){
  const candidates=linked.get(id)||[id]
  if(append&&picked.size){
   const entries=new Set(picked)
   if(entries.has(id)&&entries.size>candidates.length)candidates.forEach(k=>entries.delete(k))
   else candidates.forEach(k=>entries.add(k))
   const ids=Array.from(entries),last=ids.at(-1)
   setMulti({ids,last})
   select(last)
   return
  }
  if(!active||!picked.has(id)){
   setMulti(null)
   select(id)
  }
 }
 return {picked,linked,choose,reset:()=>setMulti(null)}
}

export function separateLanes(lanes,doc){
 const tracks=doc.timeline?.lanes||none
 const assigned=new Set(tracks.flatMap(t=>t.ids))
 return Object.entries(lanes).flatMap(([kind,[name,Icon,color]])=>{
  const row=doc.items.filter(i=>i.kind===kind)
  const base={kind,name,Icon,color,key:kind,row:row.filter(i=>!assigned.has(i.id))}
  return [base,...tracks.filter(t=>t.kind===kind).map(t=>{
   const ids=new Set(t.ids)
   return {...base,key:kind+'-'+t.name,name:t.name,custom:true,row:row.filter(i=>ids.has(i.id))}
  })]
 })
}

const titles={group:'编组',ungroup:'解组',move:'联动移动',roll:'滚动修剪',delete:'全轨波纹删除',lane:'移入分轨',unlane:'移回默认轨道',insert:'全轨波纹插入'}
export async function commitTimeline(action,doc,command){
 return await action('arrange',{version:doc.version,reason:titles[command.op],command})
}

export default function TimelineTools({doc,frame,picked,linked,commit,busy,reset,item,openSources}){
 const [mode,setMode]=useState('link')
 const [step,change]=useState('1')
 const [name,rename]=useState('')
 const [mark,setMark]=useState(null)
 const [confirm,ask]=useState(null)
 const ids=Array.from(picked)
 const rows=doc.items.filter(i=>picked.has(i.id))
 const locked=busy||rows.some(i=>i.locked)
 const grouped=ids.some(id=>linked.has(id))
 const splitOK=ids.length>0&&rows.every(i=>i.kind===rows[0].kind)&&['ring','fx','overlay','label','music'].includes(rows[0].kind)
 const lanes=doc.timeline?.lanes||none
 const stepOK=Number.isInteger(Number(step))&&Number(step)!==0
 const first=rows.length?Math.min(...rows.map(i=>i.start)):frame
 const last=rows.length?Math.max(...rows.map(i=>i.end)):frame+1
 const defaults={start:first,end:last}
 const {start,end}=mark?.version===doc.version?mark:defaults
 const length=Number(end)-Number(start)
 const valid=start!==''&&end!==''&&Number.isInteger(+start)&&Number.isInteger(+end)&&start>=0&&end<=doc.frames&&length>0&&length<doc.frames
 const affected=doc.items.filter(i=>i.end>+start)
 const holds=affected.filter(i=>i.locked).length
 const signature=doc.version+'/'+start+'/'+end
 const waiting=signature===confirm
 const update=values=>{ask(null);setMark({version:doc.version,start,end,...values})}
 const button=(op,text,disabled,params={},tip=text)=>
   <button type="button" title={tip} disabled={disabled||busy} className="ls-line" onClick={async()=>{
    if(await commit({op,...params})){
     if(['group','ungroup','lane','unlane'].includes(op))reset()
     if(op==='lane')rename('')
    }
   }}>{text}</button>
 return <div className="ls-protools ls-row" role="group" aria-label="联动剪辑工具">
  <div className="ls-path ls-row">
   {[['link','联动'],['cut','波纹'],['lane','分轨']].map(([id,title])=>
    <button type="button" key={id} aria-pressed={id===mode} onClick={()=>{ask(null);setMode(id)}}>{title}</button>)}
  </div>
  {mode==='link'&&<>
   <button type="button" title="清除附加选择" disabled={busy} onClick={reset}>已选 {ids.length}</button>
   {button('group','编组',locked||ids.length<2||linked.get(ids[0])?.length===ids.length,{ids})}
   {button('ungroup','解组',locked||!grouped,{ids})}
   <span className="ls-gap"/>
   <label>偏移 <input aria-label="偏移帧数" type="number" step="1" value={step} onChange={e=>change(e.target.value)}/> 帧</label>
   {button('move','联动移动',locked||!ids.length||!stepOK,{ids,delta:+step})}
   {button('roll','滚动修剪',locked||item?.kind!=='video'||ids.length!==1||!stepOK,{id:item?.id,delta:+step},'移动所选主画面与下一镜之间的切点，须有可用原片余量')}
   <span className="ls-dim">按住 Ctrl 或 Shift 多选 · 可输入负帧</span>
  </>}
  {mode==='lane'&&<>
   <span className="ls-dim">已选 {ids.length}</span>
   <input type="text" maxLength={5} aria-label="分轨名称" list="ls-subtracks" value={name} onChange={e=>rename(e.target.value)} placeholder="新建或选分轨"/>
   <datalist id="ls-subtracks">{lanes.filter(t=>t.kind===rows[0]?.kind).map(t=><option value={t.name} key={t.name}/>)}</datalist>
   {button('lane','移入分轨',locked||!splitOK||!name.trim(),{ids,name:name.trim()})}
   {button('unlane','移回默认轨',locked||!lanes.some(t=>t.ids.some(k=>picked.has(k))),{ids})}
   <span className="ls-dim">同类图注、标记、叠加、音乐或音效可独立锁定和隐藏 · 空分轨自动收起</span>
  </>}
  {mode==='cut'&&<>
   <button type="button" className="ls-line" onClick={()=>update(defaults)}>取选区</button>
   <button type="button" onClick={()=>update({start:frame})}>设入点</button>
   <input type="number" aria-label="波纹入点帧" min="0" max={doc.frames-1} value={start} onChange={e=>update({start:e.target.value})}/>
   <button type="button" title="将当前帧也包含在选区内" onClick={()=>update({end:frame+1})}>设出点</button>
   <input type="number" aria-label="波纹结束帧（不含）" min="1" max={doc.frames} value={end} onChange={e=>update({end:e.target.value})}/>
   <span className="ls-dim">{valid?'删 '+length+' 帧 · 全轨含口播'+(holds?' · '+holds+' 处锁定':''):'请选择部分时间范围'}</span>
   <button type="button" className="ls-danger" disabled={busy||!valid||!!holds} onClick={async()=>{
     if(!waiting){ask(signature);return}
     ask(null)
     if(await commit({op:'delete',start:+start,end:+end})){setMark(null);reset()}
   }}>{waiting?'确认删除 '+length+' 帧':'波纹删除'}</button>
   {waiting?<button type="button" onClick={()=>ask(null)}>取消</button>:
       <button type="button" className="ls-line" onClick={openSources} disabled={busy}>从原片插入</button>}
  </>}
 </div>
}

export function groupDrag(e,i,doc,ids,width,snap,marks,snapDelta,commit,show){
 const targets=doc.items.filter(row=>ids.has(row.id))
 if(targets.some(row=>row.locked))return
 const node=e.currentTarget,origin=e.clientX
 node.setPointerCapture(e.pointerId)
 const left=-Math.min(...targets.map(x=>x.start))
 const right=doc.frames-Math.max(...targets.map(x=>x.end))
 const edges=[i.start,i.end]
 let movement=0
 node.onpointermove=v=>{
  if(!movement&&Math.abs(v.clientX-origin)<3)return
  movement=Math.round((v.clientX-origin)*doc.frames/width)
  if(snap&&!v.altKey)movement=snapDelta(movement,edges,marks,Math.min(9,Math.floor(5*doc.frames/width)))
  movement=clamp(movement,left,right)
  show({ids,delta:movement})
 }
 node.onpointerup=node.onpointercancel=node.onlostpointercapture=v=>{
  node.onpointerup=node.onpointercancel=node.onpointermove=node.onlostpointercapture=null
  show(null)
  if(v.type==='pointerup'&&movement)commit({op:'move',ids:[...ids],delta:movement})
 }
}
