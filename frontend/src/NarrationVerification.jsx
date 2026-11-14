import React,{useEffect,useRef,useState} from 'react';

const stamp=n=>`${Math.floor((n||0)/60).toString().padStart(2,'0')}:${((n||0)%60).toFixed(2).padStart(5,'0')}`;
export default function NarrationVerification({project,state,busy,call,job}){
 const [result,setResult]=useState(null),[page,setPage]=useState(0),[error,setError]=useState('');
 const player=useRef(null),until=useRef(null);
 useEffect(()=>{setPage(0);setResult(null)},[project.id,state.compiled?.id]);
 useEffect(()=>{let live=true;
  call('narration_read',{section:'verification_issues',offset:page*8,limit:8}).then(r=>{if(live){setResult(r);setError('')}}).catch(e=>live&&setError(e.message));
  return()=>{live=false};
 },[project.id,project.revision,state.compiled?.id,busy,page]);
 const listen=async(row)=>{if(!player.current)return;until.current=row.end+.35;player.current.currentTime=Math.max(0,row.start-.35);try{await player.current.play()}catch{setError('请先在播放器中加载音频，再重试。')}};
 return <section className="voice-card">
  <div className="voice-heading"><h3>检查实际剪后声音</h3><button className="button small" disabled={busy||!state.compiled_current} onClick={()=>job('narration_verify')}>重新识别精剪口播</button></div>
  <p>对实际生成的音轨重新识别，定位可能的重复与缺字。文字差异也可能来自识别错误，请在播放器中逐处核对。</p>
  {error&&<p role="alert" className="voice-error">{error}</p>}
  {!result?.current?<p>{result?.reason||'正在读取复核结果…'}</p>:<>
   <p role="status">{result.difference_count} 处文字差异 · {result.repeat_candidate_count} 处重复候选 · {result.script_text_to_check} 条文稿待核对</p>
   {state.compiled_current&&<audio key={state.compiled.id} ref={player} controls preload="metadata" src={state.compiled_url} onTimeUpdate={e=>{if(until.current!==null&&e.target.currentTime>=until.current){e.target.pause();until.current=null}}}/>}
   {result.items.map((row,i)=><article className="take-item" key={`${page}-${i}`}><div className="voice-heading"><b>{stamp(row.start)} — {stamp(row.end)}</b><button className="button small" onClick={()=>listen(row)}>回听这处</button></div>
    {row.kind==='asr_repeat_candidate'?<p>连续重复候选：{row.text}</p>:<><p>计划字幕：{row.expected_text||'（无对应文字）'}</p><p>剪后识别：{row.recognized_text||'（未识别出对应文字）'}</p></>}
    <p>{row.explanation}</p></article>)}
   {result.total>8&&<div className="voice-pagination"><button className="button small" disabled={!page} onClick={()=>setPage(n=>n-1)}>上一页</button><span>{page+1} / {Math.ceil(result.total/8)}</span><button className="button small" disabled={result.next_offset===null} onClick={()=>setPage(n=>n+1)}>下一页</button></div>}
   {!result.total&&<p>本次识别未发现文字差异，仍需回听型号尾字、停顿和剪接声。</p>}
  </>}
 </section>
}
