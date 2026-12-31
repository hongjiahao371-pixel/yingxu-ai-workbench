import React,{useEffect,useRef,useState} from 'react';
import {ScanLine,Focus,LoaderCircle} from 'lucide-react';
import {clockTime} from './picture-check-utils.js';
import {probeBox,probeChoices,probeRequest,probePlayback} from './probe-utils.js';
import {Moment} from './CraftReview.jsx';

function ProbeResults({project,choice,result}){
 const [target,open]=useState(null);
 const rendered=choice.source==='export';
 const rows=rendered?result.flags:result.windows;
 const {start,end}=result.timing;
 return <>
   <p role="status" className="rr-probe-status">
     <strong>抽样 {result.samples} 帧</strong>
     {rendered?'覆盖区间内有 '+result.cuts+' 个剪点，'+rows.length+' 条提示':
       '原片 '+clockTime(start)+' – '+clockTime(end)+' · '+rows.length+' 个区间'}
   </p>
   {result.notes.map((note,i)=><p key={i}>{note}</p>)}
   {!rows.length?<p className="dr-warning">{result.samples&&rendered?
     '本次抽样未标出疑点，仍需回放核对动作与转场。':'没有足够的画面记录，请手动回看。'}</p>:<>
     <small>{rendered?'左侧时间为导出文件内时码。':'左侧时间为原片时码，分值仅供比较技术质量。'}点击右侧时间线时码回看。</small>
     <ol className="rr-probe-list">
       {rows.map((row,i)=>{
         const at=rendered?row.at:Math.max(start,row.start);
         const clip=probePlayback(project,choice,result,at);
         const box=probeBox(row.subject);
         const label=rendered?row.kind:row.phase;
         return <li key={i}>
           <div className="dr-line">
             <span className={rendered?'dr-warning':'dr-review'}>{label}　<time>{clockTime(at)}{!rendered&&' – '+clockTime(Math.min(end,row.end))}</time></span>
             {clip&&<button className="rr-locate" onClick={()=>open({clip,name:label,text:row.detail})}
               aria-label={'回看'+label+'，时间线 '+clockTime(clip.seconds)}>
               <Focus size={13}/>{rendered?'成片':'原片'} · {clockTime(clip.seconds)}
             </button>}
           </div>
           <div className="rr-probe-info">
             {!rendered&&<>{box&&<span className="rr-probe-map" aria-label="主要变化区域" role="img"><i style={box}/></span>}
               <b>{Math.round(row.quality)} / 100</b></>}
             <p>{row.detail}</p>
           </div>
         </li>;
       })}
     </ol>
   </>}
   {target&&<Moment target={target} dismiss={()=>open(null)}/>}
 </>;
}

function ProbeAction({project,api,choice,busy}){
 const [result,setResult]=useState(null),[error,setError]=useState(''),[running,setRunning]=useState(false);
 const pending=useRef(null);
 useEffect(()=>()=>pending.current?.abort(),[]);
 async function run(){
   if(busy||pending.current)return;
   const request=new AbortController();
   pending.current=request;
   setError('');setRunning(true);setResult(null);
   try{
     const data=await probeRequest(api,project,choice,request.signal);
     if(!request.signal.aborted)setResult(data);
   }catch(e){
     if(!request.signal.aborted)setError(e.message||'无法抽样，请稍后重试。');
   }finally{
     pending.current=null;
     if(!request.signal.aborted)setRunning(false);
   }
 }
 return <>
   <button className="button small rr-probe-go" disabled={busy||running} onClick={run}>
     {running?<LoaderCircle size={14} className="spin"/>:<ScanLine size={14}/>}
     {running?'本地抽样中…':result?'重新抽样':'开始抽样'}
   </button>
   <div className="rr-probe-body" aria-busy={running}>
     {error&&<p role="alert" className="dr-error">{error}</p>}
     {result&&<ProbeResults project={project} choice={choice} result={result}/>}
   </div>
 </>;
}

export default function VisualProbe({project,api,busy}){
 const [mode,setMode]=useState('scene'),[selected,select]=useState({});
 const choices=probeChoices(project);
 const source=choices[mode].length?mode:choices.scene.length?'scene':'export';
 const items=choices[source];
 const item=items.find(c=>c.id===selected[source])||items[0];
 if(!item)return null;
 return <details className="rr-probe">
   <summary>画面抽样　<small>查看原片动作和构图，复查成片剪点</small></summary>
   <div className="dr-line">
     <div className="dr-filters" role="group" aria-label="抽样来源">
       {['scene','export'].map(kind=><button key={kind} disabled={!choices[kind].length}
         aria-pressed={source===kind} onClick={()=>setMode(kind)}>
         {kind==='scene'?'原片镜头':'导出画面'} <b>{choices[kind].length}</b></button>)}
     </div>
     <small>本机读取当前版本，不改动剪辑。抽样不能确认动作含义。</small>
   </div>
   <div className="rr-probe-input">
     <select aria-label="选择抽样视频" value={item.id} onChange={e=>select({...selected,[source]:e.target.value})}>
       {items.map(c=><option key={c.id} value={c.id}>{c.label}</option>)}
     </select>
     <ProbeAction key={[project.id,project.revision,source,item.id].join(':')} project={project} choice={item} api={api} busy={busy}/>
   </div>
 </details>;
}
