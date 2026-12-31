import React,{useEffect,useRef,useState} from 'react';
import {ArrowUpRight,Check,ChevronLeft,ChevronRight,CopyPlus,Film,LoaderCircle,Maximize2,MonitorCheck,Play,RefreshCw,Search,WandSparkles,X} from 'lucide-react';
import {clockTime as tc} from './picture-check-utils.js';
import {reviewLabels,statusLabels,filters,filterSections,sectionAt,textLength,canRepair,canAuto,metricRows,directorRequest,playbackFor} from './director-utils.js';
import './director-review.css';
import RevisionReview from './RevisionReview.jsx';

const labels={review:'正在保存结论',observe:'正在更新镜头标注',preview:'正在提取候选画面',auto:'正在自动修正本段',repair:'正在生成返工副本'};
const sourceName=s=>s==='export'?'导出成片':'原片参考';
const statusName=s=>s.status==='ok'&&s.review?.verdict==='pass'?'已核对':statusLabels[s.status];
const rangeText=s=>tc(s.start)+' – '+tc(s.end);
function Loading({children}){
 return <span className="dr-loading" role="status"><LoaderCircle className="spin" size={15}/>{children}…</span>;
}

function Playback({clip}){
 const [failed,setFailed]=useState(false);
 if(failed)return <p role="alert" className="dr-warning">浏览器无法播放这份导出。请先核对下方抽帧，或到导出记录中打开文件。</p>;
 const {url,start,end}=clip;
 const seekInside=e=>{
   const v=e.currentTarget;
   if(Number.isFinite(v.duration)&&v.duration<=start){setFailed(true);return}
   if(v.currentTime<start-.001||v.currentTime>=end)v.currentTime=start;
 };
 return <video aria-label="本段成片回放" className="dr-player" controls playsInline autoPlay
   src={url+'#t='+start+','+end} onLoadedMetadata={seekInside} onPlay={seekInside}
   onSeeking={seekInside} onTimeUpdate={e=>{if(e.currentTarget.currentTime>=end)e.currentTarget.pause()}}
   onError={()=>setFailed(true)}/>;
}

function Evidence({packet,title,onImage}){
 const zoom=useRef(null);
 const [failed,setFailed]=useState(false);
 const rows=metricRows(packet.metrics),times=packet.times||[],url='data:image/jpeg;base64,'+packet.sheet;
 return <div className="dr-evidence">
   <div className="dr-line"><strong>{title}</strong><small>{packet.source_label||sourceName(packet.source)} · {times.length} 帧</small></div>
   {packet.sheet&&!failed?<button className="dr-sheet" aria-label={'放大'+title} onClick={()=>zoom.current.showModal()}>
     <img src={url} alt={title+'抽帧'} onLoad={()=>onImage?.(true)} onError={()=>{setFailed(true);onImage?.(false)}}/>
     <Maximize2 size={23}/>
   </button>:<p className="dr-warning">画面无法显示，请重新取帧。</p>}
   <dialog ref={zoom} aria-label={title+'大图'} className="dr-zoom" onClick={e=>{if(e.target===e.currentTarget)zoom.current.close()}}>
     <div className="dr-line"><strong>{title} · {packet.source_label||sourceName(packet.source)}</strong><button className="icon-button" aria-label="关闭大图" onClick={()=>zoom.current.close()}><X size={19}/></button></div>
     {packet.sheet&&<img src={url} alt={title+'放大图'}/>}
   </dialog>
   {packet.warnings?.map((text,i)=><p key={i} className="dr-warning">{text}</p>)}
   <details>
     <summary>取帧时间与画面指标</summary>
     <p className="dr-times">{times.map(tc).join(' · ')}</p>
     {rows.length>0&&<dl>{rows.map(([key,value])=><div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}</dl>}
     {packet.metrics?.explanation&&<p>{packet.metrics.explanation}</p>}
   </details>
 </div>;
}

function Observation({shots,times,disabled,onSubmit}){
 const [id,setId]=useState(shots[0].id),[value,setValue]=useState('');
 const [reusable,setReusable]=useState(false),[state,setState]=useState('');
 const shot=shots.find(x=>x.id===id)||shots[0],count=textLength(value);
 const cells=times.flatMap((t,i)=>t>=shot.start&&t<shot.end?[i+1]:[]);
 return <details className="dr-observe">
   <summary>标注镜头内容 · {shots.length} 个镜头</summary>
   <p>只描述选中镜头的原片区间，略过后加的字幕和贴纸。请勿填写敏感信息。</p>
   <select aria-label="选择要标注的镜头" value={shot.id} disabled={disabled} onChange={e=>{setId(e.target.value);setValue('');setState('');setReusable(false)}}>
     {shots.map((x,i)=><option key={x.id} value={x.id}>{i+1} · {rangeText(x)}　{x.title}</option>)}
   </select>
   <p aria-live="polite" className={cells.length?'':'dr-warning'}>{cells.length?'对应本段画面第 '+cells.join('、')+' 格，按从左到右、从上到下排列。':'抽帧未覆盖这个镜头，请先到剪辑台核实原片。'}</p>
   {!!shot.tags?.length&&<p>现有标记　{shot.tags.join('、')}</p>}
   <textarea aria-label="原片画面内容" placeholder="例如，手指按下开机键，屏幕随即亮起。" rows={2} value={value} onChange={e=>setValue(e.target.value)} disabled={disabled}/>
   <input aria-label="镜头状态（可选）" placeholder="状态（可选），例如路过、饮水" value={state} maxLength={20} disabled={disabled} onChange={e=>setState(e.target.value)}/>
   <label><input type="checkbox" checked={reusable} disabled={disabled} onChange={e=>setReusable(e.target.checked)}/>确认这段原片可用于其他镜头</label>
   <p>改动已审镜头的标注后，请重新核对相关段落。</p>
   <div className="dr-line"><small className={count>180?'dr-warning':''}>{count} 字 · 需 5 至 180 字</small>
     <button className="button small" disabled={disabled||count<5||count>180} onClick={()=>onSubmit('observe',{scene_id:shot.id,observation:value.trim(),state:state.trim(),reusable})}>记入候选库</button>
   </div>
 </details>;
}

function Verdict({saved,draft,setDraft,disabled,onSubmit,rendered}){
 const {verdict,reason}=draft||saved||{verdict:'',reason:''};
 const valid=verdict&&(rendered||verdict!=='pass')&&textLength(reason)>=5;
 const changed=verdict!==saved?.verdict||reason.trim()!==saved?.reason;
 return <div className="dr-block">
   <div className="dr-line"><h3>本段结论</h3><small>{saved?(saved.reviewer==='vision'?'模型观察 · ':'已保存 · ')+reviewLabels[saved.verdict]:'尚未确认'}</small></div>
   <div className="dr-verdict" role="group" aria-label="本段审片结论">
     {Object.entries(reviewLabels).map(([id,text])=><button key={id} aria-pressed={verdict===id} disabled={disabled||(!rendered&&id==='pass')} onClick={()=>setDraft({verdict:id,reason})}>{text}</button>)}
   </div>
   {!rendered&&<small>原片参考可记录疑点。渲染覆盖本段的预览后，才能确认通过。</small>}
   <textarea rows={3} maxLength={600} aria-label="审片理由" value={reason} placeholder="写下画面是否讲清了这一段，至少 5 字。" disabled={disabled} onChange={e=>setDraft({verdict,reason:e.target.value})}/>
   <div className="dr-line">
     <small>{saved&&!changed?'已保存':!verdict?'请选择结论':textLength(reason)<5?'理由至少 5 字':'尚未保存'}</small>
     <button className="button primary" disabled={disabled||!valid||!changed} onClick={()=>onSubmit('review',{verdict,reason:reason.trim()})}><Check size={14}/>保存结论</button>
   </div>
 </div>;
}

function Candidates({section,disabled,onSubmit,result,clearPreview}){
 const [choice,setChoice]=useState('');
 const items=section.candidates||[],chosen=items.find(x=>x.id===choice)||items[0];
 const limit=section.round>=2;
 return <div className="dr-block">
   <div className="dr-line"><h3>局部返工</h3><small>已返工 {section.round||0} / 2 轮</small></div>
   {limit?<p className="dr-warning">本段已达两轮上限，请在剪辑台手动调整。</p>:!items.length?<>
     {section.status!=='issue'&&<p>需要换镜时，先把本段标为「需返工」并保存，工作台会查找可用方案。</p>}
     <p>没有匹配画面时保留原剪。可在其他段标注相符的原片，并确认可用于其他镜头。</p>
   </>:<>
     <p>修改写入新副本，保留当前项目。每段最多两轮。</p>
     {canAuto(section)&&<button className="button dr-auto" disabled={disabled} onClick={()=>onSubmit('auto')}><WandSparkles size={15}/>自动修正本段</button>}
     <div className="dr-options" role="group" aria-label="返工候选">
       {items.map((item,i)=><button key={item.id} aria-pressed={chosen.id===item.id} disabled={disabled} onClick={()=>{if(chosen.id!==item.id)clearPreview();setChoice(item.id)}}>
         <b>{i+1}　{item.title}</b><small>{item.reason}</small>
       </button>)}
     </div>
     <div className="dr-line">
       <button className="button" disabled={disabled} onClick={()=>onSubmit('preview',{candidate_id:chosen.id},chosen.title)}><Film size={14}/>试看</button>
       <button className="button" disabled={disabled||!canRepair(section)} onClick={()=>onSubmit('repair',{candidate_id:chosen.id},chosen.title)}><CopyPlus size={14}/>生成返工副本</button>
     </div>
     {result?.project_id&&<small>副本已生成，再次操作将从当前项目另建副本。</small>}
   </>}
 </div>;
}

function Section({project,section,sequence,request,canInspect,busy,action,setAction,onPlan,onOpen,onCreated,notice,draft,setDraft,go}){
 const [packet,setPacket]=useState(null),[ready,setReady]=useState(false),[attempt,retry]=useState(0);
 const [error,setError]=useState(''),[result,setResult]=useState(null);
 const [replay,setReplay]=useState(false);
 const clip=playbackFor(project,section,packet);
 const alive=useRef(false),viewer=useRef(null);
 const id=section.id,disabled=!!action||busy||!packet?.packet_id||!ready;
 const inspectAgain=()=>{setPacket(null);setReady(false);setResult(null);setError('');setReplay(false);retry(n=>n+1)};
 useEffect(()=>{
   alive.current=true;
   const controller=new AbortController();
   // Delay briefly while the user is typing or stepping quickly through the list.
   const timer=canInspect&&!busy&&setTimeout(async()=>{
     try{
       const data=await request('inspect',{section_id:id},controller.signal);
       if(!data.packet_id||!data.sheet)throw Error('本段未能取得可供审片的画面。');
       if(!controller.signal.aborted)setPacket(data);
     }catch(e){if(!controller.signal.aborted)setError(e.message)}
   },180);
   return ()=>{alive.current=false;clearTimeout(timer);controller.abort()};
 },[request,id,attempt,canInspect,busy]);

 async function submit(kind,fields={},title=''){
   if(disabled)return;
   setError('');setAction(kind);setReplay(false);
   try{
     // Every decision and repair targets the original section, never a candidate's packet.
     const data=await request(kind,{section_id:id,packet_id:packet.packet_id,...fields});
     if(!alive.current)return;
     if(kind==='review'||kind==='observe'){
       onPlan(data);
       if(kind==='observe')inspectAgain();
       else setDraft(null);
       notice(kind==='review'?'已保存本段结论':'已保存镜头标注，正在更新画面和候选。');
     }else{
       if(kind==='preview')setResult({preview:data,title});
       else{
         setResult({...data,title});
         onCreated();
       }
       requestAnimationFrame(()=>viewer.current?.scrollIntoView({block:'nearest'}));
     }
   }catch(e){if(alive.current){setError(e.message);notice(e.message,true)}}
   finally{if(alive.current)setAction('')}
 }

 return <div className="dr-work" aria-busy={!!action}>
   <div className="dr-main">
     <div className="dr-block dr-info">
       <div className="dr-line">
         <span className="dr-kind">第 {sequence} 段 · {section.kind}</span>
         <time>{rangeText(section)}</time>
       </div>
       <h2>{section.title}</h2>
       {section.intent&&<p className="dr-intent"><b>本段目标</b>{section.intent}</p>}
       {section.text&&section.text!==section.title&&<p className="dr-caption">{section.text}</p>}
       <div className={'dr-findings dr-'+section.status}>
         <b>本地检查 · {statusName(section)}</b>
         {section.findings?.map((text,i)=><p key={i}>{text}</p>)}
       </div>
     </div>
     <div className="dr-block" ref={viewer}>
       <div className="dr-line">
         <h3>画面核对</h3>
         <div className="dr-line">
           {clip&&<button className="button small" aria-expanded={replay} disabled={!!action} onClick={()=>setReplay(!replay)}><Play size={13}/>{replay?'收起回放':'播放本段'}</button>}
           {canInspect&&<button className="button small" disabled={busy||!!action||(!packet&&!error)} onClick={inspectAgain}><RefreshCw size={13}/>重新取帧</button>}
         </div>
       </div>
       {replay&&clip&&<Playback clip={clip}/>}
       {!canInspect?<div className="dr-empty"><Film size={22}/><p>本段尚无画面。请先在剪辑台编排镜头，再回来确认。</p><button className="button" onClick={()=>go('edit')}>前往剪辑台</button></div>:
         !packet&&!error&&<div className="dr-empty"><Loading>{busy?'等待当前工程任务完成':'正在本地提取本段画面'}</Loading></div>}
       {error&&<div role="alert" className="dr-error">{error}</div>}
       {action&&<Loading>{labels[action]}</Loading>}
       {packet&&<>
         {result&&<div className="dr-result" role="status">
           <div className="dr-line">
             <b>{result.project_id?'第 '+result.round+' 轮副本 · '+result.name:'候选试看 · '+result.title}</b>
             <button className="icon-button" aria-label="收起对照" onClick={()=>setResult(null)}><X size={15}/></button>
           </div>
           {result.changes?.map((text,i)=><p key={i}>{text}</p>)}
           {result.project_id?<div className="dr-line">
             <small>{result.job_id?'副本需单独确认审片结论。':'请在副本中重新核对本段。'}</small>
             <button className="button primary" disabled={!!action} onClick={()=>onOpen(result.project_id,section.start)}>打开副本回看<ArrowUpRight size={15}/></button>
           </div>:<p>仅供对照，当前项目未修改。</p>}
         </div>}
         <div className={'dr-compare'+(result?.preview?' dr-pair':'')}>
           <Evidence key={packet.packet_id} title="本段画面" packet={packet} onImage={setReady}/>
           {result?.preview&&<Evidence key={'alt-'+(result.preview.packet_id||result.title)} title={result.project_id?'返工参考':'候选画面'} packet={result.preview}/>}
         </div>
         {[packet,result?.preview].some(p=>p&&p.source!=='export'&&!p.warnings?.some(w=>w.includes('未合成')))&&<small>原片参考仅用于核对素材内容。字幕、贴纸、转场等效果请以渲染后的画面为准。</small>}
         {!!packet.shots?.length&&<Observation shots={packet.shots} times={packet.times||[]} disabled={disabled} onSubmit={submit}/>}
       </>}
     </div>
   </div>
   <div className="dr-side">
     <Verdict rendered={packet?.source==='export'} saved={section.review} draft={draft} setDraft={setDraft} disabled={disabled} onSubmit={submit}/>
     <Candidates section={section} disabled={disabled} result={result} onSubmit={submit} clearPreview={()=>{if(!result?.project_id)setResult(null)}}/>
   </div>
 </div>;
}

function Session({project,target,api,busy,go,notice,onCreated,onOpen}){
 const {id,revision}=project;
 const [plan,setPlan]=useState(null),[error,setError]=useState(''),[action,setAction]=useState('');
 const [selection,select]=useState(''),[search,setSearch]=useState(''),[filter,setFilter]=useState('all');
 const [reload,refresh]=useState(0),[drafts,setDrafts]=useState({});
 const current=useRef(null),detail=useRef(null);
 const request=React.useCallback((kind,fields,signal)=>directorRequest(api,id,revision,kind,fields,signal),[api,id,revision]);
 const exportId=project.exports?.filter(x=>x.revision===revision).at(-1)?.id;
 useEffect(()=>{
   const controller=new AbortController();
   setPlan(null);setError('');setAction('');
   request('plan',{},controller.signal).then(data=>{
     if(controller.signal.aborted)return;
     if(data.revision!==revision)throw Error('工程版本已变化，请刷新审片清单。');
     setPlan(data);
     const anchor=target?sectionAt(data.sections,target.start):data.sections.find(s=>s.id===project.director_parent?.section_id);
     select(prev=>data.sections.some(s=>s.id===prev)?prev:anchor?.id||data.sections[0]?.id||'');
   }).catch(e=>{if(!controller.signal.aborted)setError(e.message)});
   return ()=>controller.abort();
 },[request,reload,exportId,busy]);
 const sections=plan?.sections||[],filtered=filterSections(sections,filter,search);
 const section=filtered.find(s=>s.id===selection)||filtered[0],index=filtered.indexOf(section);
 const counts=Object.fromEntries(Object.keys(filters).map(k=>[k,filterSections(sections,k).length]));
 const hasScenes=!!project.scenes.length;
 useEffect(()=>{
   const node=current.current;
   if(!node)return;
   const list=node.parentElement;
   if(node.offsetTop<list.scrollTop)list.scrollTop=node.offsetTop;
   else if(node.offsetTop+node.offsetHeight>list.scrollTop+list.clientHeight)list.scrollTop=node.offsetTop+node.offsetHeight-list.clientHeight;
 },[section?.id,search,filter,plan]);
 function choose(s){
   if(!s||action)return;
   select(s.id);
   if(detail.current?.getBoundingClientRect().top<0)detail.current.scrollIntoView({block:'start'});
 }
 function onPlan(data){
   if(data.revision!==revision)throw Error('工程版本已变化，请刷新审片清单。');
   setPlan(data);
   // Keep the saved section on screen if its new verdict removes it from the filter.
   if(!filterSections(data.sections,filter,search).some(s=>s.id===section.id)){
     setFilter('all');setSearch('');
   }
   select(section.id);
 }
 const reset=()=>{setSearch('');setFilter('all')};
 return <section className="dr" aria-label="导演审片">
   <div className="dr-toolbar">
     <div className="dr-line">
       <MonitorCheck size={17}/><strong>本地审片 · r{revision}</strong>
       {plan&&<small>{counts.pass} / {sections.length} 段已通过　未确认的段落不计入通过</small>}
     </div>
     <div className="dr-line">
       {busy&&<small>工程任务进行中，完成后可提交审片。</small>}
       <button className="button small" disabled={!!action||(!plan&&!error)} onClick={()=>refresh(n=>n+1)}><RefreshCw size={14}/>刷新清单</button>
     </div>
   </div>
   <RevisionReview project={project} api={api} busy={busy||!!action}/>
   {error?<p role="alert" className="dr-error">{error}</p>:!plan?<div className="dr-block dr-empty"><Loading>正在读取本地审片清单</Loading></div>:
     !sections.length?<Empty go={go}/>:<>
       {!hasScenes?<div className="dr-tip">已按字幕列出段落。生成时间线后可提取画面、记录结论和返工。</div>:
         !project.captions.length&&<div className="dr-tip">项目暂无字幕，先按镜头备注审片。<button onClick={()=>go('script')}>导入字幕 <ArrowUpRight size={13}/></button></div>}
       <div className="dr-filters" role="group" aria-label="段落筛选">
         {Object.entries(filters).map(([id,text])=><button key={id} disabled={!!action} aria-pressed={id===filter} onClick={()=>setFilter(id)}>{text} <b>{counts[id]}</b></button>)}
         <label><Search size={15}/><input type="search" aria-label="搜索段落" placeholder="搜索口播、目标或疑点" disabled={!!action} value={search} onChange={e=>setSearch(e.target.value)}/></label>
       </div>
       {!section?<div className="dr-empty dr-block"><p>没有符合条件的段落。</p><button className="button" onClick={reset}>清除筛选</button></div>:
         <div className="dr-layout" ref={detail}>
           <div className="dr-index dr-block">
             <div className="dr-line">
               <button aria-label="上一段" className="button small" disabled={!!action||!index} onClick={()=>choose(filtered[index-1])}><ChevronLeft size={14}/>上一段</button>
               <small>{index+1} / {filtered.length}</small>
               <button aria-label="下一段" className="button small" disabled={!!action||index===filtered.length-1} onClick={()=>choose(filtered[index+1])}>下一段<ChevronRight size={14}/></button>
             </div>
             <div className="dr-rows">
               {filtered.map(s=><button ref={section===s?current:null} key={s.id} aria-current={section===s} disabled={!!action} onClick={()=>choose(s)}>
                 <time>{tc(s.start)}</time>
                 <small className={'dr-'+s.status}>{statusName(s)}</small>
                 <small className={'dr-'+s.review?.verdict}>{drafts[s.id]?'草稿':reviewLabels[s.review?.verdict]||'未确认'}</small>
                 <strong>{s.title||s.text}</strong>
               </button>)}
             </div>
           </div>
           <Section key={section.id} section={section} project={project} sequence={sections.indexOf(section)+1} request={request}
             canInspect={hasScenes&&!!(section.scene_ids?.length||section.source==='export'||plan.source==='export')} busy={busy}
             action={action} setAction={setAction} onPlan={onPlan} notice={notice} go={go} onOpen={onOpen} onCreated={onCreated}
             draft={drafts[section.id]} setDraft={d=>setDrafts(prev=>({...prev,[section.id]:d}))}/>
         </div>}
     </>}
 </section>;
}

function Empty({go}){
 return <div className="dr-block dr-empty">
   <MonitorCheck size={30}/><h2>还没有可审片的段落</h2>
   <p>可先导入带时间的字幕，或在剪辑台生成时间线。加入镜头后即可在本地取帧核对。</p>
   <div className="dr-line"><button className="button" onClick={()=>go('script')}>导入字幕</button><button className="button primary" onClick={()=>go('edit')}>前往剪辑台</button></div>
 </div>;
}

export default function DirectorReview(props){
 const p=props.project;
 if(!p.scenes.length&&!p.captions.length)return <section className="dr" aria-label="导演审片">
   <RevisionReview key={p.revision} project={p} api={props.api} busy={props.busy}/>
   <Empty go={props.go}/>
 </section>;
 return <Session key={p.revision} {...props}/>;
}
