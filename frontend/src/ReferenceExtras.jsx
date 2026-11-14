import React,{useEffect,useRef,useState} from 'react';
import {ScanLine,AudioLines,AlertCircle,Check} from 'lucide-react';
import './reference-extras.css';
const sec=t=>{const s=Number(t);if(!isFinite(s))return '—';return `${Math.floor(s/60)}:${(s%60).toFixed(1).padStart(4,'0')}`};
const db=v=>v!=null&&isFinite(Number(v))?Number(v):null;
const sheetIdx=(sheets,id)=>(sheets||[]).findIndex(s=>s.shot_id===id);
export default function ReferenceExtras({project,busy,configured,job,jump,dirty=false}){
 const rr=project.reference_review,ra=project.reference_audio;
 const stale=!!rr&&!project.reference_review_valid,aStale=!!ra&&!project.reference_audio_valid;
 const noRef=!project.reference;
 const [budget,setBudget]=useState(4);
 const [page,setPage]=useState(0),[allAcc,setAllAcc]=useState(false);
 const [aReady,setAReady]=useState(false);
 const pending=useRef(null);
 const audio=useRef(null);
 useEffect(()=>{setPage(0)},[project.id,rr?.fingerprint]);
 useEffect(()=>{setAReady(false);setAllAcc(false);pending.current=null},[project.id,ra?.fingerprint]);
 const canDeep=!!configured&&!busy&&!dirty&&!noRef;
 const label=!rr?'开始深度解读':(stale?'重新解读':(rr.complete?'读取已完成缓存':'继续解读'));
 const entries=rr?.entries||[],pages=Math.max(1,Math.ceil(entries.length/6)),cur=Math.min(page,pages-1);
 const show=entries.slice(cur*6,cur*6+6);
 const seekAudio=t=>{if(aStale||!isFinite(t))return;const el=audio.current;if(el){el.pause();if(el.readyState>=1){el.currentTime=t;pending.current=null}else pending.current=t}jump(t)};
 const loaded=()=>{setAReady(true);if(pending.current!=null&&audio.current){audio.current.pause();audio.current.currentTime=pending.current;pending.current=null}};
 const onWave=e=>{const r=e.currentTarget.getBoundingClientRect();if(!ra?.metrics?.duration)return;seekAudio(Math.max(0,Math.min(1,((e.clientX-r.left)/r.width*600-34)/566))*ra.metrics.duration)};
 const W=600,H=90,dur=db(ra?.metrics?.duration)||1;
 const bins=(ra?.bins||[]).filter(b=>db(b.rms_db)!=null);
 const y=dbv=>{const v=Math.max(-60,Math.min(0,dbv));return H*(1-(v+60)/60)};
 const accents=(ra?.accents||[]).filter(a=>db(a.time)!=null);
 const shownAcc=allAcc?accents:accents.slice(0,12);
 return <div className="rx-page">
  <section className="an-card rx-card">
   <div className="an-title"><ScanLine size={16}/><h2>深度参考解读</h2>
    {rr&&!stale&&<span className="rx-ok"><Check size={11}/>结果有效</span>}
    {stale&&<span className="an-stale"><AlertCircle size={11}/>参考片或模型已变更，结果已过期</span>}
   </div>
   {rr?<>
    <div className="rx-stats">
     <span><i>镜头进度</i><b>{rr.reviewed_shots??0}/{rr.total_shots??0}</b></span>
     <span><i>抽帧证据</i><b>{rr.visual_frames??0}</b></span>
     <span><i>本次调用</i><b>{rr.calls_this_run??0}</b></span>
     <span><i>状态</i><b>{stale?'已过期':rr.complete?'已完成':rr.pending_synthesis?'待生成总结':'分批记录已保存'}</b></span>
    </div>
    <div className="rx-actions">
     <label htmlFor="rx-budget">调用预算（含总结，次数）</label>
     <select id="rx-budget" value={budget} onChange={e=>setBudget(Number(e.target.value))}>
      <option value={4}>4</option><option value={8}>8</option><option value={16}>16</option>
     </select>
     <button className="an-btn primary" disabled={!canDeep} onClick={()=>job('reference_deep',{max_batches:budget})}>{label}</button>
    </div>
    <small className="an-note">逐候选镜头抽帧（每个镜头最多 4 帧样本）送模型解读，并非全片每帧语义审片。预算为本次最多 API 调用次数（含最终总结）。{(dirty||noRef)&&' 路径变更后需先保存参考片路径。'}{!configured&&' 需已配置模型 API。'}</small>
    {entries.length?<>
     <small className="an-note">同一参考文件和模型会复用已完成批次，继续时只请求未完成部分。失败或取消后可以继续；全部完成后再点击不会调用模型。</small>
     {stale&&<div className="rx-stale-note"><AlertCircle size={12}/>以下为旧结果。重新解读将匹配当前参考文件和模型的缓存。</div>}
     <div className="rx-list">
      {show.map(en=>{const i=sheetIdx(rr.sheets,en.shot_id);return <div key={en.shot_id} className="rx-entry">
       <div className="rx-entry-head"><strong>镜头 {en.shot_id}</strong>{en.visual_type&&<span className="rx-type">{({product:'产品',screen:'屏幕',person:'人物',graphic:'图形',other:'其他'})[en.visual_type]||en.visual_type}</span>}</div>
       {en.description&&<p>{en.description}</p>}
       {en.text_treatment&&<p className="rx-line"><i>文字处理</i>{en.text_treatment}</p>}
       {en.motion_observation&&<p className="rx-line"><i>运动</i>{en.motion_observation}</p>}
       {en.transition_observation&&<p className="rx-line"><i>转场</i>{en.transition_observation}</p>}
       <div className="rx-entry-foot">
        {i>=0&&!stale&&<img loading="lazy" className="rx-sheet" src={`/api/projects/${project.id}/reference/review/sheet/${i}?fp=${rr.fingerprint}`} alt={`镜头 ${en.shot_id} 抽帧`}/>}
        {!!en.evidence_times?.length&&<div className="an-evidence">{(stale?en.evidence_times.map((t,j)=><span key={j} className="rx-t-plain">{sec(t)}</span>):en.evidence_times.map((t,j)=><button key={j} onClick={()=>jump(t)}>{sec(t)}</button>))}</div>}
       </div>
      </div>})}
     </div>
     {pages>1&&<div className="rx-pager">
      <button className="an-btn tiny" disabled={cur<=0} onClick={()=>setPage(cur-1)}>上一页</button>
      <span>{cur+1} / {pages}</span>
      <button className="an-btn tiny" disabled={cur>=pages-1} onClick={()=>setPage(cur+1)}>下一页</button>
     </div>}
    </>:<p className="an-note">暂无解读记录，点击按钮开始。</p>}
   </>:<><p className="an-note">逐候选镜头最多取样 4 帧，分批解读画面与文字；已完成批次会缓存。不是全片每帧语义审阅。首次最多请求 4 次（含总结），之后可继续。</p><button className="an-btn primary" disabled={!canDeep} onClick={()=>job('reference_deep',{max_batches:budget})}>开始深度解读</button></>}
  </section>
  <section className="an-card rx-card">
   <div className="an-title"><AudioLines size={16}/><h2>本地参考音频分析</h2>{aStale&&<span className="an-stale"><AlertCircle size={11}/>参考片已变更，音频结果已过期</span>}</div>
   <button className="an-btn" disabled={!!busy||dirty||noRef} onClick={()=>job('reference_audio')}>分析参考音频</button>
   {aStale?<p className="an-note">请重新分析当前参考片，旧声音记录已停用。</p>:ra&&ra.status==='no_audio'?<p className="an-note">参考片中未检测到音频轨道。</p>:ra?<>
    <div className="rx-stats">
     <span><i>时长</i><b>{sec(ra.metrics?.duration)}</b></span>
     <span><i>RMS</i><b>{db(ra.metrics?.rms_db)!=null?Number(ra.metrics.rms_db).toFixed(1)+' dBFS':'—'}</b></span>
     <span><i>峰值</i><b>{db(ra.metrics?.peak_db)!=null?Number(ra.metrics.peak_db).toFixed(1)+' dBFS':'—'}</b></span>
     <span><i>削波</i><b>{ra.metrics?((ra.metrics.clipped_fraction||0)*100).toFixed(2)+'%':'—'}</b></span>
     <span><i>静音占比</i><b>{ra.metrics?((ra.metrics.silent_fraction||0)*100).toFixed(1)+'%':'—'}</b></span>
     <span><i>周期节奏候选</i><b>{ra.tempo?.bpm!=null&&isFinite(ra.tempo.bpm)?Number(ra.tempo.bpm).toFixed(0)+' BPM':'不确定'}{ra.tempo?.periodicity!=null?` · 周期分数 ${Number(ra.tempo.periodicity).toFixed(2)}`:''}</b></span>
    </div>
    <audio key={`${project.id}-${ra.fingerprint}`} ref={audio} controls preload="metadata" src={`/api/projects/${project.id}/reference/audio?fp=${ra.fingerprint}`}
      onLoadedMetadata={loaded} onLoadStart={()=>setAReady(false)} className="rx-audio" aria-label="参考音频播放"/>
    {!aReady&&<small className="an-note">音频元数据加载中…</small>}
    {bins.length?<>
     <svg className="rx-wave" viewBox={`0 -6 ${W} ${H+14}`} preserveAspectRatio="none" role="img" aria-label="RMS 能量曲线，点击定位" onClick={onWave}>
      {[0,-20,-40,-60].map(l=><g key={l}><line x1={34} x2={W} y1={y(l)} y2={y(l)} className="rx-grid"/><text x={2} y={y(l)+3} className="rx-axis">{l}</text></g>)}
      {bins.map((b,i)=>{const t=db(b.time)||0;return <rect key={i} x={34+t/dur*(W-34)} width={Math.max(1,0.5/dur*(W-34)-1)} y={y(b.rms_db)} height={H-y(b.rms_db)} className="rx-bar"/>})}
     </svg>
     <small className="an-note">纵轴为 0.5 秒窗口 RMS 能量（dBFS），不是 LUFS 响度；能量峰可能来自人声、音乐或音效混合，不代表分离出的音轨，也不推断音乐风格。点击曲线可让参考视频跳转到对应时间并暂停。</small>
     {!!accents.length&&<div className="an-evidence"><strong className="rx-acc-label">突发声音候选</strong>{shownAcc.map((a,i)=><button key={i} onClick={()=>seekAudio(a.time)}>{sec(a.time)}</button>)}{accents.length>12&&<button className="an-btn tiny" onClick={()=>setAllAcc(!allAcc)}>{allAcc?'收起':`全部 ${accents.length} 个`}</button>}</div>}
     {ra.tempo?.note&&<small className="an-note">{ra.tempo.note}周期分数不是置信概率。</small>}
     {ra.note&&<small className="an-note">{ra.note}</small>}
     <small className="an-note">此分析仅作节奏与能量参考；参考音频不会被复制进项目音乐或输出成片。</small>
    </>:<p className="an-note">暂无能量分箱数据，请先运行分析。</p>}
   </>:<p className="an-note">尚未分析参考音频。分析完全在本地进行，统计时长、RMS/峰值电平、削波与静音占比、能量分箱与重音点，估计节拍（不确定时会给说明）。</p>}
  </section>
 </div>}
