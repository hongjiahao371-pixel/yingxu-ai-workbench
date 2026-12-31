import React from 'react';
import {Play} from 'lucide-react';
import {sectionPlayback} from './sequence-utils.js';

const names={camera:'摄像头',bowl:'饮水机 / 水碗'};
const percent=value=>Number((value*100).toFixed(2))+'%';

export function PositionMap({objects,frame}){
 if(!objects?.length)return null;
 return <figure className="rr-position">
   <svg className="rr-map" viewBox="0 0 160 90" role="img" aria-label={'段内帧 '+frame+' 的物体位置示意'}>
     <path d="M53.33 0V90M106.67 0V90M0 30H160M0 60H160" stroke="#2a3945"/>
     {objects.map(({kind,box:[x,y,right,bottom],score},i)=>
       <rect key={i} data-object={kind} x={x*160} y={y*90} width={(right-x)*160} height={(bottom-y)*90}
         stroke="currentColor" fill="currentColor" fillOpacity=".16" vectorEffect="non-scaling-stroke">
         <title>{names[kind]} · {percent(score)} · 左上 ({percent(x)}, {percent(y)})，右下 ({percent(right)}, {percent(bottom)})</title>
       </rect>)}
   </svg>
   <figcaption>
     位置示意 · 检测置信度
     {objects.map(({kind,score},i)=><span key={i} data-object={kind}>{names[kind]} {percent(score)}</span>)}
   </figcaption>
 </figure>;
}

function Range({start,end,label,playback}){
 const clip=playback&&sectionPlayback(playback.project,{
   start_frame:playback.section.start_frame+start,frames:end-start
 });
 const range='段内 '+start+(end-start>1?'–'+(end-1):'')+' 帧';
 return clip?<button className="rr-locate" aria-label={'回看'+playback.section.name+' · '+label+' · '+range}
   onClick={()=>playback.onOpen({clip,name:playback.section.name,text:label+' · '+range,range:true})}>
   <Play size={11}/>{range}
 </button>:<span>{range}</span>;
}

function Run({run,playback}){
 const {start,end,subject,count,confirmed}=run;
 const label=subject+' · '+count+' 个样本 · '+(confirmed?'已确认':'待确认');
 return <div className="rr-run">
   <span className={confirmed?'dr-review':'dr-warning'}>{label}</span>
   <Range start={start} end={end} label={label} playback={playback}/>
 </div>;
}

const stateColor={'已确认':'dr-review','待核对':'dr-warning','证据不足':'rr-insufficient'};
export function ActionComparison({entry,playback}){
 const {actionReview:review,chosen,candidates:[draft,revision],final,reasons}=entry;
 if(!review?.items.length)return null;
 const {preferred,applied,summary,items}=review;
 const tied=draft.score!=null&&draft.score===revision.score;
 const basis=applied?'按动作证据采用'+chosen.name:
   preferred?'动作倾向'+preferred+'，未据此选稿':'动作证据未区分两稿';
 return <div className="rr-action-comparison">
   <div className="rr-evidence-head">
     <strong>连续动作对照</strong>
     {tied&&<span className="rr-tie">综合同分</span>}
     <span className={'rr-basis'+(applied?' dr-review':'')}>{basis}</span>
   </div>
   {summary&&!reasons.includes(summary)&&<p className="rr-action-summary">{summary}</p>}
   <table className="rr-metrics rr-action-table" aria-label="两稿与合成后的动作证据">
     <thead><tr><th scope="col">动作与帧号</th>
       {[draft,revision].map(c=><th scope="col" key={c.name} className={c===chosen?'rr-changed':''}>{c.name}</th>)}
       <th scope="col">成片</th>
     </tr></thead>
     <tbody>{items.map(({text,start,end,...states},i)=><tr key={i}>
       <th scope="row">
         <div>{text}</div>
         <Range start={start} end={end} label={text} playback={final&&playback}/>
       </th>
       {['draft','revision','final'].map(key=><td key={key}>
         <span className={stateColor[states[key]]}>{states[key]||'待合成'}</span>
       </td>)}
     </tr>)}</tbody>
   </table>
 </div>;
}

export function ActionEvidence({temporal,playback}){
 if(!temporal)return null;
 const {runs,rescued,summary}=temporal;
 return <div className="rr-temporal">
   <div className="rr-evidence-head">
     <strong>连续动作</strong>
     <span>{runs.length?'已确认 '+runs.filter(r=>r.confirmed).length+' / '+runs.length+' 组':'无动作区间'}</span>
   </div>
   {summary&&<p>{summary}</p>}
   {rescued>0&&<div className="rr-rescue">参考前后动作，暂缓判定 {rescued} 个低置信度样本。保留单帧识别结果供核对。</div>}
   {runs.slice(0,2).map((run,i)=><Run key={i} run={run} playback={playback}/>)}
   {runs.length>2&&<details className="rr-score-detail">
     <summary>其余 {runs.length-2} 组动作</summary>
     {runs.slice(2).map((run,i)=><Run key={i} run={run} playback={playback}/>)}
   </details>}
 </div>;
}

export function SpatialEvidence({spatial}){
 if(!spatial)return null;
 const {summary,hits,conflicts,unknown}=spatial;
 return <div className="rr-spatial">
   <div className="rr-evidence-head">
     <strong>物体定位</strong>
     <span>已定位 {hits} 帧</span>
     <span>未知 {unknown} 帧</span>
     <span className={conflicts?'rr-error':''}>图注冲突 {conflicts} 帧</span>
   </div>
   {summary&&<p>{summary}</p>}
 </div>;
}
