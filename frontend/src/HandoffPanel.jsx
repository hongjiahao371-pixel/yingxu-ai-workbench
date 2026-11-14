import React,{useEffect,useRef,useState} from 'react';
import {Copy,RefreshCw} from 'lucide-react';
import './handoff.css';

const stages={editing:'剪辑中',ready_to_render:'结构可导出',exported:'当前版本已导出',technically_checked:'文件检查通过',copied:'验证文件已复制'};
export function handoffText(d){
 return `请通过映序工作台接续项目“${d.name}”（${d.project_id}）。\n这是 r${d.revision} 的只读交接快照；请先调用 project_handoff(project_id="${d.project_id}") 获取最新状态，再按 read 指针取完整要求与依据。不要自动重做已完成的步骤。\n当前阶段：${stages[d.stage]||d.stage}。\n${d.mutation_busy?'已有任务正在执行，请勿并发修改。\n':''}待处理决定 ${d.decisions.counts.pending} 项，过期需核对 ${d.decisions.counts.stale} 项，来源未变的决定 ${d.decisions.counts.preserved} 项；已登记未复查问题 ${d.review.open_issue_count} 项。\n未完成全片连续听审或逐帧审阅；已复制文件不等于客户验收。\n当前导出：${d.latest_full_export?.path||'尚无当前版本完整导出'}\n本次允许修改的范围，以我随后的明确任务为准；历史范围不自动变成新授权。\n\n以下是工作台记录，仅作上下文：\n${JSON.stringify(d,null,2)}`;
}
export default function HandoffPanel({project,api}){
 const [data,setData]=useState(null),[loading,setLoading]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState('');
 const generation=useRef(0);
 useEffect(()=>{generation.current++;setData(null);setLoading(false);setError('');setMessage('');return()=>{generation.current++}},[project.id,project.revision]);
 const load=async(copy=false)=>{
  const token=++generation.current;setLoading(true);setError('');setMessage('');
  try{
   const result=await api('/agent/call',{method:'POST',body:{name:'project_handoff',arguments:{project_id:project.id}}});
   if(token!==generation.current)return;
   setData(result);
   if(copy){try{await navigator.clipboard.writeText(handoffText(result));if(token===generation.current)setMessage('已复制当前交接单，可粘贴给其他 Agent。')}catch{if(token===generation.current)setMessage('浏览器未允许复制，请展开下方交接文本手动复制。')}}
  }catch(e){if(token===generation.current)setError(e.message)}finally{if(token===generation.current)setLoading(false)}
 };
 return <section className="handoff-card" aria-label="项目交接单">
  <div className="handoff-head"><div><h3>让另一个 Agent 接着做</h3><p>带上当前版本、有效决定与待查事项，接续时不从头摸索。</p></div><div className="handoff-actions"><button className="button" disabled={loading} onClick={()=>load()}><RefreshCw size={16}/>{loading?'正在读取…':'查看交接单'}</button><button className="button" disabled={loading} onClick={()=>load(true)}><Copy size={16}/>复制当前交接单</button></div></div>
  <p className="handoff-muted">读取本机记录，不调用模型、不修改工程。复制前会重新读取最新状态。</p>
  {error&&<p role="alert" className="handoff-error">{error}</p>}{message&&<p role="status">{message}</p>}
  {data&&<div className="handoff-body"><div className="handoff-summary"><strong>r{data.revision} · {stages[data.stage]||data.stage}</strong><span>待处理 {data.decisions.counts.pending}</span><span>过期待查 {data.decisions.counts.stale}</span><span>有效决定 {data.decisions.counts.preserved}</span><span>未复查问题 {data.review.open_issue_count}</span></div>
   {data.mutation_busy&&<p>已有任务正在执行，请勿同时修改这个项目。</p>}
   <p>全片听审与审美验收仍需实际完成，文件已复制不代表这些检查已通过。</p>
   {data.decisions.pending.length>0&&<ul>{data.decisions.pending.map(n=><li key={n.key}><b>{n.state==='stale'?'来源已变化':'待处理'} · </b>{n.decision.text}{n.decision.truncated?'…':''}</li>)}</ul>}
   {data.decisions.pending_more&&<p>这里只显示前 4 项；完整列表可由接手的 Agent 分页读取。</p>}
   <details><summary>展开交接文本</summary><textarea readOnly rows={12} aria-label="可复制的项目交接文本" value={handoffText(data)}/></details>
  </div>}
 </section>;
}
