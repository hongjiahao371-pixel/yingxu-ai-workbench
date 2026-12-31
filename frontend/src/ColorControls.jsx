import React,{useState} from 'react'
import {ChevronLeft,ChevronRight,Diamond,Plus,ScanFace,Trash2} from 'lucide-react'
import {clamp} from './layer-time.js'
import {curvePath,localDefaults,regionAt,regionDefaults,removeKey,setGeometry} from './color-utils.js'

const basic=[
 ['exposure','曝光 EV',-2,2,.01],['contrast','对比度'],['shadows','阴影'],['highlights','高光'],['blacks','黑位'],['whites','白位'],
 ['temp','色温'],['tint','色调'],['sat','饱和度']
]
function Slider({label,k,value=0,update,min=-100,max=100,step=1,initial=0}){
 const [raw,type]=useState(null)
 const commit=el=>{
  const v=Number(el.value)
  if(el.value!==''&&Number.isFinite(v))update(+clamp(v,min,max).toFixed(5))
  type(null)
 }
 const range={min,max,step}
 return <label className="cs-slider">
  <span title="双击重置" onDoubleClick={()=>update(initial)}>{label}</span>
  <input type="range" aria-label={label} {...range} data-tone={k} value={value} onDoubleClick={()=>update(initial)} onChange={e=>update(+e.target.value)}/>
  <input type="number" aria-label={label+'数值'} {...range} value={raw??+value.toFixed(step>=1?1:3)} onChange={e=>type(e.target.value)}
   onBlur={e=>{if(raw!==null)commit(e.target)}} onKeyDown={e=>{if(e.key==='Enter')e.target.blur();if(e.key==='Escape'){e.stopPropagation();type(null)}}}/>
 </label>
}
export function Basic({cfg,set}){
 return <div>
  {basic.map(([k,label,min,max,step],i)=><React.Fragment key={k}>
   {i===0&&<h4>明暗</h4>}{i===6&&<h4>色彩</h4>}
   <Slider {...{label,k,min,max,step}} value={cfg[k]} update={v=>set({...cfg,[k]:v})}/>
  </React.Fragment>)}
 </div>
}
function Wheel({values,onChange,name}){
 // Hue ring uses degrees from +x clockwise. Preserve the mean of all three channels.
 const mean=values.reduce((sum,n)=>sum+n,0)/3
 const x=(values[0]-mean)/100,y=(values[1]-values[2])/Math.sqrt(3)/100
 const scale=Math.max(1,Math.hypot(x,y))
 function start(e){
  const el=e.currentTarget,r=el.getBoundingClientRect()
  el.setPointerCapture(e.pointerId)
  const move=ev=>{
   const dx=(ev.clientX-r.left)*2/r.width-1,dy=(ev.clientY-r.top)*2/r.height-1
   const len=Math.max(1,Math.hypot(dx,dy))
   onChange([dx,(-dx+Math.sqrt(3)*dy)/2,(-dx-Math.sqrt(3)*dy)/2].map(c=>Math.round(clamp(mean+c*100/len,-100,100))))
  }
  move(e);el.onpointermove=move
  el.onlostpointercapture=()=>{el.onpointermove=el.onlostpointercapture=null}
 }
 return <button className="cs-wheel" title={name+' · 拖动偏色，双击归零'} onPointerDown={start} onDoubleClick={()=>onChange([0,0,0])}>
  <span style={{left:50+48*x/scale+'%',top:50+48*y/scale+'%'}}/>
 </button>
}
export function Tonal({cfg,set}){
 const [which,choose]=useState('mid')
 const curve=cfg.curve||[0,0,0],vec=cfg[which]||[0,0,0]
 const names={lift:'阴影',mid:'中间调',gain:'高光'}
 return <>
  <h4>三向色轮</h4>
  <div className="cs-wheels">{Object.entries(names).map(([key,name])=>
   <div key={key} onPointerDown={()=>choose(key)}>
    <Wheel values={cfg[key]||[0,0,0]} name={name} onChange={rgb=>set({...cfg,[key]:rgb})}/>
    <button aria-pressed={which===key} onClick={()=>choose(key)}>{name}</button>
   </div>)}</div>
  {['红','绿','蓝'].map((name,i)=><Slider key={name+which} k={['red','green','blue'][i]} label={names[which]+' · '+name} value={vec[i]} update={v=>set({...cfg,[which]:vec.map((n,j)=>j===i?v:n)})}/>)}
  <h4>亮度曲线</h4>
  <svg viewBox="0 0 300 110" className="cs-curve" aria-label="亮度控制点">
   <path stroke="#34404a" d="M75 0V110M150 0V110M225 0V110M0 27.5H300M0 55H300M0 82.5H300M0 110L300 0"/>
   <path stroke="#c4f285" fill="none" strokeWidth="2" d={curvePath(curve)}/>
   {curve.map((v,i)=><circle key={i} cx={75*(i+1)} cy={110-(i+1)*27.5-v*.132} fill="#c4f285" r="4"/>)}
  </svg>
  {curve.map((v,i)=><Slider key={i} label={(i+1)*25+'% 点'} value={v} update={a=>set({...cfg,curve:curve.map((b,j)=>j===i?a:b)})}/>)}
 </>
}
export function Regions({cfg,set,n,skin,idx,pick,detect,track,detecting,go,low,high}){
 const group=skin?'skinRegions':'masks'
 const list=cfg[group]||[],mask=list[idx]
 const at=regionAt(mask,n)
 const keys=mask?.keys||[],on=keys.some(k=>k.frame===n)
 const prev=keys.filter(k=>k.frame>=low&&k.frame<n).at(-1),next=keys.find(k=>k.frame>n&&k.frame<=high)
 const update=m=>set({...cfg,[group]:list.map((b,i)=>i===idx?m:b)})
 const patch=fields=>update({...mask,...fields})
 const edit=(k,v)=>update(setGeometry(mask,n,{[k]:v}))
 const add=()=>{
  const item=skin?{...regionDefaults,rx:.1,ry:.18}:{...localDefaults,name:'蒙版 '+(list.length+1)}
  set({...cfg,[group]:list.concat(item)})
  pick(list.length)
 }
 const remove=()=>{set({...cfg,[group]:list.filter((m,i)=>i!==idx)});pick(Math.max(0,idx-1))}
 return <>
  {skin&&<>
   <h4>人物肤色保护</h4>
   <Slider label="保护强度" min={0} value={cfg.skin} update={skin=>set({...cfg,skin})}/>
   <p>保留肤色色相，允许调整明暗。白色显示识别范围，保护强度为零时不生效。</p>
   <div className="cs-row cs-wrap">
    <button className="cs-outline" disabled={!!detecting||list.length>=12} onClick={detect}><ScanFace size={15}/>{detecting==='find'?'正在检测':'在当前帧定位人脸'}</button>
    <button className="cs-outline" disabled={!!detecting} onClick={track}>{detecting==='track'?'正在跟随…':'跟随人脸'}</button>
   </div>
   <p>{list.length?'仅保护所设区域内的肤色。':'当前在全画面内筛选肤色。'}自动定位会添加一个保护区，需跟随人物时可补关键帧。</p>
   <p>跟随人脸会替换当前保护区，并在局部蒙版中生成「人脸跟随」柔光。采用稀疏采样，请复核转头和遮挡处。</p>
  </>}
  <h4>{skin?'肤色保护区':'局部蒙版'} · {list.length} / 12</h4>
  <div className="cs-row">
   {!!list.length&&<select aria-label="选择区域" value={idx} onChange={e=>pick(+e.target.value)}>
    {list.map((m,i)=><option key={i} value={i}>{m.name||((skin?'保护区 ':'蒙版 ')+(i+1))}</option>)}
   </select>}
   <button className="cs-outline" disabled={list.length>=12} onClick={add}><Plus size={14}/>{skin?'添加保护区':'添加蒙版'}</button>
   {mask&&<button title="删除此区域" aria-label="删除此区域" onClick={remove}><Trash2 size={15}/></button>}
  </div>
  {!mask&&!skin&&<p>在画面上添加局部调整区域后，拖动边缘控制点可改变大小和方向。</p>}
  {mask&&<>
   {!skin&&<div className="cs-row cs-wrap">
    {!mask.subject&&['ellipse','rect'].map((shape,i)=><button key={shape} aria-pressed={(mask.shape||'ellipse')===shape} onClick={()=>patch({shape})}>{i?'矩形':'椭圆'}</button>)}
    <label><input type="checkbox" checked={!!mask.invert} onChange={e=>patch({invert:e.target.checked})}/> 反选</label>
    <label><input type="checkbox" checked={mask.enabled!==false} onChange={e=>patch({enabled:e.target.checked})}/> 启用</label>
   </div>}
      {mask.subject?<p>智能主体 · {mask.subject.width} × {mask.subject.height} · {mask.subject.frames} 帧。实时选区使用轻量预览，写入时按保存分辨率读取。用关键帧调整不透明度。</p>:<p>拖动轮廓移动，右侧和下方调大小，上方旋转。设置关键帧后移动会自动记帧。</p>}
   <div className="cs-row">
    <button aria-label="上一个关键帧" disabled={!prev} onClick={()=>go(prev.frame)}><ChevronLeft size={15}/></button>
    <button aria-pressed={on} onClick={()=>update(on?removeKey(mask,n):setGeometry(mask,n,{},true))}><Diamond size={14} fill={on?'currentColor':'none'}/>{on?'移除关键帧':'添加关键帧'}</button>
    <button aria-label="下一个关键帧" disabled={!next} onClick={()=>go(next.frame)}><ChevronRight size={15}/></button>
    <small>{keys.length} 个点</small>
   </div>
   {!mask.subject&&<Slider label="羽化" value={at.feather} min={0} initial={35} update={feather=>patch({feather})}/>}
   {!skin&&<>
    <Slider label="默认不透明度" min={0} value={mask.opacity??100} initial={100} update={opacity=>patch({opacity})}/>
    {!!keys.length&&<>
     <Slider label="本帧不透明度" min={0} value={at.opacity??100} initial={mask.opacity??100} update={opacity=>edit('opacity',opacity)}/>
     <p>本帧值会写入关键帧。没有单独设值的帧点沿用默认值，帧点之间自动过渡。</p>
     {keys.some(k=>k.frame===n&&k.opacity!=null)&&<button onClick={()=>patch({keys:keys.map(k=>{
      if(k.frame!==n)return k
      const {opacity,...without}=k
      return without
     })})}>本帧沿用默认值</button>}
    </>}
   </>}
   {!mask.subject&&<details>
    <summary>位置与形状 · 媒体第 {n} 帧</summary>
    {['cx','cy','rx','ry','angle'].map((k,i)=><Slider key={k} label={['中心 X','中心 Y','水平半径','垂直半径','旋转角'][i]}
      min={i===4?-180:i<2?0:.001} max={i===4?180:i<2?1:2} step={i===4?1:.001} value={at[k]} initial={regionDefaults[k]} update={v=>edit(k,v)}/>)}
   </details>}
   {!skin&&<Basic key={idx} cfg={mask} set={update}/>}
  </>}
 </>
}

export function SubjectTools({picker,set,run,stop,waiting,reason,ready,refine}){
 const points=picker?.points||[]
 const count=points.filter(p=>p[2]==='fg').length
 if(!picker)return <div className="cs-row cs-wrap">
  <button disabled={!!reason||!ready} className="cs-outline" onClick={()=>set({kind:'fg',feather:3,points:[]})}>智能主体</button>
  {refine&&<button disabled={!ready} className="cs-outline" onClick={()=>set({kind:'fg',refine:true,feather:Math.min(30,refine.feather),points:[]})}>校正这一帧</button>}
  <small>{reason||(!refine&&'点选前景与背景，生成动态蒙版')}</small>
 </div>
 if(waiting)return <div className="cs-row">
  <p role="status">{picker.refine?'正在校正局部范围…':'本机正在分析整个镜头，长镜头请稍候…'}</p>
  <button className="cs-outline" onClick={stop}>停止等待</button>
 </div>
 return <>
  <h4>{picker.refine?'校正这一帧':'智能主体'}</h4>
  {picker.refine&&<p>重新标记当前主体。只更新本帧及前后各 12 帧，遇到镜头边界自动停止，保留原调色和关键帧。</p>}
  <p>在画面内点选主体内部，再用背景点排除相似区域。前景、背景各限 24 点。</p>
  <div className="cs-row cs-wrap">
   <button aria-pressed={picker.kind==='fg'} onClick={()=>set({...picker,kind:'fg'})}>＋ 前景 {count}</button>
   <button aria-pressed={picker.kind==='bg'} onClick={()=>set({...picker,kind:'bg'})}>− 背景 {points.length-count}</button>
   <button disabled={!points.length} onClick={()=>set({...picker,points:points.slice(0,-1)})}>撤销一点</button>
   <button disabled={!points.length} onClick={()=>set({...picker,points:[]})}>清空</button>
  </div>
  <Slider label="边缘羽化" value={picker.feather} min={0} max={30} initial={3} update={feather=>set({...picker,feather})}/>
  <div className="cs-row">
   <button className="cs-cta" disabled={!count||!ready||!!reason} onClick={run}>{picker.refine?'应用校正':'分割主体'}</button>
   <button onClick={()=>set(null)}>取消点选</button>
  </div>
 </>
}
