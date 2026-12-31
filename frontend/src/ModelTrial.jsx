import React,{useState} from 'react';
import {ClipboardCheck,ChevronDown,Download} from 'lucide-react';
import './model-trial.css';
import RehearsalReports from './RehearsalReports.jsx';

const HISTORY='yingxu.trial.v1';
const names={pass:'通过',skipped:'未测',invalid:'调用无效',receipt:'回执不符',mismatch:'读图不符',error:'未完成'};
function valid(r){
 return r&&r.version==='cut-1'&&typeof r.model==='string'&&typeof r.checked_at==='string'&&Array.isArray(r.scores)&&r.scores.every(Number.isInteger)&&
   Array.isArray(r.cases)&&r.cases.length<=8&&r.cases.every(x=>x&&['line','name','expected','first','second'].every(k=>typeof x[k]==='string'))&&
   typeof r.error==='string'&&typeof r.tools==='string'&&typeof r.visual==='string'&&Number.isFinite(r.seconds)&&Number.isFinite(r.requests);
}
function history(){
 try{const data=JSON.parse(localStorage.getItem(HISTORY));return Array.isArray(data)?data.filter(valid).slice(0,8):[]}catch{return []}
}
function save(r){
 const a=document.createElement('a');
 a.href=URL.createObjectURL(new Blob([JSON.stringify(r,null,2)],{type:'application/json'}));
 a.download='映序_模型检查_'+r.checked_at.replace(/[^0-9]/g,'')+'.json';
 a.click();setTimeout(()=>URL.revokeObjectURL(a.href),25000);
}
function n(r){return r.cases.filter(x=>x.correct).length}
export default function ModelTrial({saved,draft,api,testing,setTesting}){
 const [runs,setRuns]=useState(history),[index,choose]=useState(0),[visual,setVisual]=useState(false);
 const [busy,working]=useState(false),[fail,report]=useState(''),[confirm,ask]=useState(false);
 const dirty=!!draft.api_key||Object.keys({...draft,...saved}).some(k=>!['api_key','has_key'].includes(k)&&draft[k]!==saved[k]);
 const r=runs[index],include=visual&&!!saved.vision;
 const canRun=!dirty&&saved.model?.trim()&&!testing;
 async function check(){
   if(!canRun||!confirm)return;
   report('');working(true);setTesting(true);ask(false);
   try{
     const result=await api('/provider/edit-check',{method:'POST',body:{expected:[saved.base_url,saved.model,saved.vision_model??null],visual:include,confirm:true}});
     if(!valid(result))throw Error('结果格式异常，未写入历史。');
     const rows=[result,...runs].slice(0,8);
     setRuns(rows);choose(0);
     try{localStorage.setItem(HISTORY,JSON.stringify(rows))}catch{report('浏览器无法保存历史，可下载本次结果。')}
   }catch(e){report(e.message)}finally{working(false);setTesting(false)}
 }
 function clear(){
   try{localStorage.removeItem(HISTORY);setRuns([]);choose(0)}catch{report('浏览器无法清除记录。')}
 }
 return <details className="mt-test" onToggle={e=>{if(!e.currentTarget.open)ask(false)}}>
   <summary><ClipboardCheck size={16}/>剪辑能力检查 <span>{runs.length?'最近 '+runs.length+' 次':'换模型前试一试'}</span><ChevronDown size={15}/></summary>
   <p>用 8 道样题各选两遍，交换候选顺序，再检查工具调用与回执。只发送内置题目，可选随机色块图。不会读取工程素材或执行剪辑。</p>
   <div className="mt-model">剪辑模型　<b>{saved.model||'未设置'}</b>
   {saved.vision&&<label><input type="checkbox" checked={visual} disabled={testing} onChange={e=>{setVisual(e.target.checked);ask(false)}}/>同时检查读图　{saved.vision_model||saved.model}</label>}</div>
   {dirty||!saved.model?<p className="mt-warn">请先保存模型设置，再打开检查。</p>:null}
   {confirm&&canRun?<div className="mt-confirm"><p>将向已保存的服务发送最多 {include?5:4} 次请求，可能产生费用。不会自动重试。</p>
      <button className="button small primary" onClick={check}>确认开始检查</button><button className="button small" onClick={()=>ask(false)}>取消</button></div>:
     <button className="button small" disabled={!canRun} onClick={()=>ask(true)}>{busy?'正在检查，请稍候…':'检查当前模型'}</button>}
   {fail&&<p className="mt-warn" role="alert">{fail}</p>}
   {r&&<><div className="mt-title"><b>同题对照</b><small>本机浏览器保留最近 8 次</small></div>
    <div className="mt-history">
      <div><span>模型</span><span>两轮命中</span><span>工具</span><span>看图</span></div>
      {runs.map((v,i)=><button key={v.checked_at+i} aria-pressed={i===index} onClick={()=>choose(i)}>
       <span title={v.model}>{v.model}<small>{v.checked_at.slice(5,16)}</small></span>
       <span>{v.scores.map(x=>x+'/8').join(' · ')||'未完成'}</span><span>{names[v.tools]}</span><span>{names[v.visual]}</span>
      </button>)}
    </div>
    <div className="mt-current">
     <small>{r.requests} 次请求 · {r.seconds} 秒{r.vision_model?' · 视觉 '+r.vision_model:''}</small>
     {r.error&&<p className="mt-warn">{r.error}</p>}
     {!!r.cases.length&&<>
      <b>两轮均符合参考选镜　{n(r)} / 8</b>
      <p>{r.cases.some(x=>!x.consistent)?'换序后选镜有变化。建议逐句绑定镜头编号，优先复核下方标出的内容。':n(r)===8?'本次两轮选择均稳定。请再用真实工程试剪。':'有题目两次都选偏了，请核对对应画面证据。'}</p>
      <div className="mt-cases">{[...r.cases].sort((a,b)=>Number(a.correct)-Number(b.correct)).map(x=><details key={x.name}>
        <summary className={x.correct?'':'mt-warn'}>{x.name}<span>{x.correct?'两轮通过':x.consistent?'两次选偏':'换序不一致'}</span><ChevronDown size={13}/></summary>
        <p>{x.line}</p><div>首轮　{x.first}</div><div>换序　{x.second}</div><div>参考　{x.expected}</div>
       </details>)}</div></>}
      {r.tools!=='pass'&&<p className="mt-warn">连续工具调用尚未验证。请先检查模型是否支持工具与回执。</p>}
      <p>{r.visual==='pass'?'看图只验证颜色和位置。':'未验证读图能力。'}本检查不评价运动、听感和完整成片质量。</p>
      <button className="button small" onClick={()=>save(r)}><Download size={13}/>下载本次结果</button>
      <button className="button small" onClick={clear} disabled={testing}>清空本机记录</button>
    </div></>}
   <RehearsalReports/>
 </details>
}
