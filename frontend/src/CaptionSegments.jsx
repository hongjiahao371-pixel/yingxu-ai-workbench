import React,{useEffect,useRef,useState} from 'react';
import './caption-segments.css';

const clock=t=>`${Math.floor(t/60)}:${(t%60).toFixed(2).padStart(5,'0')}`;
const split=(packet,ids)=>{
 let start=packet.start,offset=0;const rows=[];
 for(const cut of packet.boundaries.filter(c=>ids.includes(c.id))){
  rows.push({start,end:cut.left_end,text:packet.text.slice(offset,cut.offset)});start=cut.right_start;offset=cut.offset;
 }
 return [...rows,{start,end:packet.end,text:packet.text.slice(offset)}];
};

export default function CaptionSegments({project,busy,call,act}){
 const [list,setList]=useState(null),[page,setPage]=useState(0),[packet,setPacket]=useState(null),[cuts,setCuts]=useState([]);
 const [loading,setLoading]=useState(false),[error,setError]=useState(''),[checked,setChecked]=useState(null);
 const generation=useRef(0);
 useEffect(()=>{generation.current++;setList(null);setPacket(null);setCuts([]);setChecked(null);setError('');setPage(0);setLoading(false);return()=>{generation.current++}},[project.id,project.revision]);
 const read=async(fn)=>{
  const id=++generation.current;setLoading(true);setError('');
  try{await fn(id)}catch(e){if(id===generation.current)setError(e.message)}finally{if(id===generation.current)setLoading(false)}
 };
 const load=(offset=0)=>read(async id=>{
  const r=await call('caption_segment_read',{offset,limit:8});
  if(id===generation.current){setList(r);setPage(offset);setPacket(null);setChecked(null)}
 });
 const open=tid=>read(async id=>{
  const r=await call('caption_segment_read',{take_ids:[tid]});
  if(id===generation.current){const p=r.items[0];setPacket(p);setCuts(p.suggested?.cut_ids||p.boundaries?.filter(c=>c.fixed).map(c=>c.id)||[]);setChecked(null)}
 });
 const select=ids=>{setCuts(ids);setChecked(null)};
 const ordered=packet?.boundaries?.filter(c=>cuts.includes(c.id)).map(c=>c.id)||[];
 const rows=packet?.text?split(packet,ordered):[];
 const args=()=>({expected_revision:project.revision,takes:[{take_id:packet.take_id,evidence_id:packet.evidence_id,cut_ids:ordered,reason:'在分句对照中选择实际字音边界，保留原文并核对语义'}]});
 const check=()=>read(async id=>{const r=await call('caption_segment_apply',{...args(),dry_run:true});if(id===generation.current)setChecked(r)});
 const save=async()=>{await act(()=>call('caption_segment_apply',{...args(),dry_run:false}),'字幕分句已保存，请在实际预览中核对阅读节奏')};
 const preview=t=>(project.captions||[]).filter(c=>c.start<t.end&&c.end>t.start).map(c=>c.text).join(' / ')||t.text;
 return <section className="voice-card caption-segments" aria-label="字幕分句对照">
  <div className="voice-heading"><h3>让每条字幕说完一个意思</h3><button className="button small" disabled={busy||loading} onClick={()=>load()}>检查字幕分句</button></div>
  <p>定位长句和被拆开的词语。保留原文字，按照实际口播时间调整分句；本地建议仍需核对语义。</p>
  {error&&<p role="alert" className="voice-error">{error}</p>}
  {loading&&<p role="status">正在读取当前字幕与字音…</p>}
  {list&&<><p>{list.total} 段候选 · 不代表这些段落都需要修改</p>
   <div className="caption-segment-list">{list.items.map(t=><button className="button small" key={t.take_id} disabled={busy||loading} aria-pressed={packet?.take_id===t.take_id} onClick={()=>open(t.take_id)}><small>{clock(t.start)}</small><span>{preview(t)}</span></button>)}</div>
   {!list.total&&<p>本次未发现长句或已知拆词候选，仍需检查语义和实际播放效果。</p>}
   {list.total>8&&<div className="voice-pagination"><button className="button small" disabled={busy||loading||!page} onClick={()=>load(page-8)}>上一批分句</button><span>{Math.floor(page/8)+1} / {Math.ceil(list.total/8)}</span><button className="button small" disabled={busy||loading||page+8>=list.total} onClick={()=>load(page+8)}>下一批分句</button></div>}
  </>}
  {packet?.available===false&&<p role="status">这段暂不能安全重分：{packet.reason}</p>}
  {packet?.text&&<>
   <div className="caption-segment-comparison">{[['当前字幕',packet.existing_captions],['拟采用的分句 · 待核对',rows]].map(([title,caps])=><div key={title}><h4>{title}</h4>{caps.map((c,i)=><p key={i}><small>{clock(c.start)}–{clock(c.end)} · {(c.end-c.start).toFixed(2)} 秒</small><span>{c.text}</span></p>)}</div>)}</div>
   <details><summary>调整分句点 · 点击两侧文字之间的切点</summary><div className="caption-cut-choices">{packet.boundaries.map(c=><button key={c.id} disabled={busy||loading||c.fixed} aria-pressed={cuts.includes(c.id)} onClick={()=>select(cuts.includes(c.id)?cuts.filter(x=>x!==c.id):[...cuts,c.id])}><span>{c.left_context}</span><b> | </b><span>{c.right_context}</span><small>{clock(c.left_end)}{c.fixed?' · 保留原型号/数字边界':''}</small></button>)}</div></details>
   {!packet.suggested.available&&<p>没有同时满足时长与行宽的本地建议，请结合口播选择可用切点。</p>}
   <div className="caption-segment-actions"><button className="button small" disabled={busy||loading||!packet.suggested.available} onClick={()=>select(packet.suggested.cut_ids)}>恢复本地建议</button><button className="button small" disabled={busy||loading} onClick={check}>检查所选分句</button><button className="button small primary" disabled={busy||loading||!checked?.can_apply||!checked?.changed} onClick={save}>保存分句</button></div>
   {checked&&<p role="status">{checked.changed?'文字保留、字音边界和行宽检查通过；保存后仍需查看实际预览。':'分句与当前字幕相同。'}</p>}
  </>}
 </section>
}
