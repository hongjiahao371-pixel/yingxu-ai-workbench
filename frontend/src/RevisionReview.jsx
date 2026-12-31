import React,{useEffect,useRef,useState} from 'react';
import {ChevronDown,ClipboardList,LoaderCircle,RefreshCw} from 'lucide-react';
import {revisionReviewRequest} from './director-utils.js';
import './revision-review.css';
import CraftReview from './CraftReview.jsx';
import {SequenceHelp} from './PlanChoices.jsx';
import VisualProbe from './VisualProbe.jsx';

function ReviewEvidence({section,verified}){
 const actions=Array.isArray(section.events)?section.events:[];
 const evidence=Array.isArray(section.evidence)?section.evidence:[];
 const media=verified&&section.media;
 if(!actions.length&&!evidence.length&&!media)return null;
 return <details className="rr-evidence">
   <summary>查看核对明细</summary>
   {!!actions.length&&<p>以下动作位置按原片标记换算，段内帧号从 0 开始。</p>}
   {actions.map(({word,target,actual,delta},i)=><p key={'action'+i}>
     <b>{word}</b>目标帧 {target} · {actual==null?'无法唯一定位':`换算帧 ${actual} · 偏差 ${delta>0?'+':''}${delta} 帧`}
   </p>)}
   {evidence.map(({name,overlap,ok},i)=><p key={'evidence'+i}>
     <b className={ok?'':'dr-warning'}>{name}</b>标记画面覆盖 {overlap} 帧{!ok&&'，需要核对'}
   </p>)}
   {media&&<dl>
     {Number.isFinite(media.black)&&<div><dt>近黑画面</dt><dd>{media.black} 帧</dd></div>}
     {Number.isFinite(media.longest_still)&&<div><dt>最长近静止画面</dt><dd>{media.longest_still} 帧</dd></div>}
     {Number.isFinite(media.peak_db)&&<div><dt>音频采样峰值</dt><dd>{media.peak_db.toFixed(1)} dBFS</dd></div>}
     {Number.isFinite(media.voice_correlation)&&<div><dt>与锁定人声的相关系数</dt><dd>{media.voice_correlation.toFixed(3)}</dd></div>}
   </dl>}
 </details>;
}

function ReviewSection({section,index,verified}){
 const {name,frames,shots,labels,coverage,issues,changes}=section;
 return <li className="rr-section">
   <h3><span>{String(index+1).padStart(2,'0')}</span>{name||'未命名段落'}</h3>
   <div className="dr-line">
     <span>{frames} 帧 · {shots} 个镜头</span>
     <span>{labels} 条图注 · 覆盖时长 {coverage}%</span>
   </div>
   <div className="rr-track" aria-hidden="true"><i style={{width:coverage+'%'}}/></div>
   {issues.map(({frame,level,text},i)=><p key={'issue'+i}>
     <b className={level==='error'?'rr-error':'dr-warning'}>{level==='error'?'错误':'待核对'} · 段内帧 {frame}</b>{text}
   </p>)}
   {section.automation&&changes.length>0?
     <details className="rr-evidence"><summary>查看 {changes.length} 条修正记录</summary>
       {changes.map((text,i)=><p key={'change'+i}>{text}</p>)}
     </details>:
     changes.map((text,i)=><p key={'change'+i}><b className="dr-review">已修正</b>{text}</p>)}
   {!changes.length&&<small>无技术修正记录</small>}
   <ReviewEvidence section={section} verified={verified}/>
 </li>;
}

function ReviewReport({report,project}){
 const [filter,setFilter]=useState('all');
 const {sections,summary,verified}=report;
 const filters=[['all','全部段落'],['issues','有问题'],['changes','有修正']];
 return <>
   <CraftReview project={project} sections={sections} verified={verified} hash={report.video} engine={report.engine}/>
   <div className="dr-line">
     <span role="status" className="rr-stats"><strong>技术核对</strong>
       <span>{sections.length} 段</span>
       <span className={summary.errors?'rr-error':''}>{summary.errors} 项错误</span>
       <span className={summary.warnings?'dr-warning':''}>{summary.warnings} 项待核对</span>
       <span className={summary.changes?'dr-review':''}>{summary.changes} 项已修正</span>
     </span>
     {sections.length>1&&<div className="dr-filters" role="group" aria-label="筛选剪辑复核结果">
       {filters.map(([key,label])=><button key={key} aria-pressed={filter===key} onClick={()=>setFilter(key)}>
         {label}{key!=='all'&&<b>{sections.filter(s=>s[key].length).length}</b>}
       </button>)}
     </div>}
   </div>
   {!verified&&<p className="dr-warning">尚未核对成片的完整画面与音轨，请播放确认。</p>}
   {filter!=='all'&&!sections.some(s=>s[filter].length)?
     <p role="status">{filter==='issues'?'没有列出问题的段落。':'没有修正记录。'}</p>:
     <ol className="rr-list">
       {sections.map((section,i)=>(filter==='all'||section[filter].length>0)&&<ReviewSection key={i} section={section} index={i} verified={verified}/>)}
     </ol>}
 </>;
}

export default function RevisionReview({project,api,busy}){
 const [report,setReport]=useState(null),[error,setError]=useState(''),[pending,setPending]=useState(false);
 const request=useRef(null);
 useEffect(()=>()=>request.current?.abort(),[]);
 async function run(){
   if(busy||request.current)return;
   const controller=new AbortController();
   request.current=controller;
   setPending(true);setError('');setReport(null);
   try{
     const result=await revisionReviewRequest(api,project,controller.signal);
     if(!controller.signal.aborted)setReport(result);
   }catch(e){
     if(!controller.signal.aborted)setError(e.message||'未能取得复核结果，请重试。');
   }finally{
     request.current=null;
     if(!controller.signal.aborted)setPending(false);
   }
 }
 return <details className="rr">
   <summary>
     <ClipboardList size={16}/><strong>剪辑复核</strong>
     <span>{pending?'正在复核…':error?'复核失败':!report?'成片择优、审美与取舍、整段叙事与动作衔接':!report.sections.length?'暂无复核数据':
       report.sections.length+' 段 · '+report.summary.errors+' 项错误 · '+report.summary.warnings+' 项待核对'}</span>
     <ChevronDown size={16}/>
   </summary>
   <div className="rr-body" aria-busy={pending}>
     <div className="dr-line rr-intro">
       <p>查看工程 r{project.revision} 的剪辑记录与待核对项。查看结果会保留时间线和审片状态。</p>
       <button className="button small" onClick={run} disabled={busy||pending}>
         {pending?<LoaderCircle className="spin" size={14}/>:<RefreshCw size={14}/>}
         {pending?'正在复核…':report?'重新复核':error?'重试复核':'开始复核'}
       </button>
     </div>
     {busy&&<p>请等当前工程任务完成后再复核。</p>}
     <VisualProbe project={project} api={api} busy={busy||pending}/>
     {error&&<div className="dr-error" role="alert">{error}</div>}
     {report?.scope&&<p>{report.scope}</p>}
     {report&&(report.sections.length?<ReviewReport report={report} project={project}/>:<><p className="dr-warning" role="status">此工程版本暂无可复核的段落数据。</p><SequenceHelp/></>)}
   </div>
 </details>;
}
