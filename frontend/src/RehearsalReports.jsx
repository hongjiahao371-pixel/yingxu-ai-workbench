import React,{useRef,useState} from 'react';
import {ChevronDown,FileInput,X} from 'lucide-react';
import {alignReports,groups,judgement,readRehearsal,score} from './rehearsal-utils.js';
import './rehearsal-reports.css';

function Mix({mix}){
 if(!mix)return <div className="rh-dim">未测</div>;
 return <div>
   <b>{mix.source==='model'?'模型建议':'本地参考'}</b>
   <div className={mix.passed?'rh-ok':'mt-warn'}>{mix.passed?'指标达标':'指标未达标'}</div>
   <div>{mix.before_lufs.toFixed(1)} → {mix.after_lufs.toFixed(1)} LUFS</div>
   <div>真峰值 {mix.true_peak_dbtp.toFixed(1)} dBTP</div>
 </div>;
}
function Category({reports,category,name}){
 const rows=reports.map(r=>r.cases.filter(x=>x.category===category));
 if(!rows[0].length)return <div className="rh-empty">{name}　未测</div>;
 return <details className="rh-category">
  <summary>{name}<span>两轮命中</span>
   {rows.map((rr,i)=>{
    const s=score(rr);
    const scoreLabel=s.complete?s.both+' / '+s.total:rr.some(x=>x.picks.some(Boolean))?'仅单轮':'未测';
    return <b key={i}>{scoreLabel}</b>;
   })}<ChevronDown size={14}/></summary>
  {rows[0].map((x,i)=><div className="rh-item" key={x.id}>
    <b>{x.prompt}</b>
    <div className="rh-grid">
     {rows.map((rr,k)=>{
      const row=rr[i],state=judgement(row);
      return <div key={k}><b className={state==='两轮命中'?'rh-ok':state==='未测'?'rh-dim':'mt-warn'}>{state}</b>
       <div>首轮 {row.picks[0]??'—'}　换序 {row.picks[1]??'—'}</div>
      </div>;
     })}
    </div>
    <div className="rh-dim">参考 {x.gold}　{x.reason}</div>
  </div>)}
 </details>;
}
export default function RehearsalReports(){
 const [reports,setReports]=useState([]),[error,setError]=useState(''),[loading,setLoading]=useState(false);
 const input=useRef(null);
 async function load(e){
  const files=Array.from(e.currentTarget.files);
  e.currentTarget.value='';
  if(!files.length)return;
  if(files.length+reports.length>2){setError('最多同时对照两份报告，请先移除已读的报告。');return}
  setLoading(true);setError('');
  try{
   const added=await Promise.all(files.map(readRehearsal));
   setReports(alignReports([...reports,...added]));
  }catch(err){setError(err.message)}
  finally{setLoading(false)}
 }
 function remove(i){
  setReports(reports.filter((_,k)=>k!==i));setError('');
 }
 return <details className="rh-review">
  <summary><FileInput size={15}/>实拍复核<span>本机对照 · {reports.length}/2</span><ChevronDown size={14}/></summary>
  <p>导入同一组实拍测试报告，每份最多 1 MB。对照只在本机进行，不上传、不保存，也不调用模型。</p>
  <input ref={input} type="file" hidden multiple accept=".json,application/json" aria-label="选择实拍复核报告" onChange={load} disabled={loading||reports.length===2}/>
  {reports.length<2&&<button type="button" className="button small" disabled={loading} onClick={()=>input.current.click()}>
   <FileInput size={13}/>{loading?'读取中…':reports.length?'添加对照报告':'导入本地 JSON'}
  </button>}
  {error&&<p role="alert" className="mt-warn">{error}</p>}
  {reports.length>0&&<>
   <div className="rh-grid rh-head" aria-live="polite">
    {reports.map((r,i)=><div key={i}>
     <button type="button" disabled={loading} aria-label={'移除第 '+(i+1)+' 份报告'} onClick={()=>remove(i)}><X size={14}/></button>
     <b>{r.model}</b><div className="rh-ok">{r.method==='measured'?'含测量辅助':'纯视觉'}</div>
     <div className="rh-dim">{r.created}</div><div>{r.requests} 次请求</div>
     {r.incomplete&&<div className="mt-warn">测试未完成</div>}
    </div>)}
   </div>
   {reports.some(r=>r.method==='measured')&&<div className="rh-dim">含测量辅助的调色题额外提供了局部色块的 RGB 读数，纯视觉只提供题面和画面。</div>}
   <div className="rh-dim">两轮都选中参考答案才计入命中。横线表示未测或无法确定。</div>
   {Object.entries(groups).map(([k,name])=><Category key={k} reports={reports} category={k} name={name}/>)}
   <details className="rh-category">
    <summary>混音<span>本机复测</span><ChevronDown size={14}/></summary>
    <div className="rh-grid">{reports.map((r,i)=><Mix key={i} mix={r.mix}/>)}</div>
    <div className="rh-dim">响度与真峰值只反映电平。配乐是否合适、口播是否清楚，还需试听。</div>
   </details>
  </>}
  <div className="rh-help">要生成报告，在工作台目录运行<br/><code>python yingxu_rehearsal.py --help</code> 查看用法。</div>
 </details>;
}
