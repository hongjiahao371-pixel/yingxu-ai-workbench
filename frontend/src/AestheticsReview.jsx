import React from 'react';
import {similarShots} from './aesthetics-utils.js';
import {Jump} from './ContinuityReview.jsx';

function Comparison({columns,chosen,rows,title}){
 return <table className="rr-metrics rr-scores" aria-label={title}>
   <thead><tr><th scope="col">{title}</th>
     {columns.map(([name])=><th scope="col" key={name}>{name}</th>)}
   </tr></thead>
   <tbody>{rows.map(([key,value])=><tr key={key}>
     <th scope="row">{key}</th>
     {columns.map(([name,item])=>
       <td key={name} className={item===chosen?'rr-changed':''}>{value(item)??'—'}</td>)}
   </tr>)}</tbody>
 </table>;
}

const pairLabels=p=>['本段第 '+(p.shot+1)+' 镜','第 '+(p.prior_section+1)+' 段第 '+(p.prior_shot+1)+' 镜'];
const pairText=p=>'约 '+p.frames+' 帧相似'+(p.similarity==null?'':' · 相似度 '+Number((100*p.similarity).toFixed(1))+'%');

function ShotPair({pair,sections,index,project,onOpen}){
 const [here,earlier]=pairLabels(pair),text=pairText(pair);
 const points=similarShots(sections,index,pair);
 if(!points)return <p>{here} 与 {earlier} · {text}</p>;
 const description=here+' 与 '+earlier+' · '+text+'，回看从镜头起点开始。';
 return <div className="rr-jumps">
   <Jump project={project} onOpen={onOpen} section={sections[index]} frame={points.frame} label={here} text={description}/>
   <Jump project={project} onOpen={onOpen} section={sections[pair.prior_section]} frame={points.previous} label={earlier} text={description}/>
   <span>{text}</span>
 </div>;
}

export default function AestheticsReview({entry,sections,index,project,onOpen}){
 const {decision,candidates,rejected,reasons,columns,deductions,history,chosen}=entry;
 const metrics=[['评分',item=>item.score],['预估相似帧数',item=>item.similar]]
   .filter(([,value])=>columns.some(([,item])=>value(item)!=null));
 return <>
   <div className="rr-choice">
     <strong>{decision||'未记录取舍'}</strong>
     {candidates!=null&&<span>{candidates} 个候选{rejected>0?'，其中 '+rejected+' 个未通过检查':''}</span>}
   </div>
   {reasons.map((text,i)=><p key={i} className="rr-description">{text}</p>)}
   {!!metrics.length&&<Comparison title="方案对照" columns={columns} chosen={chosen} rows={metrics}/>}
   {!!deductions.length&&<details className="rr-score-detail">
     <summary>各项扣分</summary>
     <Comparison title="扣分项" columns={columns} chosen={chosen} rows={deductions.map(key=>
       [key,item=>Object.hasOwn(item.penalties,key)?item.penalties[key]:null])}/>
   </details>}
   {!!history.length&&<details className="rr-score-detail">
     <summary>{history.map(([name])=>name).join('与')}的疑点记录</summary>
     {history.map(([name,item])=><div key={name}>
       <strong>{name}</strong>
       {item.notes.map(({frame,text},i)=><p key={i}>{frame!=null?'段内帧 '+frame+' · ':''}{text}</p>)}
       {item.pairs.map((pair,i)=><p key={i}>{pairLabels(pair).join(' 与 ')} · {pairText(pair)}</p>)}
     </div>)}
   </details>}
   {chosen?.pairs.length>0&&<div className="rr-motion">
     <strong>相似画面对照</strong>
     {chosen.pairs.map((pair,i)=>
       <ShotPair key={i} pair={pair} sections={sections} index={index} project={project} onOpen={onOpen}/>)}
   </div>}
 </>;
}
