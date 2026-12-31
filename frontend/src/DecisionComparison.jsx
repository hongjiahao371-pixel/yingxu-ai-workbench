import React from 'react';
import {decisionTitles} from './automation-utils.js';

export default function DecisionComparison({entry}){
 const {metrics,status,pending,remaining,notes,candidates}=entry;
 return <>
   <div className="rr-decision-tags">
     <strong className={status==='review'?'dr-warning':status==='repaired'?'dr-review':''}>{decisionTitles[status]}</strong>
     <span>{notes.length} 条调整记录</span>
     {candidates!=null&&<span>候选比较 {candidates} 次</span>}
     {pending&&status!=='review'&&<span className="dr-warning">仍需复核</span>}
   </div>
   <table className="rr-metrics" aria-label="自动纠错前后对比">
     <thead><tr><th scope="col">检查项</th><th scope="col">调整前</th><th scope="col">调整后</th></tr></thead>
     <tbody>{metrics.map(({title,before,after})=>
       <tr key={title}>
         <th scope="row">{title}</th><td>{before}</td>
         <td className={title==='错误数'&&after!=='0'?'rr-error':after!==before?'rr-changed':''}>{after}</td>
       </tr>)}</tbody>
   </table>
   {remaining.length>0&&<div className="rr-remaining">
      <strong>请回看</strong>
      <ul>{remaining.map((text,i)=><li key={i}>{text}</li>)}</ul>
   </div>}
 </>;
}