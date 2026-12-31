import React,{useEffect,useLayoutEffect,useMemo,useRef,useState} from 'react'
import {createPortal} from 'react-dom'
import {ChevronLeft,ChevronRight,CopyCheck,Palette,Pause,Play,RotateCcw,X} from 'lucide-react'
import {activeAt,clamp,clock} from './layer-time.js'
import {mediaFrame,regionDefaults,localDefaults} from './color-utils.js'
import {Basic,Tonal,Regions,SubjectTools} from './ColorControls.jsx'
import {Monitor,Scope} from './ColorScopes.jsx'
import './color-studio.css'
import './color-live.css'

const sections={base:'基础',tone:'色轮与曲线',skin:'肤色',masks:'局部蒙版',match:'跨镜匹配'}
const modes={after:'调色后',wipe:'划像对比',before:'底片',matte:'肤色选区'}
const empty={}
const toggle=(list,id)=>list.includes(id)?list.filter(k=>id!==k):[...list,id]

function Match({action,request,shots,title,save,blocked,dirty}){
 const [targets,pick]=useState([]),[filter,find]=useState(''),[mode,setMode]=useState('auto')
 const [state,output]=useState(null),[approved,approve]=useState([])
 const [error,fail]=useState(''),[waiting,wait]=useState(false)
 const pending=useRef()
 const valid=state?.request===request&&mode===state?.mode
 const shown=shots.filter(s=>s.id!==request.id&&title(s).toLowerCase().includes(filter.toLowerCase()))
 useEffect(()=>()=>pending.current?.abort(),[request])
 async function run(){
  pending.current?.abort()
  const ctrl=pending.current=new AbortController()
  wait(true);fail('');output(null)
  try{
   const r=await action('colorMatch',{...request,mode,targets},ctrl.signal)
   if(ctrl.signal.aborted)return
   if(r.version!==request.version)throw Error('参考帧已变化，请重新匹配。')
   output({...r,mode,request})
   approve(r.results.filter(v=>v.accepted).map(v=>v.id))
  }catch(e){if(!ctrl.signal.aborted)fail(e.message)}
  finally{if(ctrl===pending.current)wait(false)}
 }
 return <>
  <h4>参考当前调色帧</h4>
  <p>每个目标取前、中、后三帧分析。写入会替换目标镜头已有调色和局部蒙版，保留其原有剪辑与合成。</p>
  <select aria-label="匹配方式" value={mode} disabled={waiting} onChange={e=>setMode(e.target.value)}>
   <option value="auto">自动选择参照区域</option><option value="skin">人物肤色</option><option value="neutral">中性色 · 产品或室内</option>
  </select>
  {!valid&&!waiting&&<>
   <input type="search" aria-label="筛选目标镜头" placeholder="按序号、名称或时间码搜索" value={filter} onChange={e=>find(e.target.value)}/>
   <div className="cs-row">
    <button onClick={()=>pick(shown.filter(s=>!s.locked).slice(0,24).map(s=>s.id))}>选筛选结果前 24 镜</button>
    <button disabled={!targets.length} onClick={()=>pick([])}>清空</button>
    <small>{targets.length} / 24</small>
   </div>
   <div className="cs-targets">{shown.map(s=><label key={s.id} title={title(s)}>
    <input type="checkbox" checked={targets.includes(s.id)} disabled={s.locked||targets.length===24&&!targets.includes(s.id)} onChange={()=>pick(toggle(targets,s.id))}/>
    <span>{title(s)}</span>
   </label>)}
    {!shown.length&&<p>没有可显示的镜头。</p>}
   </div>
   <button className="cs-cta" disabled={!targets.length||blocked} onClick={run}>预览匹配 · {targets.length} 镜</button>
  </>}
  {waiting&&<div className="cs-row"><p>正在分析 {targets.length} 个镜头…</p><button onClick={()=>pending.current?.abort()}>停止等待</button></div>}
  {error&&<p className="cs-error" role="alert">{error}</p>}
  {valid&&<>
   <div className="cs-row"><strong>底片 / 匹配后</strong><button className="cs-outline" onClick={()=>output(null)}>重选目标</button></div>
   {state.results.map(r=><div className="cs-result" key={r.id}>
    <label>
     <input type="checkbox" disabled={!r.accepted} checked={approved.includes(r.id)} onChange={()=>approve(toggle(approved,r.id))}/>
     <span>{title(shots.find(i=>i.id===r.id))}</span>
    </label>
    <div><img src={r.before} alt="匹配前"/><img src={r.after} alt="匹配后"/></div>
    <small>{r.accepted?'可写入':'已跳过'} · {Math.round(r.score*100)}%　{r.reason}</small>
   </div>)}
   <div className="cs-pick-actions">
    <p>{dirty?'参考镜头也有未保存的调整，请单独写入或放弃后再应用匹配。':'仅写入已勾选的目标镜头。结果可从时间线撤销。'}</p>
    <button className="cs-cta" disabled={dirty||blocked||!approved.length} onClick={()=>{
     if(window.confirm('将替换 '+approved.length+' 个镜头的调色和蒙版，确定继续？'))
      save(state.results.filter(r=>r.accepted&&approved.includes(r.id)).map(({id,cfg})=>({id,cfg})))
    }}>写入匹配 · {approved.length} 镜</button>
   </div>
  </>}
 </>
}

export default function ColorStudio({doc,data,frame,action,seek,busy,close}){
 const videos=useMemo(()=>doc.items.filter(i=>i.kind==='video').sort((a,b)=>a.start-b.start),[doc])
 const current=videos.find(i=>activeAt(i,frame))||videos.find(i=>i.start>=frame)||videos.at(-1)
 const dialog=useRef(),[version]=useState(doc.version),stale=version!==doc.version
 const [stamp,locate]=useState({shot:current,at:clamp(frame,current.start,current.end-1)})
 const {shot,at}=stamp,idx=videos.findIndex(i=>i.id===shot.id)
 const n=mediaFrame(shot,at),low=shot.offset||0,high=low+shot.end-shot.start-1
 // The status poll refreshes origins on a timer. Preserve the same source
 // snapshot at this revision so it cannot interrupt preview or batch matching.
 const saved=useMemo(()=>data.origins?.[shot.source]?.color||empty,[shot.source,version])
 const [draft,edit]=useState(null),cfg=draft??saved
 const dirty=!!draft&&JSON.stringify(draft)!==JSON.stringify(saved)
 const [tab,select]=useState('base'),[mode,show]=useState('wipe'),[region,pick]=useState(0)
 const [photo,setPhoto]=useState(null),[error,fail]=useState(''),[saving,write]=useState(false)
 const [detecting,checking]=useState(false),[notice,note]=useState('')
 const [live,setLive]=useState(false),[quality,qualitySet]=useState('proxy')
 const [playing,play]=useState(false),[device,monitor]=useState(null),[sample,meter]=useState(null)
 const [gpuError,fallback]=useState(''),[picker,points]=useState(null),pending=useRef(null)
 const waiting=detecting==='subject'
 const request=useMemo(()=>({id:shot.id,version,frame:at,cfg}),[version,at,cfg,shot.id])
 const refAction=useRef(action),reqRef=useRef(request)
 refAction.current=action;reqRef.current=request
 const group=tab==='skin'?'skinRegions':tab==='masks'?'masks':null
 const mask=group?cfg[group]?.[region]:null
 const subjectIndex=mask?.subject?region:-1
 const view=mode==='subject'&&subjectIndex===-1?'after':mode
 const ready=live?device?.ready:photo?.request===request&&photo?.index===subjectIndex
 const img=photo?.request.id===shot.id&&(view!=='subject'||ready)?photo:null
 const lock=stale||busy||saving||waiting
 const ratio=(live&&device?device.width/device.height:img?.ratio)||doc.width/doc.height
 const subjectCount=(cfg.masks||[]).filter(m=>m.subject).length
 const blockedSubject=shot.locked?'镜头已锁定':shot.end-shot.start>900?'请选择不超过 900 帧的镜头':''
 const reason=blockedSubject||(picker?.refine?'':subjectCount>=3?'最多 3 个主体':cfg.masks?.length>=12?'蒙版已满':'')
 const liveProps=live&&!stale?{
  id:shot.id,version,quality,low,high,action,cfg,subjectIndex,playing,
  onStatus:monitor,onSample:meter,onFrame:i=>locate({shot,at:shot.start+i-low}),
  onError:message=>{fallback(message+'，已切回单帧预览。');play(false);setLive(false)}
 }:null
 function switchLive(on=live){
  play(false);monitor(null);meter(null);fail('');fallback('');setLive(on)
 }
 function addPoint(x,y){
  if(!picker||waiting||!ready)return
  if(picker.points.filter(p=>p[2]===picker.kind).length>=24){note('此类标记点已满。');return}
  points({...picker,points:[...picker.points,[clamp(x,0,1),clamp(y,0,1),picker.kind]]})
  note('')
 }
 useEffect(()=>()=>pending.current?.abort(),[shot.id,version])
 async function segment(){
  if(lock||!picker||!ready||reason)return
  const ctrl=pending.current=new AbortController()
  checking('subject');note('')
  const xy=kind=>picker.points.filter(p=>p[2]===kind).map(([x,y])=>[x,y])
  try{
   const res=await action('colorSegment',{id:shot.id,version,frame:at,points:xy('fg'),negative:xy('bg'),feather:picker.feather,...(picker.refine?{refine:mask.subject}:{})},ctrl.signal)
   if(ctrl.signal.aborted)return
   if(reqRef.current!==request||res.version!==version||res.frame!==at||!res.subject)throw Error('镜头或参数已变化，请重新点选。')
   const list=cfg.masks||[]
   if(picker.refine){
    change({...mask,subject:res.subject})
   }else{
    edit({...cfg,masks:[...list,{...localDefaults,subject:res.subject,name:'主体 '+(subjectCount+1)}]})
    pick(list.length)
   }
   points(null);show('subject')
   const weak=res.uncertain||[]
   note(weak.length?'有 '+weak.length+' 帧置信度偏低，请从 '+clock(weak[0],doc.fps)+' 起检查遮挡与边缘。':picker.refine?'已局部校正。调色和关键帧已保留，请复核前后过渡。':'已生成动态蒙版。请核对主体边缘，再切到调色后调整下方参数。')
  }catch(e){if(!ctrl.signal.aborted)note(e.message)}
  finally{if(pending.current===ctrl)checking(false)}
 }
 const title=s=>s?[String(videos.indexOf(s)+1).padStart(3,'0'),clock(s.start,doc.fps),s.name||doc.media[s.source]?.name||s.id,s.locked?'锁定':'',data.origins?.[s.source]?.color?'已调色':''].filter(Boolean).join(' · '):''
 const dirtyOK=()=>!dirty||window.confirm('当前镜头还有未写入的调色，放弃这些调整？')
 function cancel(){
  if(!saving&&dirtyOK())close()
 }
 function go(next){
  if(!next||next.id===shot.id||!dirtyOK())return
  const t=Math.floor((next.start+next.end-1)/2)
  switchLive();points(null);show('after')
  locate({shot:next,at:t});edit(null);pick(0);seek(t);note('')
 }
 const move=t=>{if(waiting||picker)return;play(false);locate({shot,at:clamp(t,shot.start,shot.end-1)});note('')}
 const change=m=>edit({...cfg,[group]:cfg[group].map((v,i)=>i===region?m:v)})
 useLayoutEffect(()=>{
  const el=dialog.current,old=document.body.style.overflow
  document.body.style.overflow='hidden'
  el.showModal()
  return()=>{el.close();document.body.style.overflow=old}
 },[])
 useEffect(()=>{
  if(stale||live)return
  const ctrl=new AbortController()
  fail('')
  const timer=setTimeout(async()=>{
   try{
    const r=await refAction.current('colorPreview',subjectIndex>=0?{...request,subjectIndex}:request,ctrl.signal)
    if(ctrl.signal.aborted)return
    if(r.version!==version||r.frame!==at)throw Error('预览与播放头不一致，请重试。')
    if(subjectIndex>=0&&!r.subjectMatte)throw Error('主体蒙版读取失败，请检查工程资源。')
    const pic=new Image();pic.src=r.after;await pic.decode()
    if(!ctrl.signal.aborted)setPhoto({...r,request,index:subjectIndex,ratio:pic.naturalWidth/pic.naturalHeight})
   }catch(e){if(!ctrl.signal.aborted)fail(e.message)}
  },115)
  return()=>{clearTimeout(timer);ctrl.abort()}
 },[request,stale,live,subjectIndex])
 async function detect(){
  play(false);checking('find');note('')
  try{
   const r=await action('colorPreview',{...request,detect:true})
   if(reqRef.current!==request)return
   if(!r.face){note('当前帧未找到可靠人脸，可以手动添加保护区。');return}
   const areas=cfg.skinRegions||[]
   const {cx,cy,rx,ry}=r.face
   edit({...cfg,skin:cfg.skin||70,skinRegions:[...areas,{...regionDefaults,cx,cy,rx,ry}]})
   pick(areas.length);show('matte');note('已加入保护区，请核对位置。')
  }catch(e){note(e.message)}
  finally{checking(false)}
 }
 async function track(){
  const remaining=(cfg.masks||[]).filter(m=>m.name!=='人脸跟随')
  if(remaining.length>=12){note('蒙版数量已满，请先移除一个局部蒙版。');return}
  play(false);checking('track');note('')
  try{
   const r=await action('colorTrack',{id:shot.id,version,frame:at})
   if(reqRef.current!==request){note('参数或帧位已变化，请重新跟随。');return}
   if(!r.region||!r.mask){note('未找到稳定人脸，请尝试另一帧。');return}
   edit({...cfg,skin:cfg.skin||70,skinRegions:[r.region],masks:[...remaining,{...r.mask,name:'人脸跟随'}]})
   pick(0);show('matte');note('采样 '+r.samples+' 帧，检测到 '+r.detected+' 帧。请复核肤色保护区和局部蒙版。')
  }catch(e){note(e.message)}
  finally{checking(false)}
 }
 async function save(colors){
  if(lock)return
  play(false);write(true);fail('')
  try{
   const result=await action('rebuild',{version,id:colors[0].id,colors})
   if(!result)throw Error('工程正在更新，请稍后重试。')
   seek(at);close()
  }catch(e){fail(e.message);write(false)}
 }
 function key(e){
  if(e.target.closest('input,select,textarea,[role=slider]'))return
  if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();move(at+(e.key==='ArrowLeft'?-1:1))}
 }
 return createPortal(<dialog className="cs54" aria-label="调色台" ref={dialog} onCancel={e=>{e.preventDefault();cancel()}} onKeyDown={key}>
  <div className="cs-shell">
   <div className="cs-head cs-row">
    <Palette size={19}/><h2>调色台</h2>
    <button aria-label="上一镜" disabled={idx<=0||lock} onClick={()=>go(videos[idx-1])}><ChevronLeft size={16}/></button>
    <select aria-label="当前调色镜头" disabled={lock} value={shot.id} onChange={e=>go(videos.find(s=>s.id===e.target.value))}>
     {videos.map(s=><option key={s.id} value={s.id}>{title(s)}</option>)}
    </select>
    <button aria-label="下一镜" disabled={idx>=videos.length-1||lock} onClick={()=>go(videos[idx+1])}><ChevronRight size={16}/></button>
    <span className="cs-flex"/>
    <small title="实时模式使用浏览器解码与显示，浮点计算，不代表显示器位深">SDR / BT.709</small>
    <button aria-label="GPU 实时调色" className="cs-outline" aria-pressed={live} disabled={lock||!!picker} onClick={()=>switchLive(!live)}>GPU 实时调色</button>
    <select className="cs-quality" aria-label="实时分辨率" disabled={lock||!!picker} value={quality} onChange={e=>{qualitySet(e.target.value);switchLive(true)}}>
     <option value="proxy">720p 预览</option><option value="raw">原分辨率</option>
    </select>
    <button title="关闭调色台" aria-label="关闭调色台" disabled={saving} onClick={cancel}><X size={18}/></button>
   </div>
   <div className="cs-body">
    <section className="cs-left-pane">
     <div className="cs-view">
      <div className="cs-row cs-tabs">
       {Object.entries(mask?.subject?{...modes,subject:'主体选区'}:modes).map(([k,name])=><button key={k} disabled={!!picker} aria-pressed={view===k} onClick={()=>show(k)}>{name}</button>)}
       {live&&device&&<small className="cs-gpu-label" title={device.renderer}>{device.width} × {device.height}　{playing?(device.fps?device.fps+' fps':'测速中'):'已暂停'}</small>}
      </div>
      <Monitor images={img} mode={view} loading={!ready&&!error&&!stale} {...{mask,n,change,ratio}} live={liveProps} picker={picker&&{...picker,add:addPoint}}/>
      <div className="cs-transport cs-row">
       <time>{clock(at,doc.fps)}</time>
       {live&&<button aria-label="实时播放" title={playing?'暂停':'循环播放当前镜头'} aria-pressed={playing} disabled={!ready||lock||!!picker||tab==='match'||!!detecting||high===low} onClick={()=>play(!playing)}>{playing?<Pause size={15}/>:<Play size={15}/>}</button>}
       <button aria-label="调色上一帧" disabled={!!picker||at===shot.start} onClick={()=>move(at-1)}><ChevronLeft size={16}/></button>
       <input aria-label="调色镜头帧" disabled={!!picker} type="range" min={shot.start} max={shot.end-1} value={at} onChange={e=>move(+e.target.value)}/>
       <button aria-label="调色下一帧" disabled={!!picker||at===shot.end-1} onClick={()=>move(at+1)}><ChevronRight size={16}/></button>
       <small>帧 {at-shot.start+1} / {shot.end-shot.start}</small>
      </div>
     </div>
     <Scope src={live?null:img?.after} sample={live?sample:null}/>
    </section>
    <section className="cs-inspector">
     <div className="cs-row cs-tabs">{Object.entries(sections).map(([k,name])=><button key={k} disabled={waiting} aria-pressed={tab===k} onClick={()=>{
      pick(0);points(null);select(k);note('')
      if(k==='match'||k==='skin')play(false)
      if(k==='skin')show('matte')
      else if(k==='masks'||mode==='matte'||mode==='subject')show('after')
     }}>{name}</button>)}</div>
     <div className="cs-tools" key={tab+shot.id}>
      {tab==='base'&&<>
       <Basic cfg={cfg} set={edit}/>
       <h4>人物肤色保护</h4>
       <button className="cs-outline" onClick={()=>{pick(0);select('skin');show('matte')}}>调整保护区 · 强度 {cfg.skin||0}%</button>
       <p>双击滑杆或名称可重置单项。底片保留原有的镜头处理，预览不含时间线裁切、调整层和字幕。</p>
      </>}
      {tab==='tone'&&<Tonal cfg={cfg} set={edit}/>}
      {!!group&&<>
       {notice&&<p className="cs-notice" role="status">{notice}</p>}
       {tab==='masks'&&<SubjectTools {...{picker,waiting,reason}} refine={!playing&&!blockedSubject?mask?.subject:null} ready={ready&&!lock} run={segment}
        stop={()=>pending.current?.abort()} set={p=>{play(false);points(p);note('');show('after')}}/>}
       {!picker&&<Regions {...{cfg,n,low,high,pick:i=>{pick(i);show(tab==='skin'?'matte':'after')},detect,track,detecting}} idx={region} set={edit} skin={tab==='skin'} go={v=>move(shot.start+v-low)}/>}
      </>}
      {tab==='match'&&<Match {...{action,request,title,save,dirty}} shots={videos} blocked={lock||!ready}/>}
     </div>
    </section>
   </div>
   <div className="cs-foot cs-row">
    {stale?<span className="cs-error">工程版本已变化，请重新打开调色台。</span>:error?<span role="alert" className="cs-error">{error}</span>:
     <span>{shot.locked?'镜头已锁定，仅作参考':saving?'正在提交…':dirty?'有未写入的更改':live?'实时调色 · 浮点计算':'主画面 · 缩略帧预览'}</span>}
    <span className="cs-flex"/>
    {gpuError&&<span role="alert" className="cs-error">{gpuError}</span>}
    {live&&device&&<small className="cs-device" title={device.renderer}>{device.renderer.replace(/^ANGLE \([^,]+, /,'').replace(/ \(0x.*$/,'')}</small>}
    <button disabled={!!picker||!dirty||lock} onClick={()=>{edit(null);pick(0);note('')}}><RotateCcw size={14}/>还原已存</button>
    <button disabled={!!picker||lock||shot.locked} onClick={()=>{edit({});pick(0);note('')}}>全部归零</button>
    <button className="cs-cta" disabled={!!picker||lock||shot.locked||!dirty||!ready} onClick={()=>save([{id:shot.id,cfg}])} title="后台重建此镜头，可在时间线撤销">
     <CopyCheck size={15}/>写入当前镜头
    </button>
   </div>
  </div>
 </dialog>,document.body)
}
