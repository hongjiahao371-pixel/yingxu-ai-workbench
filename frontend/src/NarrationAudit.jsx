import React,{useState,useRef,useEffect} from 'react';
import {Play,ClipboardCheck} from 'lucide-react';
import './narration-audit.css';

const stamp=n=>`${Math.floor(n/60).toString().padStart(2,'0')}:${(n%60).toFixed(2).padStart(5,'0')}`;
const status={exact_text_match:'文字已匹配',text_not_matched:'待核对',duplicate_selected_text:'选段文字重复',intentional_repeat:'已说明有意重复'};

export default function NarrationAudit({state,dirty,busy,call,listen}){
 const [basis,setBasis]=useState(state.draft&&state.draft.id!==state.compiled?.plan_id?'draft':'compiled');
 const [result,setResult]=useState(null),[offset,setOffset]=useState(0),[loading,setLoading]=useState(false),[error,setError]=useState('');
 const serial=useRef(0);
 useEffect(()=>()=>{serial.current++},[]);
 useEffect(()=>{serial.current++;setResult(null);setError('');setLoading(false)},[dirty]);
 const read=async(next=0)=>{const request=++serial.current;setLoading(true);setError('');try{
  const r=await call('narration_read',{section:'audit',basis,offset:next,limit:12});
  if(request===serial.current){setResult(r);setOffset(next)}
 }catch(e){if(request===serial.current)setError(e.message)}finally{if(request===serial.current)setLoading(false)}};
 const pieces=rows=><div className="audit-source-links">{(rows||[]).map((s,i)=><button key={i} className="button small" onClick={()=>listen(s.start,s.end)} aria-label={`回听原音 ${stamp(s.start)} 至 ${stamp(s.end)}`}><Play size={13}/>{stamp(s.start)} — {stamp(s.end)}</button>)}</div>;
 return <section className="voice-card narration-audit">
  <div className="voice-heading"><h3>文稿与保留口播对照</h3><button className="button" disabled={busy||dirty||loading||!(state.draft||state.compiled)} onClick={()=>read(0)}><ClipboardCheck size={16}/>{loading?'正在对照…':'检查文稿覆盖'}</button></div>
  <p>查找疑似漏句和重复选段。文字一致不代表发音正确，未匹配也可能是口语改写或识别差异；请回听对应原音。</p>
  <label className="audit-basis">检查哪一版<select value={basis} disabled={loading||dirty} onChange={e=>{serial.current++;setBasis(e.target.value);setResult(null);setError('')}}>
   {state.draft&&<option value="draft">已保存的选段草案</option>}
   {state.compiled&&<option value="compiled">已生成的精剪口播</option>}
   {!(state.draft||state.compiled)&&<option value="compiled">尚未保存选段</option>}
  </select></label>
  {dirty&&<p className="audit-notice">选段有未保存修改。保存后再检查，以免把旧方案当作当前结果。</p>}
  {error&&<p role="alert" className="voice-error">{error}</p>}
  {result&&!dirty&&<>
   {!result.available?<p className="audit-notice">{result.reason}</p>:<>
    <div className="audit-counts"><span><b>{result.counts.text_matched}</b>文字已匹配</span><span><b>{result.counts.text_to_check}</b>文稿句待核对</span><span><b>{result.counts.duplicate_selections}</b>重复选段</span><small>{result.basis==='compiled'?'精剪口播':'已保存草案'} · 版本 {result.revision}</small></div>
    {!result.counts.script_lines&&<p className="audit-notice">尚未填写文稿，本次只能检查保留选段的文字重复。</p>}
    <div className="audit-rows">{result.items.map((r,i)=><article key={`${offset}-${i}`}>
     <div className="audit-row-heading"><span className={`audit-status ${r.status}`}>{status[r.status]}</span><small>{r.kind==='script_line'?`文稿句 ${r.line_number}`:`${r.first_take_id} / ${r.take_id}`}</small></div>
     <p className="audit-original">{r.text}</p>
     {r.kind==='repeat'?<>{r.intentional&&<p>保留理由：{r.reason}</p>}{pieces(r.source_segments)}</>:<>
      {r.matches.map((m,j)=><div key={j}><small>精剪位置 {stamp(m.start)} — {stamp(m.end)} · 下方回听原音</small>{pieces(m.source_segments)}</div>)}
      {r.more_matches&&<p>还有更多文字匹配，需进一步核对是否有意重复。</p>}
      {!!r.candidates.length&&<details><summary>查看相似字幕和对应原音</summary>{r.candidates.map((c,j)=><div className="audit-candidate" key={j}><p>{c.text}</p>{pieces(c.source_segments)}</div>)}</details>}
      {!r.matches.length&&!r.candidates.length&&<p>没有找到可靠的文字候选，请回查原始口播内容。</p>}
     </>}
    </article>)}</div>
    {result.total>12&&<div className="voice-pagination"><button className="button small" disabled={!offset||loading} onClick={()=>read(offset-12)}>上一页</button><span>{Math.floor(offset/12)+1} / {Math.ceil(result.total/12)}</span><button className="button small" disabled={result.next_offset===null||loading} onClick={()=>read(result.next_offset)}>下一页</button></div>}
   </>}
  </>}
 </section>
}
