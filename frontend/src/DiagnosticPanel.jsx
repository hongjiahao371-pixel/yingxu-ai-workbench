import React,{useEffect,useRef,useState} from 'react';
const names={unreviewed:'尚未判断',needs_recheck:'依据变化，需重查',needs_fix:'已确认，待返修',deferred:'待复核，尚未解决',not_an_error:'已记录非错误依据',no_longer_detected:'当前检查不再检出',awaiting_check:'等待重新检查'};
const kinds={script_order_candidate:'口播顺序待核对',caption_term_candidate:'型号拼写待核对',caption_text_candidate:'字幕与文稿有差异',shot_product_candidate:'产品画面待核对',asr_text_difference:'剪后识别与字幕有差异',asr_repeat_candidate:'疑似重复口播',dark:'疑似黑帧',still:'长时间静止画面',flash:'疑似闪帧',jump:'疑似画面跳变'};
const clock=s=>Number.isFinite(s)?`${Math.floor(s/60)}:${(s%60).toFixed(2).padStart(5,'0')}`:'';
export default function DiagnosticPanel({project,api}){
 const [data,setData]=useState(null),[status,setStatus]=useState('actionable'),[history,setHistory]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const [offset,setOffset]=useState(0);
 const request=useRef(0);
 useEffect(()=>{request.current++;setData(null);setError('');setBusy(false);return()=>{request.current++}},[project.id]);
 const load=async(offset=0,filter=status,past=history)=>{
  setBusy(true);setError('');
  const current=++request.current;
  try{const value=await api('/agent/call',{method:'POST',body:{name:'diagnostic_read',arguments:{project_id:project.id,section:past?'history':'issues',status:past?'all':filter,offset,limit:5}}});if(current===request.current){setData(value);setStatus(filter);setHistory(past);setOffset(offset)}}catch(e){if(current===request.current)setError(e.message)}finally{if(current===request.current)setBusy(false)}
 };
 const summary=data?.summary;
 return <section className="agent-card diagnostic-panel" aria-label="问题处理清单">
  <div className="agent-heading"><h3>问题处理清单</h3><button className="button" disabled={busy} onClick={()=>load()}>{busy?'正在读取…':data?'刷新当前检查':'查看当前问题'}</button></div>
  <p className="agent-note">确认的问题需要实际返修；无法确认的保留原因。读过、记录过，都不等于修好。</p>
  {error&&<p role="alert" className="agent-error">{error}</p>}
  {data&&<>
   <p>检查于 r{data.revision} · 当前工程 r{project.revision}　待处理 {summary.actionable} 项 · 待复核 {summary.deferred} 项 · 检查待更新 {summary.checks_unavailable} 项</p>
   {data.revision!==project.revision&&<p className="agent-note">工程已修改，请刷新；下方是上一次读取的结果。</p>}
   <div className="agent-presets">{[['actionable','待处理'],['deferred','待复核'],['all','全部当前问题']].map(([value,label])=><button key={value} disabled={busy} aria-pressed={!history&&status===value} onClick={()=>load(0,value,false)}>{label}</button>)}<button disabled={busy} aria-pressed={history} onClick={()=>load(0,'all',true)}>旧问题记录</button></div>
   <p className="agent-note">{history?'历史记录':'当前筛选'}共 {data.total} 项；未列入候选不代表全片没有问题。</p>
   <div className="diagnostic-items">{data.items.map(row=><article key={row.id}>
    <div><strong>{kinds[row.candidate?.kind]||row.label||row.check}</strong><span>{names[row.status]||row.status}</span></div>
    {Number.isFinite(row.candidate?.start)&&<small>{clock(row.candidate.start)} – {clock(row.candidate.end)}</small>}
    <p>{row.candidate?.text||row.candidate?.detail||row.candidate?.note||'请核对对应检查依据'}</p>
    {row.candidate?.actual_term&&<p><b>当前字幕：</b>{row.candidate.actual_term}　<b>文稿型号：</b>{row.candidate.script_term}</p>}
    {row.candidate?.changes?.map((change,i)=><p key={i}><b>当前字幕：</b>{change.actual_fragment}　<b>文稿对应：</b>{change.script_fragment}</p>)}
    {row.candidate?.kind==='asr_text_difference'&&<p><b>字幕文字：</b>{row.candidate.expected_text||'（空）'}　<b>剪后识别：</b>{row.candidate.recognized_text||'（空）'}</p>}
    {row.candidate?.description_products&&<p><b>字幕提及：</b>{row.candidate.caption_products?.join('、')}　<b>素材描述提及：</b>{row.candidate.description_products.join('、')}（仍需核对实际画面）</p>}
    {(row.decision?.note||row.note)&&<p><b>处理说明：</b>{row.decision?.note||row.note}</p>}
    {(row.decision?.evidence||row.evidence)&&<p><b>判断依据：</b>{row.decision?.evidence||row.evidence}</p>}
    {row.decision_current===false&&<small>这是旧依据下的判断，需要重新核对。</small>}
   </article>)}</div>
   <div className="agent-presets">{offset>0&&<button className="button" disabled={busy} onClick={()=>load(Math.max(0,offset-5))}>上一页</button>}{data.next_offset!==null&&<button className="button" disabled={busy} onClick={()=>load(data.next_offset)}>下一页</button>}</div>
   {data.unavailable.map(row=><p className="agent-note" key={row.key}>待更新：{row.label}</p>)}
   <p className="agent-note">{data.scope}</p>
  </>}
 </section>
}
