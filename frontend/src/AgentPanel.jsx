import HandoffPanel from './HandoffPanel';
import React,{useEffect,useState} from 'react';
import {Sparkles,Play,Square,RefreshCw,CheckCircle2,ArrowUpRight} from 'lucide-react';
import './agent.css';
import AgentHistory from './AgentHistory';
import DiagnosticPanel from './DiagnosticPanel';
const states={running:'正在执行',review:'待验收',budget:'次数已用完',stopped:'已停止',error:'需要处理',interrupted:'运行已中断'};
export default function AgentPanel({project,busy,api,configured,model,initialGoal=''}){
 const [runs,setRuns]=useState([]),[selected,setSelected]=useState(''),[goal,setGoal]=useState(initialGoal),[scope,setScope]=useState('full'),[limit,setLimit]=useState(8),[vision,setVision]=useState(false),[extra,setExtra]=useState(4),[note,setNote]=useState(''),[error,setError]=useState(''),[working,setWorking]=useState(false);
 const [unlimited,setUnlimited]=useState(false),[resumeUnlimited,setResumeUnlimited]=useState(false);
 const [exportTarget,setExportTarget]=useState(false),[resumeExportTarget,setResumeExportTarget]=useState(false);
 const [destination,setDestination]=useState(''),[resumeDestination,setResumeDestination]=useState('');
 useEffect(()=>{let live=true;setRuns([]);setSelected('');const load=()=>api(`/projects/${project.id}/agent-runs`).then(r=>{if(live)setRuns(r)}).catch(e=>{if(live)setError(e.message)});load();const timer=setInterval(load,1600);return()=>{live=false;clearInterval(timer)}},[project.id]);
 const run=runs.find(r=>r.id===selected)||runs[0],active=runs.find(r=>r.status==='running');
 useEffect(()=>{setDestination('');setResumeDestination('');setExportTarget(false)},[project.id]);
 useEffect(()=>{setResumeDestination(run?.delivery_directory||'');setResumeUnlimited(run?.request_limit===null);setResumeExportTarget(run?.completion_target==='export')},[run?.id,run?.request_limit,run?.completion_target]);
 const action=async(fn)=>{setWorking(true);setError('');try{const r=await fn();setRuns(await api(`/projects/${project.id}/agent-runs`));if(r.id)setSelected(r.id)}catch(e){setError(e.message)}finally{setWorking(false)}};
 const usage=(run?.usage||[]).reduce((n,v)=>n+(v.total_tokens||0),0),unknown=(run?.usage||[]).some(v=>v.total_tokens==null)||(run?.usage||[]).length<(run?.requests||0);
 const savedProgress=[
  ['口播选段',(project.narration_draft?.takes||[]).length,'段草案'],
  ['分镜分配',Object.keys(project.storyboard?.assignments||{}).length,'段草案'],
  ['当前时间线',(project.scenes||[]).length,'个镜头'],
  ['当前版本导出',(project.exports||[]).filter(e=>e.revision===project.revision&&e.kind==='完整成片').length,'个完整视频']
 ];
 return <div className="agent-page">
  <section className="agent-hero"><div><span className="eyebrow">交给 Agent，过程看得见</span><h2>从一个目标，执行到可检查的结果。</h2><p>读取工程 → 调用工具 → 检查返回结果 → 继续修改。已完成的步骤和工程版本持续保存。</p></div><div className="agent-model"><Sparkles size={18}/><strong>{configured?model:'尚未配置模型'}</strong><span>使用你自己的 API</span></div></section>
  {error&&<div className="agent-error" role="alert">{error}</div>}
  <HandoffPanel project={project} api={api}/>
  <DiagnosticPanel project={project} api={api}/>
  <div className="agent-columns"><section className="agent-card"><h3>这次要完成什么</h3><label className="field"><span>剪辑目标</span><textarea rows="5" value={goal} onChange={e=>setGoal(e.target.value)} placeholder="例如：只优化参数标识，对齐两台音箱，保持已确认的口播和配乐；生成一段预览供我检查。"/></label>
   <div className="agent-presets">{[['labels','优化产品双行标识，对齐产品，保留声音与调色。修改后检查并生成前 8 秒预览。'],['inspect','检查现有工程的重复口播、试听时长和字幕问题。只报告真实发现，不修改工程。']].map(([s,t])=><button key={s} onClick={()=>{setScope(s);setGoal(t)}}>{s==='labels'?'只优化标识':'先检查工程'}</button>)}</div>
   <div className="agent-form-row"><label className="field"><span>允许修改的范围</span><select value={scope} onChange={e=>setScope(e.target.value)}><option value="full">完整剪辑</option><option value="labels">仅产品标识</option><option value="color">仅调色与增稳</option><option value="audio">仅配乐与音效设置</option><option value="inspect">只检查，不修改</option></select></label><label className="field"><span>本轮最多模型请求</span><input type="number" min="1" max="32" disabled={unlimited} value={limit} onChange={e=>setLimit(+e.target.value)}/></label></div>
   <label className="agent-check"><input type="checkbox" checked={unlimited} onChange={e=>setUnlimited(e.target.checked)}/>不设请求次数上限（可随时停止）</label>
   {scope==='full'&&<label className="agent-check"><input type="checkbox" checked={exportTarget} onChange={e=>setExportTarget(e.target.checked)}/>持续推进到完整导出（仍遵守次数上限和停止指令）</label>}
   <label className="agent-check"><input type="checkbox" checked={vision} onChange={e=>setVision(e.target.checked)}/>允许发送素材抽帧给已配置的视觉模型</label>
   {scope!=='inspect'&&<label className="field"><span>成片保存目录（可选）</span><input value={destination} onChange={e=>setDestination(e.target.value)} placeholder="例如 Z:/视频项目/成片"/><small>填写后允许 Agent 将通过检查的当前完整成片保存到这里；留空只保留工作台内导出。已有文件不会覆盖。</small></label>}
   <p className="agent-note">开始后会向配置的服务商发送必要文稿和工程信息。文字与视觉请求都记录用量；不设次数上限会持续使用 API，次数不等于金额。服务错误或连续工具失败仍会停止。</p>
   <button className="button primary" disabled={!configured||!goal.trim()||!!busy||!!active||working} onClick={()=>action(()=>api(`/projects/${project.id}/agent-runs`,{method:'POST',body:{instruction:goal,scope,request_limit:unlimited?null:limit,allow_vision:vision,completion_target:scope==='full'&&exportTarget?'export':'review',delivery_directory:scope==='inspect'?'':destination}}))}><Play size={16}/>开始连续执行</button>
   <p className="agent-note">Agent 使用工作台已有工具，不运行任意命令。原素材、已锁定镜头保留；运行时暂停该项目的手动修改。</p>
  </section><section className="agent-card agent-progress"><div className="agent-heading"><h3>执行记录</h3><select aria-label="选择 Agent 任务" value={run?.id||''} onChange={e=>setSelected(e.target.value)}><option value="" disabled>暂无任务</option>{runs.map(r=><option key={r.id} value={r.id}>{r.created} · {states[r.status]||r.status}</option>)}</select></div>
   {!run?<div className="agent-empty"><Sparkles size={30}/><h3>准备好了，再开始。</h3><p>可以先做一次工程检查，再逐步扩大修改范围。</p></div>:<>
    <div className="agent-status"><span className={'agent-badge '+run.status}>{states[run.status]||run.status}</span><strong>{run.request_limit===null?`已请求 ${run.requests} 次 · 不设次数上限`:`${run.requests} / ${run.request_limit} 次请求`}</strong><span>{usage?`${usage.toLocaleString()} tokens${unknown?'（部分统计）':''}`:'服务商尚未返回用量'}</span></div><p className="agent-run-goal">{run.instruction}</p><p>{run.message}</p>
    {run.delivery_directory&&<p className="agent-delivery-path">本任务成片目录：{run.delivery_directory}</p>}
    {run.completion_target==='export'&&<p className="agent-note">完成目标：当前工程完整导出。导出完成仍需检查画面和声音。</p>}
    <section className="agent-saved-progress" aria-label="已保存的工程进度"><div className="agent-saved-heading">当前工程 · r{project.revision}<span>随实际保存更新</span></div><dl>{savedProgress.map(([title,count,unit])=><div key={title}><dt>{title}</dt><dd><strong>{count}</strong><span>{unit}</span></dd></div>)}</dl><p>草案可能尚未应用或已需更新；数量不代表画面、声音已经验收。旧版本导出不计入当前版本。</p></section>
    {run.status==='running'?<button className="button" disabled={working} onClick={()=>action(()=>api(`/agent/runs/${run.id}/stop`,{method:'POST'}))}><Square size={14}/>停止后续执行</button>:<div className="agent-resume"><label className="field"><span>补充要求</span><textarea rows="2" value={note} onChange={e=>setNote(e.target.value)} placeholder="可选：指出还需要继续修改的地方"/></label>{run.scope!=='inspect'&&<label className="field"><span>继续任务的成片目录</span><input value={resumeDestination} onChange={e=>setResumeDestination(e.target.value)} placeholder="留空不复制；填写本机或共享盘的完整目录"/><small>只对继续执行生效，已复制文件保留。</small></label>}<label className="agent-check"><input type="checkbox" checked={resumeUnlimited} onChange={e=>setResumeUnlimited(e.target.checked)}/>继续时不设次数上限</label>{run.scope==='full'&&<label className="agent-check"><input type="checkbox" checked={resumeExportTarget} onChange={e=>setResumeExportTarget(e.target.checked)}/>继续推进到完整导出</label>}<div className="agent-form-row"><label className="field"><span>继续时追加请求次数</span><input type="number" min="1" max="32" disabled={resumeUnlimited} value={extra} onChange={e=>setExtra(+e.target.value)}/></label><button className="button" disabled={working||!!busy||!!active} onClick={()=>action(()=>api(`/agent/runs/${run.id}/resume`,{method:'POST',body:{...(resumeUnlimited?{request_limit:null}:{additional_requests:extra}),instruction:note,completion_target:run.scope==='full'&&resumeExportTarget?'export':'review',delivery_directory:run.scope==='inspect'?'':resumeDestination}}))}><RefreshCw size={15}/>继续此任务</button></div></div>}
    <div className="agent-events">{run.events.map((event,i)=><article key={i} className={event.kind}><span>{event.time.split(' ')[1]}</span><div><p>{event.text}</p>{event.url&&(event.kind==='audio'?<audio controls preload="none" src={event.url} aria-label="Agent 提取的实际音频"/>:<a href={event.url} target="_blank" rel="noreferrer"><img src={event.url} alt="Agent 抽取的实际画面"/></a>)}</div></article>)}</div>
    <AgentHistory projectId={project.id} run={run} api={api}/>
    {run.finish_checks&&<div className="agent-review"><CheckCircle2 size={17}/><div><p>检查结果读取 · r{run.finish_checks.revision}（当前 r{project.revision}）</p>{run.finish_checks.tasks.map(t=><p key={t.key}>{t.complete?'已读完':'待继续'} · {t.label}{Number.isInteger(t.total)?` · ${t.read}/${t.total} 条候选`:''}</p>)}<small>{run.finish_checks.scope}</small></div></div>}
    {run.finish_checks?.dispositions&&<div className="agent-review"><div><p>问题处理 · 待处理 {run.finish_checks.dispositions.actionable} 项 · 待复核 {run.finish_checks.dispositions.deferred} 项</p><small>上方“问题处理清单”可查看逐项依据；待复核仍为未解决。</small></div></div>}
    {run.finish_checks?.sequence_review&&<div className="agent-review"><div><p>连续镜头审阅 · {run.finish_checks.sequence_review.reviewed}/{run.finish_checks.sequence_review.total} 个镜头 · 待核对 {run.finish_checks.sequence_review.flagged_count??0} 处</p><small>每镜头前中后三帧、前一镜头尾帧与局部口播对照。覆盖完成不代表逐帧观看或声音听审通过。</small></div></div>}
    {run.workflow&&<div className="agent-review"><CheckCircle2 size={17}/><div><p>任务结束时的工程状态 · r{run.workflow.revision}（当前 r{project.revision}）</p>{run.workflow.next_steps?.map(s=><p key={s}>{s}</p>)}</div></div>}
    {!run.workflow&&run.check&&<div className="agent-review"><CheckCircle2 size={17}/><p>{run.check.ready_for_render?'当前结构检查通过；画面与声音仍需验收。':'还有待检查项目，请到精剪规范页面查看详情。'}</p></div>}
    {project.exports.length>0&&<a className="button" target="_blank" rel="noreferrer" href={`/api/projects/${project.id}/exports/${project.exports.at(-1).id}`}><ArrowUpRight size={15}/>查看最近导出 · r{project.exports.at(-1).revision}</a>}
   </>}
  </section></div>
 </div>
}
