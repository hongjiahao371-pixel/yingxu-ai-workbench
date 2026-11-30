import React,{useEffect,useRef,useState} from 'react';
import './source-review.css';

const time=t=>`${Math.floor(t/60)}:${(t%60).toFixed(2).padStart(5,'0')}`;
const statusText={present:'找到候选画面',absent:'此帧未见',uncertain:'仍需看清'};

export default function SourceReviewPanel({project,busy}){
 const assets=project.assets.filter(a=>a.kind==='video'&&!a.excluded);
 const [assetId,setAssetId]=useState(assets[0]?.id||''),[query,setQuery]=useState(''),[targetFilter,setTargetFilter]=useState(''),[status,setStatus]=useState('');
 const [rows,setRows]=useState(null),[offset,setOffset]=useState(0),[error,setError]=useState(''),[loading,setLoading]=useState(false);
 const [start,setStart]=useState(0),[end,setEnd]=useState(Math.min(30,assets[0]?.duration||0));
 const [question,setQuestion]=useState('查看实际页面、可见控件和操作状态'),[packet,setPacket]=useState(null),[position,setPosition]=useState(0);
 const video=useRef(null),generation=useRef(0);
 const asset=assets.find(a=>a.id===assetId);
 useEffect(()=>()=>{generation.current++},[]);
 const call=async(name,args)=>{
  const response=await fetch('/api/agent/call',{method:'POST',headers:{'X-Workbench':'1','Content-Type':'application/json'},body:JSON.stringify({name,arguments:{project_id:project.id,...args}})});
  const result=await response.json();if(!response.ok)throw new Error(result.detail||result.error||'读取失败');return result;
 };
 const run=async work=>{
  const id=++generation.current;setError('');setLoading(true);
  try{const result=await work();if(id===generation.current)result();}
  catch(e){if(id===generation.current)setError(e.message)}
  finally{if(id===generation.current)setLoading(false)}
 };
 const search=(page=0)=>run(async()=>{const result=await call('source_read',{asset_id:assetId,query,target:targetFilter,...(status?{status}:{}),offset:page,limit:12});return()=>{setRows(result);setOffset(page)}});
 const inspect=()=>run(async()=>{const result=await call('source_inspect',{asset_id:assetId,start,end,target:question,samples:8});return()=>setPacket(result)});
 const jump=t=>{setPosition(t);if(video.current){video.current.pause();video.current.currentTime=t}};
 const choose=id=>{
  generation.current++;setLoading(false);setAssetId(id);setRows(null);setPacket(null);setPosition(0);setOffset(0);setError('');setStart(0);setEnd(Math.min(30,assets.find(a=>a.id===id)?.duration||0));
 };
 return <section className="an-card source-review">
  <div className="an-title"><h2>原片操作定位</h2><span className="an-badge local">查看 Agent 的画面依据</span></div>
  <p className="an-note">按原片时间查找页面与控件，点击观察结果可回看原视频。抽帧中的候选需要核对连续动作和入出点；没有找到不代表整段没有拍。</p>
  <label>选择原素材<select aria-label="选择原素材" value={assetId} onChange={e=>choose(e.target.value)}><option value="">选择视频</option>{assets.map(a=><option key={a.id} value={a.id}>{a.name}</option>)}</select></label>
  <div className="source-query source-search"><label>查找目标（可选）<input aria-label="查找目标" value={targetFilter} onChange={e=>setTargetFilter(e.target.value)} placeholder="例如：课程封面网格"/></label><label>观察文字<input aria-label="观察文字" value={query} onChange={e=>setQuery(e.target.value)} placeholder="例如：滑杆、音效、运动课程"/></label><label>状态<select aria-label="状态" value={status} onChange={e=>setStatus(e.target.value)}><option value="">全部观察</option>{Object.entries(statusText).map(([key,text])=><option key={key} value={key}>{text}</option>)}</select></label><button className="an-btn" disabled={!asset||loading} onClick={()=>search()}>查找已记录观察</button></div>
  {error&&<p role="alert" className="source-error">{error}</p>}
  {asset&&<video key={asset.id} ref={video} className="an-asset-video" src={asset.media_url} controls preload="metadata" onLoadedMetadata={()=>jump(position)}/>}
  {rows&&<><p className="an-note">{rows.total} 条有效观察 · {rows.stale_packets} 个已失效检查包。结果仅代表所示时刻{rows.total===0?'；尚无匹配记录，可展开原片进一步检查。':'。'}</p>
   <div className="source-results">{rows.items.map(row=><article key={`${row.packet_id}-${row.frame_index}`}><button className="an-btn" onClick={()=>jump(row.seconds)}>{time(row.seconds)} · 回看</button><div><strong>{statusText[row.status]}{row.crop?' · 局部裁切':''}</strong><small>查找目标：{row.target}</small><p>{row.observed}</p>{row.visible_text&&<small>模型识读文字（待核对）：{row.visible_text}</small>}<small>记录来源为模型或 Agent 观察，产品身份与剪点尚未批准。</small></div></article>)}</div>
   <div className="an-actions"><button className="an-btn" disabled={loading||offset===0} onClick={()=>search(Math.max(0,offset-12))}>上一页</button><button className="an-btn" disabled={loading||offset+12>=rows.total} onClick={()=>search(offset+12)}>下一页</button></div></>}
  <details><summary>展开一段原素材 · 本地抽帧</summary><div className="source-query"><label>起点 / 秒<input aria-label="起点 / 秒" type="number" min="0" step=".1" value={start} onChange={e=>setStart(Number(e.target.value))}/></label><label>终点 / 秒<input aria-label="终点 / 秒" type="number" min="0" max={asset?.duration||0} step=".1" value={end} onChange={e=>setEnd(Number(e.target.value))}/></label></div><label>要找的具体页面或状态<input value={question} maxLength={400} onChange={e=>setQuestion(e.target.value)}/></label><button className="an-btn" disabled={loading||busy||!asset||question.trim().length<3||start<0||end<=start||end>(asset?.duration||0)||end-start>120} onClick={inspect}>{loading?'正在读取…':'展开 8 帧 · 不调用模型'}</button>
   <p className="an-note">这里仅显示真实抽帧，不生成理解结论。可让 Agent 用同一操作定位工具解读并记录，模型调用遵守任务设置。</p>
   {packet&&<><p className="an-note">{time(packet.start)}–{time(packet.end)} · 最大采样间隔 {packet.max_sample_gap.toFixed(2)} 秒 · 原素材未调色画面</p>{packet.source_frames.map(board=><img key={board.indexes[0]} src={`data:${board.frame.mimeType};base64,${board.frame.data}`} alt={`原素材帧 ${board.indexes.join('、')}`}/>)}</>}
  </details>
 </section>
}
