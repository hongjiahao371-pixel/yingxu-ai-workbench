import React,{useEffect,useRef,useState} from 'react'
import {LiveGrade} from './ColorGpu.jsx'
import {clamp} from './layer-time.js'
import {dragGeometry,regionAt,scopePixels,setGeometry,chroma709,vectorDensity} from './color-utils.js'

const colors=[[253,112,120],[130,227,161],[111,174,253]]
function drawVector(ctx,pixels){
 const density=vectorDensity(pixels)
 const output=ctx.createImageData(256,256)
 for(let i=0;i<density.length;i++){
  if(density[i])output.data.set([218,249,228,Math.min(255,120*Math.sqrt(density[i]))],4*i)
 }
 ctx.putImageData(output,0,0)
 ctx.lineWidth=1.6;ctx.strokeStyle='#597180a8'
 ctx.beginPath()
 ctx.moveTo(128,0);ctx.lineTo(128,256);ctx.moveTo(0,128);ctx.lineTo(256,128)
 for(const r of [64,126]){ctx.moveTo(128+r,128);ctx.arc(128,128,r,0,Math.PI*2)}
 ctx.stroke()
 for(const [r,g,b] of [[1,0,0],[0,1,0],[0,0,1],[0,1,1],[1,0,1],[1,1,0]]){
  const [x,y]=chroma709(191*r,191*g,191*b)
  ctx.strokeStyle='rgb('+[r,g,b].map(a=>70+180*a)+')'
  ctx.lineWidth=3;ctx.strokeRect(x-5,y-5,10,10)
 }
}
export function Scope({src,sample}){
 const scope=useRef(),vector=useRef()
 const [parade,show]=useState(false),[stats,measure]=useState()
 useEffect(()=>{
  const ctx=scope.current.getContext('2d')
  const vec=vector.current.getContext('2d')
  const im=new Image()
  function paint({pixels,w,h}){
   ctx.canvas.width=parade?3*w:w
   drawVector(vec,pixels)
   const {raster,size,luma,black,white}=scopePixels(pixels,w,h,parade)
   const out=ctx.createImageData(size,256)
   for(let i=0;i<raster.length;i++){
    if(!raster[i])continue
    const color=parade?colors[Math.floor(i%size/w)]:[190,246,218]
    out.data.set([...color,Math.min(255,Math.round(86*Math.sqrt(raster[i])))],4*i)
   }
   ctx.putImageData(out,0,0)
   measure({mean:luma.toFixed(1),black:(black*100/(w*h)).toFixed(2),white:(white*100/(w*h)).toFixed(2)})
  }
  im.onload=()=>{
   const off=document.createElement('canvas'),w=off.width=parade?260:720,h=off.height=240
   const sample=off.getContext('2d',{willReadFrequently:true})
   sample.drawImage(im,0,0,w,h)
   const pixels=sample.getImageData(0,0,w,h).data
   paint({pixels,w,h})
  }
  if(sample)paint(sample)
  else if(src)im.src=src
  else {ctx.clearRect(0,0,ctx.canvas.width,256);vec.clearRect(0,0,256,256);measure(null)}
  return ()=>{im.onload=null}
 },[src,parade,sample])
 return <section className="cs-scopes">
  <div className="cs-row">
   <button aria-pressed={!parade} onClick={()=>show(false)}>亮度波形</button>
   <button aria-pressed={parade} onClick={()=>show(true)}>RGB 分量</button>
   {stats&&<span className="cs-stats" title="调色后缩略帧近似值，统计 0 与 255 处的亮度像素比例">调色后 · 平均亮度 {stats.mean}　黑端 {stats.black}%　白端 {stats.white}%</span>}
  </div>
  <div className="cs-plots"><div className="cs-plot">
   {[255,192,128,64,0].map(v=><span key={v} style={{top:(1-v/255)*100+'%'}}>{v}</span>)}
   <canvas aria-label={parade?'RGB 分量示波器':'亮度波形示波器'} ref={scope} width={parade?780:720} height="256"/>
   {parade&&['R','G','B'].map((c,i)=><b key={c} style={{left:100*i/3+'%',color:'rgb('+colors[i]+')'}}>{c}</b>)}
  </div>
  <canvas className="cs-vector" aria-label="色度矢量示波器" title="色度矢量示波 · 横轴 Cb，纵轴 Cr，彩框为 75% 色条目标" ref={vector} width="256" height="256"/>
  </div>
 </section>
}
function capture(e,move){
 e.preventDefault()
 const el=e.currentTarget
 el.setPointerCapture(e.pointerId)
 el.onpointermove=move
 el.onlostpointercapture=()=>{el.onpointermove=el.onlostpointercapture=null}
}
function RegionOverlay({mask,n,change,ratio}){
 const g=regionAt(mask,n),svg=useRef()
 const width=1600,height=1600/ratio
 const x=g.cx*width,y=g.cy*height,rx=g.rx*width,ry=g.ry*height
 function drag(e,mode){
  if(e.button!==0)return
  const r=svg.current.getBoundingClientRect(),a=e.clientX,b=e.clientY
  capture(e,v=>change(setGeometry(mask,n,dragGeometry(g,mode,v.clientX-a,v.clientY-b,r.width,r.height))))
 }
 const shape=(size,p)=>mask.shape==='rect'
  ?<rect {...p} x={-rx*size} y={-ry*size} width={2*rx*size} height={2*ry*size}/>
  :<ellipse {...p} rx={rx*size} ry={ry*size}/>
 return <svg className="cs-region" ref={svg} viewBox={'0 0 '+width+' '+height} preserveAspectRatio="none">
  <g transform={'translate('+x+' '+y+') rotate('+g.angle+')'}>
   {shape(1,{className:'cs-move',onPointerDown:e=>drag(e,'move')})}
   {g.feather>0&&shape(1-g.feather/100,{className:'cs-feather'})}
   <path d="M-16 0H16 M0 -16V16" className="cs-center"/>
   {[[rx,0,'width','ew-resize','调整宽度'],[0,ry,'height','ns-resize','调整高度'],[0,-ry,'rotate','grab','旋转']].map(([cx,cy,mode,cursor,name])=>
    <circle key={mode} cx={cx} cy={cy} r={12} style={{cursor}} onPointerDown={e=>drag(e,mode)}><title>{name}</title></circle>
   )}
  </g>
 </svg>
}
export function Monitor({images,mode,mask,n,change,loading,ratio,live,picker}){
 const [wipe,set]=useState(46)
 function drag(e){
  const box=e.currentTarget.parentNode.getBoundingClientRect()
  capture(e,v=>set(clamp(100*(v.clientX-box.left)/box.width,0,100)))
 }
 return <div className="cs-stage">
  <div className="cs-picture" style={{'--ratio':ratio,'--wipe':wipe+'%'}}>
   {live?<LiveGrade {...live} {...{n,mode,wipe}}/>:images&&<img draggable="false" src={mode==='subject'?images.subjectMatte:mode==='matte'?images.matte:mode==='before'?images.before:images.after} alt="当前调色帧"/>}
   {(live||images)&&<>
    {mode==='wipe'&&<>
     {!live&&<img draggable="false" className="cs-left" src={images.before} alt="调整前的画面"/>}
     <span className="cs-badge">底片</span><span className="cs-badge cs-right">调色后</span>
     <button className="cs-divider" aria-label="拖动对比分界线" role="slider" aria-valuenow={Math.round(wipe)} aria-valuemin="0" aria-valuemax="100" onPointerDown={drag}
      onKeyDown={e=>{if(e.key==='ArrowRight'||e.key==='ArrowLeft'){e.stopPropagation();e.preventDefault();set(clamp(wipe+(e.key==='ArrowRight'?2:-2),0,100))}}}><i>‹ ›</i></button>
    </>}
    {!picker&&mask&&!mask.subject&&mode!=='before'&&<RegionOverlay {...{mask,n,change,ratio}}/>}
    {picker&&<div className="cs-points" onPointerDown={e=>{
     if(e.button!==0||loading)return
     const r=e.currentTarget.getBoundingClientRect()
     picker.add((e.clientX-r.left)/r.width,(e.clientY-r.top)/r.height)
    }}>
     {picker.points.map(([x,y,kind],i)=><b key={i} data-kind={kind} style={{left:x*100+'%',top:y*100+'%'}}>{kind==='fg'?'+':'−'}</b>)}
    </div>}
   </>}
  </div>
  {loading&&<div className="cs-refresh">{live?'正在载入底片与蒙版…':'更新预览…'}</div>}
 </div>
}
