import React,{useEffect,useRef,useState} from 'react';
import './source-review.css';

const clock=t=>`${Math.floor(t/60)}:${(t%60).toFixed(3).padStart(6,'0')}`;
const verdict={suitable:'可进入替换预检',mismatch:'需要另选区间',uncertain:'仍需核对'};

export default function CandidateReviewPanel({project}){
 const [data,setData]=useState(null),[selected,setSelected]=useState(''),[error,setError]=useState(''),[loading,setLoading]=useState(false),[offset,setOffset]=useState(0);
 const generation=useRef(0),video=useRef(null);
 useEffect(()=>{generation.current++;setData(null);setSelected('');setLoading(false);setError('');return()=>{generation.current++}},[project.id,project.revision]);
 const load=async(next=0)=>{
  const id=++generation.current;setLoading(true);setError('');
  try{
   const r=await fetch('/api/agent/call',{method:'POST',headers:{'X-Workbench':'1','Content-Type':'application/json'},body:JSON.stringify({name:'shot_candidate_read',arguments:{project_id:project.id,offset:next,limit:10}})});
   const value=await r.json();if(!r.ok)throw new Error(value.detail||'读取失败');
   if(id===generation.current){setData(value);setOffset(next);setSelected(value.items[0]?.packet_id||'')}
  }catch(e){if(id===generation.current)setError(e.message)}finally{if(id===generation.current)setLoading(false)}
 };
 const packet=data?.items.find(p=>p.packet_id===selected),asset=project.assets.find(a=>a.id===packet?.arguments.asset_id);
 const seek=t=>{if(video.current)video.current.currentTime=t};
 return <section className="an-card source-review candidate-review">
  <header><div><h3>候选剪点复核</h3><p className="an-note">查看 Agent 为具体口播检查过的原片区间、入出点及风险时刻。检查记录不等于成片验收。</p></div><button className="an-btn" disabled={loading} onClick={()=>load()}>读取候选检查</button></header>
  {error&&<p role="alert" className="source-error">{error}</p>}
  {data&&<><p className="an-note">当前版本 {data.total} 个有效检查 · {data.stale_packets} 个旧检查已失效</p>
   {data.total===0&&<p>让 Agent 先定位原片，再检查拟替换的精确区间；这里不会自动改动时间线或调用模型。</p>}
   <label>候选区间<select aria-label="候选区间" value={selected} onChange={e=>setSelected(e.target.value)}>{data.items.map(p=><option key={p.packet_id} value={p.packet_id}>{clock(p.context.timeline_start)} · {p.target} · {verdict[p.review?.verdict]||'尚未判断'}</option>)}</select></label>
   <div className="an-actions"><button className="an-btn" disabled={loading||offset===0} onClick={()=>load(Math.max(0,offset-10))}>上一批候选</button><button className="an-btn" disabled={loading||offset+10>=data.total} onClick={()=>load(offset+10)}>下一批候选</button></div>
  </>}
  {packet&&<>
   <h4>{verdict[packet.review?.verdict]||'已抽帧，尚未判断'}</h4><p>{packet.review?.reason||'仅有解码与抽帧记录，不能据此执行替换。'}</p>
   <p>对应口播：{packet.context.spoken_text||'暂无有效剪后识别'}</p>
   <p className="an-note">时间线 {clock(packet.context.timeline_start)}–{clock(packet.context.timeline_end)} · 原片 {clock(packet.arguments.source_in)}–{clock(packet.context.source_end)} · 已解码 {packet.scan.frames_decoded} 帧</p>
   {asset&&<video key={packet.packet_id} ref={video} className="an-asset-video" src={asset.media_url} controls preload="metadata" onLoadedMetadata={()=>seek(packet.arguments.source_in)}/>}
   <div className="source-results">{packet.frames.filter(f=>f.role==='candidate').map(f=>{
    const row=packet.review?.items.find(i=>i.frame_index===f.index);
    return <article key={f.index}><button className="an-btn" onClick={()=>seek(f.seconds)}>{clock(f.seconds)} · 回看原片</button><div><strong>{f.reasons.map(r=>({in:'入点',out:'出点',quarter:'中间采样',least_detail:'细节最少',strongest_change:'变化最大',before_change:'变化前一帧'}[r]||r)).join(' / ')}</strong><p>{row?.observed||'尚未解读'}</p></div></article>
   })}</div>
   <p className="an-note">{packet.scope} · 回看的是未调色原片；播放器定位精度由浏览器决定，检查记录使用实际源帧时间。</p>
  </>}
 </section>
}
