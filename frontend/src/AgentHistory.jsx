import React,{useEffect,useState} from 'react';
const requirementText=text=>{try{const v=JSON.parse(text);return typeof v.goal==='string'?v.goal:text}catch{return text}};

export default function AgentHistory({projectId,run,api}){
 const [open,setOpen]=useState(false),[section,setSection]=useState('steps'),[offset,setOffset]=useState(0),[page,setPage]=useState(null),[detail,setDetail]=useState(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const load=args=>api('/agent/call',{method:'POST',body:{name:'agent_history_read',arguments:{project_id:projectId,run_id:run.id,...args}}});
 useEffect(()=>{setOffset(0);setDetail(null);setPage(null);setError('')},[run.id,section]);
 useEffect(()=>{if(!open)return;let live=true;setBusy(true);load({section,offset}).then(r=>{if(live){setPage(r);setError('')}}).catch(e=>{if(live)setError(e.message)}).finally(()=>{if(live)setBusy(false)});return()=>{live=false}},[open,run.id,section,offset,run.status]);
 const show=async(step,part,position=0)=>{setBusy(true);setError('');try{setDetail(await load({section:part,step,char_offset:position,char_limit:6000}))}catch(e){setError(e.message)}finally{setBusy(false)}};
 return <details className="agent-history" open={open} onToggle={e=>setOpen(e.currentTarget.open)}><summary>完整执行记录 · 已保存 {run.checkpoints?.length||0} 次上下文整理</summary>
  <p className="agent-note">原始要求和工具结果保存在本机。整理记录不额外调用模型；以下旧记录不代表当前工程状态。</p>
  <label className="field"><span>查看内容</span><select value={section} onChange={e=>setSection(e.target.value)}><option value="steps">工具步骤</option><option value="requirements">用户要求</option><option value="checkpoints">上下文整理</option></select></label>
  {error&&<p role="alert" className="agent-error">{error}</p>}
  {busy&&<p>正在读取记录…</p>}
  <div className="agent-history-list">{page?.items?.map(row=><article key={row.index}>
   {section==='steps'?<><strong>#{row.index+1} · {row.tool} · {row.succeeded?'成功':'未成功'} · r{row.revision}</strong><div><button disabled={busy} onClick={()=>show(row.index,'arguments')}>调用参数</button><button disabled={busy} onClick={()=>show(row.index,'result')}>完整结果</button></div></>:section==='requirements'?<><strong>要求 {row.index+1}</strong><p>{requirementText(row.text)}</p></>:<><strong>整理 {row.index+1} · r{row.revision}</strong><p>已保留 {row.steps} 个工具步骤；{row.before_chars} → {row.after_chars} 字符</p><button disabled={busy} onClick={()=>show(row.index,'context')}>查看整理前的记录</button></>}
  </article>)}</div>
  {page?.total===0&&<p>暂无此类记录。较早版本的任务可能没有逐步存档。</p>}
  <div className="agent-history-nav"><button disabled={busy||offset===0} onClick={()=>setOffset(Math.max(0,offset-(section==='requirements'?3:6)))}>上一页</button><span>{page?.total||0} 项</span><button disabled={busy||page?.next_offset==null} onClick={()=>setOffset(page.next_offset)}>下一页</button></div>
  {detail&&<section><h4>记录原文 · 步骤 {detail.step+1} · {detail.section}</h4><pre>{detail.text}</pre><div className="agent-history-nav"><button onClick={()=>setDetail(null)}>关闭原文</button>{detail.next_char_offset!=null&&<button disabled={busy} onClick={()=>show(detail.step,detail.section,detail.next_char_offset)}>继续读取后文</button>}</div></section>}
 </details>
}
