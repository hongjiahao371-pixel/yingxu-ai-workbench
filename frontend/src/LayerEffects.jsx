import React,{useState} from 'react'
import {activeAt,clamp,motionAt} from './layer-time.js'

const fonts={
 bold:['思源粗体','"Source Han Sans CN", "Microsoft YaHei", sans-serif',700],
 heavy:['思源特粗','"Source Han Sans CN", "Microsoft YaHei", sans-serif',900],
 number:['数字','Arial, "Microsoft YaHei", sans-serif',700],
 yahei:['雅黑粗体','"Microsoft YaHei", sans-serif',700]
}
function text(x,y,name,size,color){
 return {kind:'text',x,y,name,size,text:name,color,font:'bold',align:'left'}
}
function rect(x,y,w,h){
 return {kind:'rect',name:'底色',x,y,w,h,color:'#F4FAF9',radius:42,opacity:.97}
}
export function newPanel(doc,id,start,end){
 const w=Math.min(doc.width*.44,doc.height*1.5)
 return {id,start,end,name:'信息卡片',kind:'overlay',source:'',x:doc.width/2,y:doc.height/2,
  w:Math.max(4,w),h:Math.max(4,w*.4),z:30,panel:{width:1000,height:400,parts:[
   rect(0,0,1000,400),text(72,130,'信息标题',100,'#0C2730'),text(78,274,'补充说明',65,'#17665E')
  ]},keyframes:[]}
}
export const PanelArt=React.memo(function PanelArt({panel}){
 return <svg className="ls-panel-art" width="100%" height="100%" viewBox={'0 0 '+panel.width+' '+panel.height} preserveAspectRatio="none">
  {panel.parts.map((v,j)=>{
   const {kind,x,y,color,w,h}=v
   if(kind==='text'){
    const [,family,weight]=fonts[v.font]
    return <text key={j} x={x} y={y} fill={color} fontFamily={family} fontWeight={weight} fontSize={v.size}
     textAnchor={v.align==='left'?'start':'end'} dominantBaseline="central">{v.text}</text>
   }
   if(kind==='rect')return <rect key={j} x={x} y={y} width={w} height={h} rx={Math.min(w/2,h/2,v.radius)}
     fill={color} fillOpacity={v.opacity} style={v.shadow?{filter:'drop-shadow(0 30px 25px #0a131f73)'}:undefined}/>
   return <g key={j} transform={'translate('+x+' '+y+') scale('+w/100+' '+h/100+')'}>
    <circle cx="50" cy="50" r="50" fill={color}/><circle cx="50" cy="50" r="27" fill="none" stroke="#fff" strokeWidth="6"/>
    <path d="M50 29L50 51L64 59" stroke="#fff" fill="none" strokeWidth="6"/>
   </g>
  })}
 </svg>
})

export function PanelEditor({i,save,patch,locked,Property}){
 const {panel}=i,{parts}=panel
 const [index,select]=useState(Math.max(0,parts.findIndex(p=>p.kind==='text')))
 const j=Math.min(index,parts.length-1),part=parts[j]
 const withParts=parts=>({panel:{...panel,parts}})
 const change=fields=>withParts(parts.map((p,k)=>k===j?{...p,...fields}:p))
 const field=(k,label,min=0,max=1,type='number',step=1)=><Property key={j+'-'+k} i={part} {...{k,label,min,max,type,step}}
    patch={(p,fields)=>p?patch(i,change(fields)):patch(null)} save={(_,fields)=>save(i,change(fields))} disabled={locked}/>
 function add(asText){
  const node=asText?text(60,Math.round(panel.height/2),'新文字',84,'#116055'):rect(20,20,panel.width-40,panel.height-40)
  if(!asText){node.w=Math.max(1,node.w);node.h=Math.max(1,node.h)}
  const list=asText?[...parts,node]:[node,...parts]
  save(i,withParts(list));select(asText?list.length-1:0)
 }
 function step(delta){
  const list=parts.slice()
  list.splice(j,1);list.splice(j+delta,0,part)
  save(i,withParts(list));select(j+delta)
 }
 return <div className="ls-tracker ls-fx">
  <div className="ls-row"><strong className="ls-flex">卡片组件 · {parts.length}</strong>
   <button className="ls-line" disabled={locked||parts.length>=48} onClick={()=>add(true)}>＋文字</button>
   <button className="ls-line" disabled={locked||parts.length>=48} onClick={()=>add(false)}>＋底色</button></div>
  <select aria-label="选择卡片组件" value={j} onChange={e=>select(+e.target.value)}>
   {parts.map((p,n)=><option key={n} value={n}>{n+1} · {p.name}{p.kind==='text'?' / '+p.text:''}</option>)}
  </select>
  {part.kind==='text'?<>
   {field('text','组件文字',0,1,'text')}
   <div className="ls-cols">{field('size','组件字号',6,512)}{field('color','文字颜色',0,1,'color')}</div>
   <div className="ls-cols">
    <select aria-label="组件字体" disabled={locked} value={part.font} onChange={e=>save(i,change({font:e.target.value}))}>
     {Object.entries(fonts).map(([k,v])=><option key={k} value={k}>{v[0]}</option>)}
    </select>
    <select aria-label="文字对齐" disabled={locked} value={part.align} onChange={e=>save(i,change({align:e.target.value}))}>
     <option value="left">左对齐</option><option value="right">右对齐</option>
    </select>
   </div>
  </>:<>
   <div className="ls-cols">{field('w','组件宽度',1,4096)}{field('h','组件高度',1,4096)}</div>
   <div className="ls-cols">{field('color','组件颜色',0,1,'color')}{part.kind==='rect'&&field('radius','圆角',0,2048)}</div>
   {part.kind==='rect'&&<div className="ls-cols">
    {field('opacity','底色透明度系数',0,1,'number',.01)}
    <button className="ls-line" disabled={locked} aria-pressed={!!part.shadow} onClick={()=>save(i,change({shadow:!part.shadow}))}>{part.shadow?'关闭阴影':'打开阴影'}</button>
   </div>}
  </>}
  <div className="ls-cols">{field('x','组件 X',-4096,4096)}{field('y','组件 Y',-4096,4096)}</div>
  <div className="ls-row ls-wrap">
   <button className="ls-line" onClick={()=>step(1)} disabled={locked||j===parts.length-1}>上移一层</button>
   <button className="ls-line" onClick={()=>step(-1)} disabled={locked||j===0}>下移一层</button>
   <button className="ls-line" disabled={locked||parts.length===1} onClick={()=>save(i,withParts(parts.filter((_,n)=>n!==j)))}>移除组件</button>
  </div>
  <p>卡片内部画布 {panel.width} × {panel.height}，超出边缘会裁切。</p>
 </div>
}

const easing={linear:'线性',out:'减速',smooth:'平滑',hold:'保持'}
export function MotionEditor({doc,i,frame,locked,playing,patch,save,seek,Property}){
 const keys=i.keyframes||[],t=frame-i.start,active=activeAt(i,frame)
 const single=keys.find(k=>k[0]===t),disabled=locked||playing||!active
 const existing=keys.filter(k=>k[0]>=0&&k[0]<i.end-i.start)
 const before=existing.filter(k=>k[0]<t).at(-1),after=existing.find(k=>k[0]>t)
 const add=()=>{
   const easing=keys.filter(k=>k[0]<t).at(-1)?.[6]||'linear'
   save(i,{keyframes:[...keys,[t,...motionAt(keys,t),easing]].sort((a,b)=>a[0]-b[0])})
 }
 const replace=fields=>({keyframes:keys.map(k=>k[0]===t?Object.assign([...k],fields):k)})
 const field=(k,label,min,max,step=.01)=><Property i={single} key={t+'-'+k} k={k} {...{label,min,max,step,disabled}}
   patch={(p,f)=>p?patch(i,replace(f)):patch(null)} save={(_,f)=>save(i,replace(f))}/>
 return <div className="ls-tracker ls-fx">
  <div className="ls-row"><strong className="ls-flex">关键帧 · {existing.length}</strong>
   <button className="ls-line" title="前一关键帧" disabled={!before} onClick={()=>seek(i.start+before[0])}>‹</button>
   <button className="ls-line" disabled={disabled||(!single&&keys.length>=512)}
    onClick={()=>single?save(i,{keyframes:keys.filter(k=>k[0]!==t)}):add()}>{single?'移除此帧':'＋此帧'}</button>
   <button className="ls-line" title="后一关键帧" disabled={!after} onClick={()=>seek(i.start+after[0])}>›</button>
  </div>
  {single&&active?<><div className="ls-cols">
    {field(1,'横向偏移',-doc.width,doc.width,1)}{field(2,'纵向偏移',-doc.height,doc.height,1)}
    {field(3,'缩放倍数',.01,4)}{field(4,'旋转增量',-720,720,.1)}
    {field(5,'不透明度倍数',0,1)}
    <label><span>到下一帧</span><select aria-label="插值方式" value={single[6]} disabled={disabled} onChange={e=>save(i,replace({6:e.target.value}))}>
     {Object.entries(easing).map(([k,v])=><option key={k} value={k}>{v}</option>)}
    </select></label>
   </div></>:<p>{active?'在当前帧添加位置、缩放、旋转与透明度变化。':'请定位到片段内编辑。'}</p>}
  {keys.length>0&&<div className="ls-row">
   <select aria-label="定位关键帧" value={single&&active?t:''} onChange={e=>{if(e.target.value!=='')seek(i.start+Number(e.target.value))}}>
    <option value="">选择关键帧</option>
    {existing.map(k=><option key={k[0]} value={k[0]}>第 {k[0]+1} 帧 · {easing[k[6]]}</option>)}
   </select>
   <button className="ls-line" disabled={locked} onClick={()=>save(i,{keyframes:[]})}>清除动画</button>
  </div>}
  {keys.length>existing.length&&<p>区间外保留了 {keys.length-existing.length} 个关键帧用于剪点插值。</p>}
 </div>
}