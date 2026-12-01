import React,{useEffect,useRef,useState} from 'react';
import {FolderOpen,LoaderCircle,AlertCircle,Download,Sparkles,Clock3,Check,WandSparkles,Activity,Image,ScanLine} from 'lucide-react';
import './analysis.css';
import ReferenceExtras from './ReferenceExtras';
import SoundPanel from './SoundPanel';
import SourceReviewPanel from './SourceReviewPanel';
import CandidateReviewPanel from './CandidateReviewPanel';
const sec=t=>`${Math.floor(t/60)}:${(t%60).toFixed(1).padStart(4,'0')}`;
const KIND={static:{cls:'st',label:'静态'},moving:{cls:'mv',label:'运动'},unstable:{cls:'un',label:'快速运动（不一定是抖动）'}};
export default function AnalysisPanel({project,busy,configured,job,apply,choose,save,act}){
 const [path,setPath]=useState(project.reference||'');
 const [saved,setSaved]=useState(project.reference||'');
 const [seek,setSeek]=useState(null);
 const [assetPreview,setAssetPreview]=useState(null),assetVideo=useRef(null);
 const video=useRef(null);
 useEffect(()=>{setPath(project.reference||'');setSaved(project.reference||'')},[project.id,project.reference]);
 const prof=project.reference_profile;
 const stale=!!prof&&!project.reference_profile_valid;
 const applied=!!prof&&project.reference_profile_valid&&project.style_tuning?.source_fingerprint===prof.fingerprint&&(project.style_tuning?.source_profile_id||null)===(prof.profile_id||null);
 const dirty=path!==saved;
 const jump=t=>{const el=video.current;if(el&&el.readyState>=1){el.pause();el.currentTime=t;setSeek(null)}else setSeek(t);el?.scrollIntoView({behavior:'smooth',block:'center'})};
 const seekAsset=()=>{if(assetVideo.current&&assetPreview&&assetVideo.current.readyState>=1){assetVideo.current.pause();assetVideo.current.currentTime=assetPreview.at}};
 useEffect(seekAsset,[assetPreview]);
 useEffect(()=>{const el=video.current;if(el&&seek!=null&&el.readyState>=1){el.currentTime=seek;setSeek(null)}},[seek]);
 const commit=async()=>{const result=await save({reference:path});if(result)setSaved(path)};
 const run=()=>job('reference');
 const assets=project.assets.filter(a=>a.kind==='video'&&!a.excluded);
 return <div className="analysis-page">
  <SourceReviewPanel key={project.id} project={project} busy={busy}/>
  <CandidateReviewPanel key={'candidate-'+project.id} project={project}/>
  <div className="analysis-top">
   <section className="an-card">
    <div className="an-title"><ScanLine size={16}/><h2>参考片</h2>{stale&&<span className="an-stale"><AlertCircle size={12}/>参考片或分析已过期</span>}{dirty&&<span className="an-stale"><AlertCircle size={12}/>路径未保存，分析只针对已保存路径</span>}</div>
    <div className="an-pathrow"><input value={path} onChange={e=>setPath(e.target.value)} placeholder="选择本地参考视频…"/><button onClick={()=>choose(p=>setPath(p),path)}><FolderOpen size={16}/></button></div>
    <div className="an-actions"><button className="an-btn" disabled={!!busy||!dirty} onClick={commit}>保存路径</button><button className="an-btn" disabled={!!busy||!saved||dirty} onClick={()=>job('reference_scan')}>本地镜头扫描 · 无 API</button><button className="an-btn primary" disabled={!!busy||!saved||dirty||!configured} onClick={run}>快速分析 · 16 帧</button></div>
    <small className="an-note">参考视频分析在本地读取抽帧；接入模型后由你配置的 API 生成风格总结。若为原生 HEVC 编码，浏览器预览可能无法播放，但不影响分析。</small>
    {saved&&<section className="an-video"><video key={saved} ref={video} src={`/api/projects/${project.id}/reference/media?v=${encodeURIComponent(saved)}`} controls onLoadedMetadata={()=>{if(seek!=null){video.current.currentTime=seek;setSeek(null)}}} preload="metadata" playsInline/><small>点击证据时间点可定位回看，保持暂停。</small></section>}
   </section>
   {!prof?<div className="an-empty"><Sparkles size={30}/><h3>还没有参考分析</h3><p>选择参考视频并保存，然后点击「快速分析」或下方「开始深度解读」。分析结果会包含实测节奏数据、画面观察与风格建议。</p>{!configured&&<small>风格总结需要已配置的模型 API；素材运动分析不需要。</small>}</div>:
   <section className="an-card an-profile">
    <div className="an-title"><h2>抽帧解读 · 模型推断</h2><span className="an-meta">{prof.model} · {prof.created}</span></div>
    <p className="an-note">视觉解读覆盖 {(prof.sheets||[]).reduce((n,s)=>n+(s.times||[]).length,0)} 帧。以下为模型归纳，不能代替全片语义审片。</p><p className="an-summary">{prof.summary}</p>
    <div className="an-measured"><strong><Clock3 size={13}/>全片检测 · 候选切点需复核</strong><div>{[['候选镜头',prof.measured?.shots?.length],['镜头中位时长',prof.measured?.shot_median_seconds!=null?prof.measured.shot_median_seconds.toFixed(2)+' s':'—'],['时长',prof.measured?.duration!=null?sec(prof.measured.duration):'—'],['解码帧数',prof.measured?.decoded_frames]].map(([k,v])=><span key={k}><i>{k}</i><b>{v??'—'}</b></span>)}</div></div>
    {prof.sheets?.length?<div className="an-sheets"><strong><Image size={13}/>抽帧预览 · 前四组</strong><div>{prof.sheets.slice(0,4).map((s,i)=><button key={i} onClick={()=>jump(s.times?.[0]||0)}><img loading="lazy" src={`/api/projects/${project.id}/reference/sheet/${i}?fp=${prof.fingerprint}`}/><span>{(s.times||[]).map(sec).join(' · ')}</span></button>)}</div></div>:null}
   </section>}
  </div>
  <ReferenceExtras project={project} busy={busy} configured={configured} job={job} jump={jump} dirty={dirty}/>
  <SoundPanel project={project} busy={busy} configured={configured} job={job} jump={jump} act={act} dirty={dirty}/>
  {prof&&<div className="analysis-cols">
   <section className="an-card"><div className="an-title"><h2>画面观察</h2></div>{prof.observations?.length?prof.observations.map((o,i)=><div key={i} className="an-obs"><strong>{o.topic}</strong><p>{o.detail}</p>{!!o.evidence_times?.length&&<div className="an-evidence">{o.evidence_times.map((t,j)=><button key={j} onClick={()=>jump(t)}>{sec(t)}</button>)}</div>}</div>):<p className="an-note">暂无观察记录。</p>}
    {prof.limitations?.length?<div className="an-limits"><AlertCircle size={13}/>分析范围：{Array.isArray(prof.limitations)?prof.limitations.join('；'):prof.limitations}</div>:null}
   </section>
   <section className="an-card"><div className="an-title"><h2>风格建议</h2><span className="an-meta">用于后续生成方案与标题渲染</span></div>
    {prof.recommendations?<><div className="an-reccols"><span><i>目标镜头时长</i><b>{prof.recommendations.target_shot_seconds!=null?prof.recommendations.target_shot_seconds.toFixed(1)+' s':'—'}</b></span><span><i>标题密度</i><b>{Math.round((prof.recommendations.title_density??0)*100)+'%'}</b></span><span><i>标题动效</i><b>{({slide:'淡入上移',scale:'缩放入场',wipe:'横向揭示'})[prof.recommendations.title_animation]||'—'}</b></span><span className="an-accent"><i>强调色</i><b><i className="an-chip" style={{background:prof.recommendations.accent||'#c4f285'}}/>{prof.recommendations.accent||'—'}</b></span></div>
    <p className="an-note">支持淡入上移、缩放入场、横向揭示。应用后，新方案按建议安排节奏和标题密度；已有镜头的标题会在重新渲染时使用建议动效和强调色，选材与时长保持原样。</p>
    <button className="an-btn primary" disabled={!!busy||stale||dirty||applied} onClick={apply}>{stale?'参考片已变更，请重新分析':applied?'已应用建议':'应用建议'}</button></>:<p className="an-note">暂无建议。</p>}
    {project.style_tuning?.source_fingerprint&&<small className="an-note">{applied?'当前项目已应用此参考建议':'项目保留了旧参考建议；重新应用后更新'}</small>}
   </section>
  </div>}
  <section className="an-card an-motion">
   <div className="an-title"><Activity size={15}/><h2>素材运动分析（完全本地，无需模型）</h2><button className="an-btn" disabled={!!busy||!assets.length} onClick={()=>job('motion')}>分析全部素材</button></div>
   {!assets.length?<p className="an-note">暂无视频素材。</p>:assets.map(a=>{const m=a.motion_analysis;return <div key={a.id} className="an-asset">
    <div className="an-asset-head"><strong title={a.name}>{a.name}</strong>
     <span className="an-badge local">仅本地计算</span>
     {m?a.motion_analysis_valid?<span className="an-badge ok"><Check size={11}/>已分析</span>:<span className="an-badge stale"><AlertCircle size={11}/>素材已变更</span>:null}
     {m&&<span className="an-sum">{m.decoded_frames} 帧 · {Number(m.duration||a.duration||0).toFixed(1)}s{m.motion_start>0?` · 建议起点 ${Number(m.motion_start).toFixed(1)}s`:''}</span>}
     <button className="an-btn tiny" disabled={!!busy} onClick={()=>job('motion',{asset_id:a.id})}>分析此素材</button>
     {m&&a.motion_analysis_valid&&<a className="an-btn tiny" href={`/api/projects/${project.id}/assets/${a.id}/analysis.csv`}><Download size={12}/>指标 CSV</a>}
    </div>
    {m&&<>
     <div className="an-track">{(m.motion_segments||[]).map((s,i)=><button key={i} className={`an-seg ${KIND[s.kind]?.cls||'st'}`} style={{left:(s.start/(m.duration||1))*100+'%',width:((s.end-s.start)/(m.duration||1))*100+'%'}} title={`${KIND[s.kind]?.label} ${sec(s.start)}–${sec(s.end)}`} onClick={()=>setAssetPreview({id:a.id,at:s.start})}>{((s.end-s.start)>=1.5&&(s.end-s.start)/(m.duration||1)>.06)?KIND[s.kind]?.label:''}</button>)}<i className="an-cursor" style={{left:Math.min(100,(m.motion_start||0)/(m.duration||1)*100)+'%'}}/></div>
     {assetPreview?.id===a.id&&<video key={a.id} ref={assetVideo} controls className="an-asset-video" src={a.media_url} onLoadedMetadata={seekAsset}/>}
     {m.suggested_ranges?.length>0&&<small className="an-note">建议可用范围：{m.suggested_ranges.map(r=>`${sec(r.start)}–${sec(r.end)}`).join('、')}</small>}
     {m.notes&&<small className="an-note">{m.notes}</small>}
     {m.motion_segments?.length>8&&<details><summary>分段明细（{(m.motion_segments||[]).length} 段）</summary><ul>{m.motion_segments.map((s,i)=><li key={i}>{sec(s.start)}–{sec(s.end)} · {KIND[s.kind]?.label}</li>)}</ul></details>}
    </>}
   </div>})}
   <small className="an-note">「快速运动」表示画面运动剧烈，不一定代表拍摄抖动；是否增稳请人工判断。</small>
  </section>
 </div>}
