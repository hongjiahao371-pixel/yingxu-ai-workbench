import React,{useEffect,useState} from 'react';
import './delivery.css';
import ExportDiagnostics from './ExportDiagnostics';

const stages={editing:'剪辑中',ready_to_render:'可以导出',exported:'当前版本已导出',technically_checked:'文件检查通过',copied:'已复制到成片目录'};
export default function DeliveryPanel({project,busy,api}){
 const [workflow,setWorkflow]=useState(null),[eid,setEid]=useState(''),[check,setCheck]=useState(null),[working,setWorking]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState('');
 const [time,setTime]=useState(0),[seconds,setSeconds]=useState(5),[sample,setSample]=useState(null),[category,setCategory]=useState('visual'),[note,setNote]=useState(''),[issueId,setIssueId]=useState(''),[resolution,setResolution]=useState(''),[destination,setDestination]=useState('');
 const entries=project.exports,entry=entries.find(e=>e.id===eid),issue=workflow?.open_issues.find(i=>i.id===issueId);
 const call=(name,args={})=>api('/agent/call',{method:'POST',body:{name,arguments:{project_id:project.id,...args}}});
 const refresh=()=>call('workflow_read').then(setWorkflow);
 useEffect(()=>{setCheck(null);setSample(null);setError('');setMessage('');setIssueId('');setEid(entries.filter(e=>e.revision===project.revision&&e.kind==='完整成片').at(-1)?.id||entries.at(-1)?.id||'');refresh().catch(e=>setError(e.message))},[project.id,project.revision,entries.length]);
 useEffect(()=>{setSample(null);setCheck(null);setTime(0)},[eid]);
 useEffect(()=>{setDestination('');setNote('');setResolution('')},[project.id]);
 const act=async(fn)=>{setWorking(true);setError('');setMessage('');try{await fn();await refresh()}catch(e){setError(e.message)}finally{setWorking(false)}};
 const inspect=kind=>act(async()=>{const result=await call(kind==='frame'?'inspect_frame':'sound_audition',kind==='frame'?{export_id:eid,seconds:Number(time)}:{source:'export',export_id:eid,start:Number(time),seconds:Number(seconds)});const media=kind==='frame'?result.frame:result.audio;setSample({kind,export_id:eid,id:result.evidence_id,url:`data:${media.mimeType};base64,${media.data}`,time:Number(time)});setCheck(null)});
 const report=()=>act(async()=>{await call('review_update',{expected_revision:project.revision,expected_review_revision:workflow.review_revision,action:'report',export_id:eid,category,start:Number(time),end:Math.min(entry.duration,Number(time)+(category==='audio'?Number(seconds):0)),note});setNote('');setCheck(null);setMessage('问题已登记。修订导出后，提取对应画面或声音再复查。')});
 const resolve=()=>act(async()=>{await call('review_update',{expected_revision:project.revision,expected_review_revision:workflow.review_revision,action:'resolve',export_id:eid,issue_id:issueId,evidence_id:sample.id,note:resolution});setResolution('');setIssueId('');setCheck(null);setMessage('已记录这处问题的复查结论。')});
 const result=check||(workflow?.latest_export?.id===eid?workflow.delivery_check:null),disabled=busy||working;
 const compatible=sample?.export_id===eid&&entry?.revision===project.revision&&(!issue||issue.category==='content'||(issue.category==='audio'?sample.kind==='audio':sample.kind==='frame'));
 return <section className="delivery-panel editorial-card">
  <div className="editorial-section-head"><div><span className="eyebrow">交付与复查</span><h2>{stages[workflow?.stage]||'正在读取工程状态…'}</h2></div><button className="button" disabled={disabled} onClick={()=>act(refresh)}>刷新状态</button></div>
  <p>按实际工程版本和文件检查显示进度。复制完成不等于已经通过客户验收。</p>
  {error&&<p className="editorial-error" role="alert">{error}</p>}{message&&<p role="status">{message}</p>}
  {workflow?.next_steps.length>0&&<ol className="delivery-next">{workflow.next_steps.map(s=><li key={s}>{s}</li>)}</ol>}
  {entries.length>0?<>
   <div className="delivery-fields"><label>检查哪个导出<select aria-label="检查哪个导出" value={eid} onChange={e=>setEid(e.target.value)}>{entries.slice().reverse().map(e=><option key={e.id} value={e.id}>{e.name} · r{e.revision}{e.revision!==project.revision?'（旧版本）':''}</option>)}</select></label><button className="button primary" disabled={disabled||!entry} onClick={()=>act(async()=>setCheck(await call('delivery_check',{export_id:eid})))}>{working?'正在处理…':'核对当前成片文件'}</button></div>
   {result&&<div className="delivery-result"><strong>{result.can_copy?'版本与文件检查通过':'还有需要处理的项目'}</strong>{result.blockers?.length>0&&<ul>{result.blockers.map(s=><li key={s}>{s}</li>)}</ul>}<p>已提取 {result.extracted_frames||0} 个画面、{result.extracted_audio_spans||0} 段声音。提取记录不能代替实际观看和回听。</p></div>}
   <ExportDiagnostics project={project} entry={entry} busy={disabled} api={api}/>
   <details><summary>检查画面、声音并跟进问题（{workflow?.open_issues.length||0} 项待复查）</summary>
    <div className="delivery-fields"><label>导出内位置 / 秒<input aria-label="复查位置秒" type="number" min="0" step=".1" max={Math.max(0,(entry?.duration||1)-.05)} value={time} onChange={e=>{setTime(e.target.value);setSample(null)}}/></label><label>声音片段长度 / 秒<input type="number" min=".1" max="30" step=".1" value={seconds} onChange={e=>{setSeconds(e.target.value);setSample(null)}}/></label></div>
    <div className="editorial-actions"><button className="button" disabled={disabled||!entry} onClick={()=>inspect('frame')}>查看这一帧</button><button className="button" disabled={disabled||!entry} onClick={()=>inspect('audio')}>提取声音回听</button><a className="button" target="_blank" rel="noreferrer" href={`/api/projects/${project.id}/exports/${eid}`}>打开完整视频</a></div>
    {sample&&(sample.kind==='frame'?<img className="delivery-frame" src={sample.url} alt={`实际导出 ${sample.time} 秒画面`}/>:<audio controls src={sample.url} aria-label="交付复查声音"/>)}
    <div className="delivery-columns"><div><h3>登记新问题</h3><label>问题类型<select value={category} onChange={e=>setCategory(e.target.value)}><option value="visual">画面</option><option value="audio">声音</option><option value="content">内容与叙述</option></select></label><label>具体发现<textarea value={note} onChange={e=>setNote(e.target.value)} placeholder="例如：该处标识盖住了产品接口"/></label><button className="button" disabled={disabled||!workflow||note.trim().length<2||!entry} onClick={report}>保存问题</button></div>
     <div><h3>复查已登记问题</h3><label>选择待复查问题<select value={issueId} onChange={e=>{setIssueId(e.target.value);setResolution('')}}><option value="">请选择</option>{workflow?.open_issues.map(i=><option key={i.id} value={i.id}>r{i.export_revision} · {i.start.toFixed(2)} 秒 · {i.note}</option>)}</select></label>{issue&&<p>{issue.state==='needs_recheck'?'工程已改版，需要重新检查。':''}{issue.note}</p>}<label>实际观看 / 回听后的结论<textarea value={resolution} onChange={e=>setResolution(e.target.value)} placeholder="说明本次检查的位置与结果。改版后时间有移动，也请写明。"/></label><button className="button" disabled={disabled||!issue||!compatible||resolution.trim().length<2} onClick={resolve}>我已复查此处，记录结论</button><p>需先提取当前版本对应画面或音频。改动工程后，旧版本的复查记录会重新列为待查。</p></div></div>
   </details>
   <div className="delivery-fields"><label>成片保存目录<input aria-label="成片保存目录" value={destination} onChange={e=>setDestination(e.target.value)} placeholder="填写本机或共享盘的完整目录"/></label><button className="button primary" disabled={disabled||!result?.can_copy||!destination.trim()} onClick={()=>act(async()=>{const r=await call('deliver_export',{export_id:eid,destination:destination.trim()});setMessage('已复制并校验：'+r.path)})}>复制成片并校验</button></div>
  </>:<p>完成当前版本导出后，可以核对文件、登记问题和复制成片。</p>}
  {workflow?.deliveries.length>0&&<details><summary>本版本的交付记录</summary>{workflow.deliveries.map(d=><p className="delivery-path" key={d.path}>{d.created} · {d.path}</p>)}</details>}
 </section>
}
