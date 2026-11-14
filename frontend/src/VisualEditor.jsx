import React,{useState,useEffect,useRef} from 'react';
import {Move,Plus,Trash2,Save,Play,Pause,RefreshCw,ShieldCheck,CheckCircle2} from 'lucide-react';
import {visibility,moveLabel} from './visual-labels.js';
import './visual-editor.css';

export default function VisualEditor({project,busy,api,act,job}){
 const [sid,setSid]=useState(project.scenes[0]?.id||''),[loaded,setLoaded]=useState(null),[labels,setLabels]=useState([]),[layout,setLayout]=useState(null),[selected,setSelected]=useState(0);
 const [dirty,setDirty]=useState(false),[error,setError]=useState(''),[layoutError,setLayoutError]=useState(''),[pending,setPending]=useState(false),[frame,setFrame]=useState(null),[frameJob,setFrameJob]=useState(''),[report,setReport]=useState(null),[time,setTime]=useState(0),[playing,setPlaying]=useState(false),[positioning,setPositioning]=useState(true);
 const stage=useRef(null),drag=useRef(null),generation=useRef(0),layoutSeq=useRef(0),live=useRef(true);
 const stale=loaded&&loaded.revision!==project.revision,locked=!!loaded?.locked;
 const disabled=!!busy||pending||locked||stale;
 const scene=project.scenes.find(s=>s.id===sid),duration=scene?scene.frames/project.fps:0;
 const label=labels[selected];
 const endpoint=(action,extra={})=>api(`/projects/${project.id}/visual/${action}`,{method:'POST',body:{scene_id:sid,expected_revision:loaded?.revision??project.revision,...extra}});
 const read=async()=>{
  const token=++generation.current;setPending(true);setError('');setFrame(null);setReport(null);setPlaying(false);setFrameJob('');
  try{const r=await api(`/projects/${project.id}/visual/layout`,{method:'POST',body:{scene_id:sid,expected_revision:project.revision}});
   if(live.current&&token===generation.current){setLoaded(r);setLabels(r.labels);setLayout(r);setSelected(0);setDirty(false);setLayoutError('');setTime(0)}
  }catch(e){if(live.current&&token===generation.current){setLoaded(null);setError(e.message)}}
  finally{if(live.current&&token===generation.current)setPending(false)};
 };
 useEffect(()=>{live.current=true;return()=>{live.current=false;generation.current++;layoutSeq.current++}},[]);
 useEffect(()=>{setLoaded(null);setLayout(null);setLabels([]);setDirty(false);if(sid)read()},[project.id,sid]);
 useEffect(()=>{if(!project.scenes.some(s=>s.id===sid))setSid(project.scenes[0]?.id||'')},[project.id,project.revision]);
 useEffect(()=>{if(loaded&&stale&&!dirty&&!pending)read()},[project.revision,dirty,pending]);
 // Never let a late raster response overwrite a newer drag/text change.
 useEffect(()=>{
  if(!loaded||stale)return;const token=++layoutSeq.current;
  const timer=setTimeout(()=>endpoint('layout',{labels}).then(r=>{if(live.current&&token===layoutSeq.current){setLayout(r);setLayoutError('')}}).catch(e=>{if(live.current&&token===layoutSeq.current)setLayoutError(e.message)}),180);
  return()=>{clearTimeout(timer);layoutSeq.current++};
 },[JSON.stringify(labels),loaded?.revision,sid]);
 useEffect(()=>{
  if(!playing)return;let raf;const begin=performance.now(),initial=time;
  const tick=now=>{const t=initial+(now-begin)/1000;if(t>=duration){setTime(duration);setPlaying(false);return}setTime(t);raf=requestAnimationFrame(tick)};
  raf=requestAnimationFrame(tick);return()=>cancelAnimationFrame(raf);
 },[playing,duration]);
 useEffect(()=>{
  if(!frameJob)return;let cancelled=false,timer;
  const poll=async()=>{try{const r=await api('/agent/call',{method:'POST',body:{name:'job_status',arguments:{job_id:frameJob}}});
   if(cancelled)return;
   if(r.status==='done'){const value=typeof r.result==='string'?JSON.parse(r.result):r.result;if(value.scene_id===sid&&value.revision===loaded?.revision)setFrame(value);setFrameJob('')}
   else if(['error','cancelled','interrupted'].includes(r.status)){setError(r.message);setFrameJob('')}
   else timer=setTimeout(poll,1000);
  }catch(e){if(!cancelled){setError(e.message);setFrameJob('')}}};poll();return()=>{cancelled=true;clearTimeout(timer)};
 },[frameJob,sid,loaded?.revision]);
 function change(next){setLabels(next);setDirty(true);setReport(null)}
 const patch=fields=>change(labels.map((l,i)=>i===selected?{...l,...fields}:l));
 const run=async fn=>{setPending(true);setError('');try{await fn()}catch(e){setError(e.message)}finally{if(live.current)setPending(false)}};
 const save=()=>run(async()=>{const r=await endpoint('save',{labels});setDirty(false);setLoaded(x=>({...x,revision:r.revision,protected:true}));await act(async()=>r,'标识已保存，Agent 会保留你的修改')});
 const loadFrame=()=>run(async()=>{const r=await endpoint('frame',{frame:Math.min(scene.frames-1,Math.floor(time*project.fps))});setFrameJob(r.job_id)});
 const unlock=()=>run(async()=>{const r=await endpoint('unlock');setLoaded(x=>({...x,revision:r.revision,protected:false}));await act(async()=>r,'已允许 Agent 修改这个镜头的标识')});
 const startDrag=(e,index)=>{
  if(disabled||!positioning)return;e.preventDefault();setSelected(index);e.currentTarget.setPointerCapture(e.pointerId);
  drag.current={index,x:e.clientX,y:e.clientY,label:{...labels[index]},rect:stage.current.getBoundingClientRect()};
 };
 const duringDrag=e=>{const d=drag.current;if(!d)return;const next=moveLabel(d.label,e.clientX-d.x,e.clientY-d.y,d.rect.width,d.rect.height);change(labels.map((l,i)=>i===d.index?next:l))};
 const offset=scene?project.scenes.slice(0,project.scenes.findIndex(s=>s.id===sid)).reduce((sum,s)=>sum+s.frames,0)/project.fps:0;
 const layoutCurrent=layout&&JSON.stringify(layout.labels)===JSON.stringify(labels);
 return <div className="visual-editor">
  <div className="visual-heading"><div><span className="eyebrow">画面编辑</span><h2>把文字，放到合适的位置。</h2><p>拖动标识，修改两行文字和样式。保存后直接进入当前剪辑工程。</p></div><span className="visual-chip"><Move size={15}/>原尺寸字形</span></div>
  <div className="visual-toolbar"><label>当前镜头<select aria-label="当前镜头" value={sid} disabled={dirty||pending||!!frameJob} onChange={e=>setSid(e.target.value)}>{project.scenes.map((s,i)=><option key={s.id} value={s.id}>{String(i+1).padStart(2,'0')} · {s.subtitle||project.assets.find(a=>a.id===s.asset_id)?.name||s.id}</option>)}</select></label><button className="button" disabled={!sid||pending} onClick={read}><RefreshCw size={15}/>{dirty?'放弃未保存修改':'重新载入'}</button></div>
  {error&&<p role="alert" className="visual-error">{error}</p>}
  {stale&&<p role="alert" className="visual-error">工程已被其他操作更新。你的草稿仍在，请重新载入最新版本后再保存。</p>}
  {loaded&&<div className="visual-workspace"><div className="visual-main">
   <div className="visual-stage" ref={stage} style={{aspectRatio:`${loaded.width}/${loaded.height}`}}>
    {frame?<img className="visual-background" alt="实际调色增稳画面" src={frame.url}/>:<div className="visual-empty"><Move size={25}/><strong>在真实画面上排版</strong><span>载入当前镜头的调色、增稳底片</span><button className="button" disabled={disabled||!!frameJob} onClick={loadFrame}>{frameJob?'正在准备画面…':'载入实际画面'}</button></div>}
    <div className="visual-safe"/>{positioning&&<div className="visual-guide"/>}
    {layout?.elements.map((el,i)=>{const current=labels[i],old=layout.labels[i];if(!current||!old)return null;
     const dx=(current.x-old.x)*loaded.width,dy=(current.y-old.y)*loaded.height;
     return <React.Fragment key={i}>{el.layers.map((layer,j)=>{const v=positioning?{opacity:1,reveal:1}:visibility(current,layer,time,duration,loaded.style);return <img key={j} className="visual-glyph" alt="" src={layer.image} draggable={false} style={{left:`${(layer.x+dx)/loaded.width*100}%`,top:`${(layer.y+dy)/loaded.height*100}%`,width:`${layer.width/loaded.width*100}%`,opacity:v.opacity,clipPath:`inset(0 ${100*(1-v.reveal)}% 0 0)`}}/>})}
     {positioning&&<button aria-label={`选择标识 ${i+1}`} className={'visual-hit '+(selected===i?'selected':'')} style={{left:`${(el.bounds[0]+dx)/loaded.width*100}%`,top:`${(el.bounds[1]+dy)/loaded.height*100}%`,width:`${(el.bounds[2]-el.bounds[0])/loaded.width*100}%`,height:`${(el.bounds[3]-el.bounds[1])/loaded.height*100}%`}} onPointerDown={e=>startDrag(e,i)} onPointerMove={duringDrag} onPointerUp={()=>drag.current=null} onPointerCancel={()=>drag.current=null} onKeyDown={e=>{if(disabled)return;const moves={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]},m=moves[e.key];if(m){e.preventDefault();const k=e.shiftKey?10:1;change(labels.map((l,n)=>n===i?moveLabel(l,m[0]*k,m[1]*k,loaded.width,loaded.height):l))}}}/>}</React.Fragment>})}
   </div>
   <div className="visual-playbar"><button className="button" disabled={!labels.length} onClick={()=>{setPositioning(false);if(time>=duration)setTime(0);setPlaying(!playing)}}>{playing?<Pause size={15}/>:<Play size={15}/>}动画预览</button><input aria-label="镜头内时间" type="range" min="0" max={duration} step={1/project.fps} value={time} onChange={e=>{setPlaying(false);setTime(+e.target.value);setPositioning(false)}}/><span>{time.toFixed(2)} / {duration.toFixed(2)} s</span><button className="button" onClick={()=>{setPlaying(false);setPositioning(true)}}>排版</button></div>
   <p className="visual-caption">{frame?`底片：镜头内第 ${frame.frame+1} 帧 · `:''}当前为标识排版预览；播放仅演示标识动画，底片保持静止。完整效果用片段预览核对。</p>
   <div className="visual-bottom"><button className="button" disabled={disabled||!!frameJob} onClick={loadFrame}>{frameJob?'准备中…':'更新此时刻底片'}</button><button className="button" disabled={disabled||dirty||!scene} onClick={()=>job('preview',{start:offset,seconds:Math.min(600,duration)})}>生成实际片段预览</button></div>
  </div><aside className="visual-inspector">
   <div className="visual-section-title"><strong>产品标识</strong><button aria-label="添加标识" disabled={disabled||labels.length>=8} onClick={()=>{change([...labels,{primary:'产品名称',secondary:'重点参数',x:.5,y:.12,size:1,animation:'fade'}]);setSelected(labels.length)}}><Plus size={18}/></button></div>
   <div className="visual-label-list">{labels.map((l,i)=><button key={i} className={selected===i?'active':''} onClick={()=>setSelected(i)}><span>{String(i+1).padStart(2,'0')}</span>{l.primary||'未填写'}</button>)}</div>
   {label&&<fieldset disabled={disabled}><label>产品 / 主标题<input value={label.primary} maxLength={80} onChange={e=>patch({primary:e.target.value})}/></label><label>参数 / 副标题<input value={label.secondary||''} maxLength={100} onChange={e=>patch({secondary:e.target.value})}/></label>
    <div className="visual-two"><label>水平位置 %<input type="number" step=".1" value={+(label.x*100).toFixed(2)} onChange={e=>patch({x:+e.target.value/100})}/></label><label>垂直位置 %<input type="number" step=".1" value={+(label.y*100).toFixed(2)} onChange={e=>patch({y:+e.target.value/100})}/></label></div>
    <label>字号比例 · {(label.size??1).toFixed(2)}<input type="range" min=".6" max="1.8" step=".05" value={label.size??1} onChange={e=>patch({size:+e.target.value})}/></label>
    <label>出现动画<select value={label.animation||'fade'} onChange={e=>patch({animation:e.target.value})}><option value="fade">柔和渐显</option><option value="reveal">横向揭示</option><option value="none">直接显示</option></select></label>
    <div className="visual-two"><label>开始 / 秒<input type="number" step=".0333" min="0" max={duration} value={label.start??0} onChange={e=>patch({start:+e.target.value})}/></label><label>结束 / 秒<input type="number" step=".0333" min="0" max={duration} value={label.end??duration} onChange={e=>patch({end:+e.target.value})}/></label></div>
    <label className="visual-checkbox"><input type="checkbox" checked={!!label.on_light} onChange={e=>{const next={...label,on_light:e.target.checked};delete next.primary_color;delete next.secondary_color;change(labels.map((l,i)=>i===selected?next:l))}}/>深色字，适合明亮背景</label>
    <label className="visual-checkbox"><input type="checkbox" checked={label.emphasis!==false} onChange={e=>patch({emphasis:e.target.checked})}/>强调副标题</label>
    <div className="visual-two"><label>主行颜色<input type="color" value={label.primary_color||loaded.style.colors[(label.on_light?'dark':'light')+'_primary']} onChange={e=>patch({primary_color:e.target.value})}/></label><label>副行颜色<input type="color" value={label.secondary_color||loaded.style.colors[(label.on_light?'dark':'light')+(label.emphasis===false?'_secondary':'_accent')]} onChange={e=>patch({secondary_color:e.target.value})}/></label></div>
    <button className="visual-delete" onClick={()=>{change(labels.filter((_,i)=>i!==selected));setSelected(Math.max(0,selected-1))}}><Trash2 size={14}/>删除标识</button></fieldset>}
   {!label&&<p>添加一个标识，或选择已有标识。</p>}
   {layoutError&&<p role="alert" className="visual-error">{layoutError}</p>}
   <div className="visual-save"><button className="button" disabled={disabled||!layoutCurrent||!!layoutError} onClick={()=>run(async()=>setReport(await endpoint('check',{labels})))}><CheckCircle2 size={15}/>检查标识</button><button className="button primary" disabled={disabled||!dirty||!layoutCurrent||!!layoutError} onClick={save}><Save size={15}/>保存修改</button></div>
   {report&&<div className="visual-report"><strong>{report.passed?'重复渲染与静止期检查通过':'发现标识渲染问题'}</strong><p>{report.labels.length} 组标识 · 原尺寸检查</p>{report.warnings.map((w,i)=><p key={i}>{w}</p>)}</div>}
   {loaded.protected&&<div className="visual-protection"><ShieldCheck size={17}/><div><strong>你的修改已保护</strong><p>Agent 会保留此镜头的标识。</p><button disabled={disabled||dirty} onClick={unlock}>允许 Agent 继续修改</button></div></div>}
  </aside></div>}
 </div>;
}
