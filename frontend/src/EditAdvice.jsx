import React,{useState,useEffect,useRef} from 'react';
import {Search,RefreshCw,Download,FileText,Scan,Play,ArrowRight,ChartNoAxesColumn,Film,Music2,ListChecks,ChevronDown} from 'lucide-react';
import {mediaSources} from './cover-layout.js';
import {clockTime as tc} from './picture-check-utils.js';
import {rectStyle} from './review-utils.js';
import {states,order,referenceFor,cueRows,overview,allChecks,previewTime} from './advice-utils.js';
import './edit-advice.css';

function Clip({item,at,start,end,box,label,muted=false}){
 const ref=useRef(null),stop=useRef(null);
 const [bad,setBad]=useState(''),[ratio,setRatio]=useState(16/9);
 const [running,setRunning]=useState(false);
 const offset=item?.offset||0;
 useEffect(()=>{
   const v=ref.current;
   setBad('');setRunning(false);stop.current=null;
   if(!v)return;
   const reset=()=>{
     v.pause();
     if(at<offset||at-offset>=v.duration){setBad('这个位置不在所选视频内');return}
     if(v.videoHeight>0)setRatio(v.videoWidth/v.videoHeight);
     v.currentTime=Math.max(0,at-offset);
   };
   const fail=()=>setBad('此文件无法在浏览器中播放');
   v.addEventListener('loadedmetadata',reset);v.addEventListener('error',fail);
   if(v.readyState>=1)reset();else if(v.error)fail();
   return ()=>{v.removeEventListener('loadedmetadata',reset);v.removeEventListener('error',fail);v.pause()};
 },[item?.url,offset,at,start,end]);
 function play(){
   const v=ref.current;
   if(!v||!v.readyState)return;
   if(!v.paused){v.pause();return}
   v.currentTime=Math.max(0,start-offset);
   stop.current=Math.min(v.duration,end-offset);
   v.play().catch(e=>{if(e.name!=='AbortError')setBad('播放受限，请换用兼容视频')});
 }
 return <div className="ea-clip">
   <div className="ea-caption"><b>{label}</b><span>{tc(at)}</span></div>
   <div className="ea-screen">
    {item?.url?<div className="ea-media" style={{aspectRatio:ratio,width:'min(100%, calc(var(--ea-h) * '+ratio+'))'}}>
      {item.video?<video src={item.url} ref={ref} preload="auto" playsInline muted={muted} onClick={play} onPlaying={()=>setRunning(true)}
        onPause={e=>{setRunning(false);if(stop.current!=null){stop.current=null;e.currentTarget.currentTime=at-offset}}}
        onTimeUpdate={e=>{const v=e.currentTarget;if(!v.paused&&stop.current!=null&&v.currentTime>=stop.current){v.pause();v.currentTime=at-offset;stop.current=null}}}/>:
        <img src={item.url} alt={label} onError={()=>setBad('无法读取图片')} onLoad={e=>setRatio(e.target.naturalWidth/e.target.naturalHeight)}/>}
      {box&&!running&&!bad&&<i className="ea-box" style={rectStyle(box)}/>}
    </div>:<span>请选择对应的导出或预览素材</span>}
    {bad&&<span className="ea-bad">{bad}</span>}
    {item?.video&&!bad&&<button aria-label={'回放'+label} onClick={play}><Play size={12}/>{running?'暂停':'回放'}</button>}
   </div>
 </div>;
}

function CueDetail({r,data,choice,video,api,path,p}){
 const [echo,setEcho]=useState(null),[checking,setChecking]=useState(false),[err,setErr]=useState('');
 const [candidate,setCandidate]=useState(-1);
 const term=referenceFor(r,data.terms,choice);
 const [refTime,setRefTime]=useState(term?.reference??'');
 const alternatives=r.alternatives;
 const evidence=r.evidence.find(e=>e.kind===r.expected?.evidence&&e.text.startsWith(r.expected.detail))||r.evidence[0];
 const meta=candidate>=0?alternatives[candidate]:null;
 const raw=p.assets.find(a=>a.id===meta?.asset_id);
 const ev=r.expected;
 const clip=r.shots.find(s=>s.start<=r.at&&r.at<s.end);
 const original=p.assets.find(a=>a.id===clip?.asset_id);
 const target=video||(original?.media_url?{video:original.kind==='video',url:original.media_url}:null);
 const srcTime=video?r.at:clip?clip.source_in+(r.at-clip.start)*clip.speed:0;
 const first=video?Math.max(0,r.start-.35):clip?.source_in||0;
 const last=video?r.end+.3:clip?clip.source_in+(clip.end-clip.start)*clip.speed:0;
 const canCompare=!!video&&refTime!==''&&Number.isFinite(+refTime)&&+refTime>=0;
 async function check(){
   if(!canCompare||checking)return;
   setChecking(true);setEcho(null);setCandidate(-1);setErr('');
   try{
    const [source,...rest]=video.id.split(':');
    const v=await api(path+'/visual-echo',{method:'POST',body:{source,id:rest.join(':'),at:r.at-video.offset,reference:+refTime-video.offset}});
    setEcho(v);
   }catch(e){setErr(e.message)}finally{setChecking(false)}
 }
 const why=ev?(ev.manual?'指定出场':'首次提及')+' '+tc(ev.expected):'';
 return <div className="ea-detail">
  <div className="ea-headline"><span className={'ea-status '+r.state}>{states[r.state]}</span><b>{r.title}</b><small>{tc(r.start)} – {tc(r.end)}</small></div>
  <h3>{r.text}</h3>
  {ev&&<div className="ea-early"><strong>{ev.term}　{why}</strong>
    <p>{ev.evidence}中在 {tc(ev.begin)} 已有「{ev.term}」的线索。{ev.cue&&!ev.manual?'对应口播为“'+ev.cue+'”。':''}</p></div>}
  <p className="ea-tip">{r.action}</p>
  {alternatives.length>0&&<div className="ea-shortcuts">
    <span>对照画面</span>
    <button aria-pressed={!meta} disabled={checking} onClick={()=>setCandidate(-1)}>{canCompare?'参考帧':'当前镜头'}</button>
    {alternatives.map((a,i)=><button aria-pressed={candidate===i} disabled={checking} key={a.asset_id} title={a.name+' · '+a.detail}
     onClick={()=>{setCandidate(i);setEcho(null);setErr('')}}>候选 {i+1}　{a.hits.slice(0,2).join(' · ')}</button>)}
   </div>}
  {(target||meta)&&<div className={'ea-clips'+(meta||canCompare?' two':'')}>
    <Clip key={'a'+(echo?.matched?'1':'0')} item={target} at={srcTime} start={first} end={last} label={video?'当前画面':'时间线底片'} box={!meta&&echo?.region}/>
    {meta?<Clip key={meta.asset_id} label="候选素材" item={{url:raw?.media_url,video:meta.kind==='video'}} at={previewTime(meta)}
      start={meta.source_in} end={meta.source_out||0} muted/>:
      canCompare&&<Clip key={'b'+(echo?.matched?'1':'0')} item={video} at={+refTime} start={Math.max(0,+refTime-1)} end={+refTime+1} label={term?.name?term.name+' 参考帧':'参考帧'} box={echo?.reference_region}/>}
  </div>}
  {video&&!meta&&<div className="ea-reference">
   <label>参考秒数<input aria-label="参考秒数" type="number" step=".1" min="0" disabled={checking} value={refTime} onChange={e=>{setRefTime(e.target.value);setEcho(null);setErr('');setCandidate(-1)}}/></label>
   <button className="button small" onClick={check} disabled={!canCompare||checking||r.at<video.offset||+refTime<video.offset}><Scan size={14}/>{checking?'比对中':'比对两帧'}</button>
   <small role="status">{err||echo?.reason||'在同一视频中比对局部纹理，需目视确认主体。'}</small>
  </div>}
  {meta&&<p className="ea-faint">{meta.evidence} · {meta.detail}　{meta.observed_at==null&&meta.kind==='video'?'预览取区间中点，回放从入点开始。':''}</p>}
  {r.evidence.length>0&&<details className="ea-evidence">
    <summary>当前镜头依据　{evidence.kind} · {evidence.text.slice(0,38)}<ChevronDown size={14}/></summary>
    {r.evidence.map((e,i)=><div key={i}>镜头 {e.scene_index+1}　{e.kind}　{e.text}</div>)}
  </details>}
  <div className="ea-headline ea-alt-title"><b>可回看的素材</b><small>按 {+r.fit_seconds.toFixed(2)} 秒筛选　{r.shots.some(s=>s.locked)?'含锁定镜头':'不自动替换'}</small></div>
  {alternatives.map((a,i)=><button key={a.asset_id} className="ea-option" aria-pressed={candidate===i} disabled={checking}
      onClick={()=>{setCandidate(i===candidate?-1:i);setEcho(null);setErr('')}}>
   <span><b>{a.name}</b>　{a.evidence} · {tc(a.source_in)}{a.source_out!=null?' – '+tc(a.source_out):''}</span><ArrowRight size={15}/>
   <p>{a.detail}</p><small>对应线索　{a.hits.join(' / ')}{a.cautions.length?'　·　'+a.cautions.join('，'):''}</small>
  </button>)}
  {!alternatives.length&&<p className="ea-faint">{r.need?'素材库暂时缺少可确认的片段。优先查找'+r.need+'。':r.state==='protected'?'保留原声试听窗口。':'未找到更有依据的备选，可保留现有镜头并回看。'}</p>}
  {!!r.skipped.quality&&<small className="ea-faint">已避开与画面体检疑点重叠的候选区间。</small>}
 </div>;
}

function MusicActions({mix,p,api,path,act,busy,job,go,idx,r}){
 const [trial,setTrial]=useState(null),[error,setError]=useState(''),[working,setWorking]=useState(false);
 const blocked=busy||working;
 async function adjust(action,confirm=false){
  const body={action,expected_revision:p.revision,dry_run:!confirm};
  if(confirm)body.check_id=trial.check_id;
  setWorking(true);setError('');
  const request=()=>api(path+'/score-mix',{method:'POST',body});
  try{
   if(!confirm)setTrial(await request());
   else{await act(request,action==='enable'?'已保存分段配乐音量，可生成预览试听':'已撤回分段配乐音量');setTrial(null)}
  }catch(e){setError(e.message)}finally{setWorking(false)}
 }
 return <div className="ea-adjust">
      <div className="ea-headline"><b>独立配乐音量</b>{r&&mix.available&&<small>本段建议 {mix.sections[idx]?.db||0} dB</small>}</div>
      <p>{mix.reason||'保留现有曲目、口播和动作声，只对音乐做平滑衰减。试听区间保持原有留白。'}</p>
      {mix.active&&<p>{mix.current?'已启用本版分段音量。':'工程节奏或音乐已变化，旧方案暂停生效。'}</p>}
      {trial?<><p className="ea-warn">{trial.action==='enable'?'将压低 '+trial.changed+' 个段落，最大衰减 '+Math.abs(trial.min_db)+' dB。':'将撤回本功能添加的分段音量。'}保存后可从历史版本恢复。</p>
        <button disabled={blocked} className="button primary small" onClick={()=>adjust(trial.action,true)}>确认保存</button>
        <button disabled={working} className="button small" onClick={()=>setTrial(null)}>取消</button></>:<>
        {r&&mix.available&&!mix.current&&<button className="button primary small" disabled={blocked} onClick={()=>adjust('enable')}>预检分段音量</button>}
        {mix.removable&&<button className="button small" disabled={blocked} onClick={()=>adjust('disable')}>撤回调整</button>}
        {r&&mix.current&&<button className="button small" disabled={blocked} onClick={()=>job('preview',{start:Math.max(0,r.start-.5),seconds:Math.min(20,Math.max(1,r.end-r.start+1))})}>生成片段试听</button>}
        {!mix.available&&!mix.active&&<button className="button small" onClick={()=>go('studio')}>查看声音轨道</button>}
      </>}
      {error&&<p className="ea-warn">{error}</p>}
     </div>
}

function Score({data,p,api,path,act,busy,video,job,focus,go,onSelect}){
 const {sections,coverage_label,scope}=data.score,mix=data.mix;
 const [idx,pick]=useState(Math.max(0,focus||0));
 const r=sections[idx]||sections[0];
 const list=useRef(null);
 useEffect(()=>{followSelection(list)},[idx]);
 if(!r)return <div className="ea-empty">没有落在时间线内的字幕，请核对片长与字幕起点。{mix.removable&&<MusicActions {...{mix,p,api,path,act,busy,job,go}}/>}</div>;
 return <div className="ea-score">
   <div className="ea-headline"><Music2 size={17}/><b>配乐节奏</b><small>{sections.length} 段 · {coverage_label}</small></div>
   <div className="ea-chart" aria-label="各段配乐强度建议">
    {sections.map((s,i)=><button key={i} onClick={()=>{pick(i);onSelect(i)}} style={{flex:Math.max(.1,s.end-s.start)}} aria-pressed={s===r}
     title={tc(s.start)+' '+s.title+' '+s.energy} aria-label={tc(s.start)+' '+s.title}><i style={{height:Math.max(3,s.energy)+'%'}}/></button>)}
   </div>
   <div className="ea-axis"><span>00:00</span><span>建议强度　0 – 100</span><span>{tc(data.score.duration)}</span></div>
   <div className="ea-cols">
    <div className="ea-list" ref={list}>{sections.map((s,i)=><button key={i} className="ea-row" onClick={()=>{pick(i);onSelect(i)}} aria-current={s===r}>
      <time>{tc(s.start)}</time><b>{s.title}</b><em>{s.energy}</em><p>{s.cue||s.action}</p></button>)}</div>
    <div className="ea-detail">
     <div className="ea-headline"><b>{r.title}</b><small>{tc(r.start)} – {tc(r.end)}</small></div>
     <h3>{r.cue||r.title}</h3>
     <p className="ea-tip">{r.action}</p>
     <p>{r.reason}{r.music_pct!=null?' 已编排配乐覆盖约 '+r.music_pct+'%。':''}</p>
     {video&&<Clip item={video} label="回看所选视频" at={r.anchor??r.start} start={r.start} end={r.end}/>}
     <MusicActions {...{mix,p,api,path,act,busy,job,go,idx,r}}/>
    </div>
   </div><p className="ea-faint">{scope}</p>
 </div>
}

function followSelection(list){
 const el=list.current,selected=el?.querySelector('[aria-current="true"]');
 if(!selected)return;
 const b=el.getBoundingClientRect(),t=selected.getBoundingClientRect();
 if(t.top<b.top||t.bottom>b.bottom)el.scrollTop+=t.top-b.top-(b.height-t.height)/2;
}

export default function EditAdvice({project:p,busy,api,act,notice,job,go}){
 const path='/projects/'+p.id;
 const [data,setData]=useState(null),[fail,setFail]=useState(''),[settings,apply]=useState({});
 const [term,setTerm]=useState(''),[reveal,setReveal]=useState(''),[allow,setAllow]=useState(false);
 const [section,setSection]=useState(null);
 const [tab,setTab]=useState('cue'),[source,setSource]=useState('auto'),[choice,choose]=useState('');
 const [search,setSearch]=useState(''),[filter,setFilter]=useState(''),[sel,pick]=useState(null);
 const file=useRef(null),list=useRef(null);
 const d=data?.revision===p.revision?data:null;
 useEffect(()=>{
   let alive=true;
   setData(null);setFail('');
   api(path+'/edit-advice',{method:'POST',body:settings}).then(result=>{
    if(!alive)return;
    setData(result);choose(settings.term?result.terms[0]?.name||'':'');
    const combined=allChecks(result);pick(prev=>combined.some(r=>r.index===prev)?prev:order(combined)[0]?.index);
   }).catch(e=>{if(alive)setFail(e.message)});
   return ()=>{alive=false};
 },[p.id,p.revision,settings]);
 const sources=mediaSources(p).filter(s=>s.video).map(s=>({...s,offset:p.exports?.find(e=>'export:'+e.id===s.id)?.start||0}));
 const video=source==='auto'?sources.find(s=>s.full&&!s.stale&&!settings.srt):sources.find(s=>s.id===source);
 const full=React.useMemo(()=>allChecks(d),[d]);
 const rows=cueRows(full,search,filter);
 const r=rows.find(x=>x.index===sel)||rows[0];
 useEffect(()=>{followSelection(list)},[r?.index,tab,search,filter,d]);
 function update(next){
   setSearch('');setFilter('');setSection(null);pick(null);apply(next);
 }
 function reset(srt){
   setTerm('');setReveal('');setAllow(false);setTab('cue');setSource('auto');update(srt?{srt}:{});
 }
 async function read(e){
   const f=e.target.files[0];e.target.value='';if(!f)return;
   try{
    if(f.size>12000000)throw Error('字幕过大，请按章节拆分。');
    const t=new TextDecoder('utf-8',{fatal:true}).decode(await f.arrayBuffer());
    if(!t.trim())throw Error('请选择包含时间码的 SRT 文件。');
    reset(t);
   }catch(err){notice(err instanceof TypeError?'请先将字幕保存为 UTF-8 编码。':err.message,true)}
 }
 function download(){
   const a=document.createElement('a');
   a.href=URL.createObjectURL(new Blob([overview(p,{...d,settings})],{type:'text/html;charset=utf-8'}));
   a.download=p.name+' · 剪辑判断'+(settings.srt?' · 临时字幕':'')+'.html';
   a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
 }
 return <section className="ea">
  <div className="ea-top">
    <div className="ea-tabs">
     <button aria-pressed={tab==='cue'} onClick={()=>{setSection(null);setTab('cue')}}><Film size={16}/>逐句选镜</button>
     <button aria-pressed={tab==='score'} onClick={()=>setTab('score')}><ChartNoAxesColumn size={17}/>配乐节奏</button>
    </div>
    <span className="ea-spacer"/>
    {settings.srt&&<button className="button small" onClick={()=>reset()}>返回工程字幕</button>}
    <input ref={file} hidden type="file" accept=".srt" onChange={read}/>
    <button className="button small" onClick={()=>file.current.click()}><FileText size={14}/>临时读取 SRT</button>
    <button className="button small" disabled={!d?.available} onClick={download}><Download size={14}/>导出判断单</button>
  </div>
  {settings.srt&&<p className="ea-warn">临时 SRT · 只对照素材库，不关联当前剪点，不写入工程。回放请手动选同一版本的视频。</p>}
  {!d?.available?<div className="ea-empty"><ListChecks size={25}/><b>{fail||d?.reason||'正在对照口播、画面与剪点…'}</b>
    {d?.mix?.removable&&<MusicActions mix={d.mix} {...{p,api,path,act,busy,job,go}}/>}
    {fail?<button className="button small" onClick={()=>reset()}>重置并重试</button>:d&&<button className="button small" onClick={()=>go('script')}>文稿与声音</button>}
  </div>:<>
   {!!d.outside&&<p className="ea-warn">有 {d.outside} 句字幕完全超出时间线，已略过。请检查版本和字幕起点。</p>}
   <div className="ea-tools">
    <label>回看视频<select aria-label="回看视频" value={source} onChange={e=>setSource(e.target.value)}>
     <option value="auto">{settings.srt?'请选择同版视频':video&&source==='auto'?'本版 · '+video.label:'使用时间线底片'}</option>
     {sources.map(s=><option value={s.id} key={s.id}>{s.stale?'其他版本 · ':''}{s.label}</option>)}
    </select></label>
    {tab==='cue'&&<>
    <label>参考主体<select value={choice} aria-label="参考主体" onChange={e=>choose(e.target.value)}>
     <option value="">跟随出场提示</option>
     {d.terms.map(t=><option key={t.name} value={t.name} disabled={t.reference==null}>{t.name}　{t.start==null?'未提及':tc(t.start)}</option>)}
    </select></label>
    <details className="ea-rule">
     <summary><RefreshCw size={13}/>{settings.term||settings.allow?'已自定义出场':'出场设置'}</summary>
     <form onSubmit={e=>{e.preventDefault();const options={term:term.trim(),allow};if(settings.srt)options.srt=settings.srt;if(reveal!=='')options.reveal=+reveal;update(options);e.currentTarget.parentElement.open=false}}>
      <label>指定主体和别称<input value={term} required={reveal!==''} onChange={e=>setTerm(e.target.value)} maxLength={420} placeholder="例如 NAS，私有云"/></label>
      <label>允许出场时间（秒）<input type="number" min={0} step="any" max={d.duration} value={reveal} onChange={e=>setReveal(e.target.value)} placeholder="留空跟随第一次提及"/></label>
      <label><input type="checkbox" checked={allow} onChange={e=>setAllow(e.target.checked)}/>允许提前预告</label>
      <button className="button primary small">重新判断</button>
      <button type="button" className="button small" onClick={()=>reset(settings.srt)}>恢复默认</button>
     </form>
    </details></>}
    <span className="ea-spacer"/>
    <small>{d.rows.length} 句　{d.shot_count} 镜　{d.described} 份有描述的素材</small>
   </div>
   {video&&(video.stale||source!=='auto')&&<p className="ea-warn">手动回看仅供对照，请确认版本和起点一致。画面线索仍取自{settings.srt?'素材库':'当前时间线'}。</p>}
   {tab==='score'?<Score data={d} p={p} api={api} path={path} act={act} busy={busy} video={video} job={job} focus={section!=null&&section<d.score.sections.length?section:r?.section} go={go} onSelect={setSection}/>:<>
    <div className="ea-filter">
     {['','early','check','gap','unknown'].map(k=><button key={k} aria-pressed={k===filter} onClick={()=>setFilter(k)}>
       {k==='gap'?'待找素材':states[k]||'全部'} <b>{k==='gap'?d.gaps:k==='early'?d.early_shots+' 镜':k?d.counts[k]||0:full.length}</b></button>)}
     <span className="ea-spacer"/>
     <label><Search size={14}/><input type="search" placeholder="搜索口播或画面" value={search} onChange={e=>setSearch(e.target.value)}/></label>
    </div>
    {(settings.allow||settings.term)&&<p className="ea-warn">{settings.allow?'已允许提前预告，暂不检查提前出场。':'当前仅核对「'+settings.term+'」的出场。'}</p>}
    {r?<div className="ea-cols">
     <div className="ea-list" ref={list}>{rows.map(x=><button className="ea-row" key={x.index} onClick={()=>pick(x.index)} aria-current={x===r}>
      <time>{tc(x.start)}</time><b>{x.title}</b><em className={x.state}>{states[x.state]}</em><p>{x.text}</p>
     </button>)}</div>
     <CueDetail key={r.index+'/'+choice+'/'+video?.id} r={r} data={d} choice={choice} video={video} api={api} path={path} p={p}/>
    </div>:<div className="ea-empty">当前条件下没有对应口播。<button className="button small" onClick={()=>{setFilter('');setSearch('')}}>查看全部</button></div>}
    <p className="ea-faint">{settings.srt?'临时字幕只提供选镜和节奏线索。':d.scope} “待找素材”也可能是描述不足。</p>
   </>}
  </>}
 </section>
}
