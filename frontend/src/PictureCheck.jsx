import React,{useEffect,useRef,useState} from 'react';
import {ScanLine,Download,ChevronLeft,ChevronRight,Pause,Play,StepBack,StepForward,Repeat2,Clapperboard,ArrowDown,Film,RefreshCw,MessagesSquare,Columns2,FileCode2,Pencil,Scan} from 'lucide-react';
import {mediaSources} from './cover-layout.js';
import {types,decisions,clockTime,clampTime,stepTime,contextRange,offsets,rowKey,visibleRows} from './picture-check-utils.js';
import {reviewCsv,reviewMarkers} from './review-handoff.js';
import {exportSheet} from './review-sheet.js';
import {reviewed,handoffRows,legacyMarks,makeNote,changeStatus} from './review-utils.js';
import {Region,NoteForm} from './ReviewNotes.jsx';
import ReviewCompare from './ReviewCompare.jsx';
import './picture-check.css';
import './review.css';
import ShotPolish from './ShotPolish.jsx';

function listSources(p){
  const items=new Map([...(p.assets||[]).map(a=>['asset:'+a.id,a]),...(p.exports||[]).map(e=>['export:'+e.id,e])]);
  const starts=new Map((p.exports||[]).map(e=>[e.id,e.start||0]));
  return mediaSources(p).filter(s=>s.video).map(s=>{
    const sep=s.id.indexOf(':'),source=s.id.slice(0,sep),id=s.id.slice(sep+1);
    const item=items.get(s.id);
    return {...s,key:s.id,source,id,name:item?.name||s.label,offset:source==='export'?starts.get(id)||0:0};
  });
}

function download(content,meta,xml,html=false){
  const link=document.createElement('a');
  link.href=URL.createObjectURL(new Blob([content],{type:html?'text/html;charset=utf-8;':xml?'application/xml;charset=utf-8;':'text/csv;charset=utf-8;'}));
  const name=(meta.name||'视频').replace(/[\\/:*?"<>|]/g,'_');
  link.download=name+(html?'-返修图单.html':xml?'-返修标记.xml':'-画面体检.csv');
  link.click();setTimeout(()=>URL.revokeObjectURL(link.href),2000);
}

function Tool({label,children,...props}){
  return <button type="button" className="pc-tool" aria-label={label} title={label} {...props}>{children}</button>;
}

function Viewer({source,report,active,rows,index,select,autoplay,rate,setRate,loop,setLoop,notice,api,path,sources,book,draft,setDraft,commit,saving,edit,setEdit}){
  const video=useRef(null),stop=useRef(null),pending=useRef(null);
  const [now,setNow]=useState(0),[duration,setDuration]=useState(0),[playing,setPlaying]=useState(false);
  const [failed,setFailed]=useState(false);
  const [reference,choose]=useState(''),[split,setSplit]=useState(false);
  const others=sources.filter(o=>o.key!==source.key),other=others.find(o=>o.key===reference);
  const length=duration||report?.duration||0, fps=Number(report?.fps||book?.fps||source.fps||0);
  const offset=offsets(report||source),hasVideo=duration>0&&!failed;
  useEffect(()=>{
    // A cached local file can finish loading while Suspense is mounting.
    // Read the current state as well as listening for subsequent changes.
    const v=video.current;
    const sync=()=>{
      if(v.error){setFailed(true);return}
      if(v.readyState<1)return;
      const d=Number.isFinite(v.duration)&&v.duration>0?v.duration:report?.duration;
      if(d>0){setDuration(d);setFailed(false)}
    };
    const events=['loadedmetadata','durationchange','canplay','loadeddata'];
    events.forEach(k=>v.addEventListener(k,sync));
    sync();
    return ()=>events.forEach(k=>v.removeEventListener(k,sync));
  },[source.url,report?.duration]);
  const [a,b]=contextRange(active,length);
  const safePlay=v=>{
    v.playbackRate=rate;
    v.play().catch(e=>{
      if(e.name!=='AbortError'&&video.current===v)notice('请在播放器中重试，或换用兼容的预览文件',true);
    });
  };
  function seek(t){
    const v=video.current;
    if(!v||!hasVideo)return;
    v.pause();stop.current=null;
    v.currentTime=clampTime(t,Math.max(0,duration-.001));setNow(v.currentTime);
  }
  function excerpt(){
    const v=video.current;
    if(!v||!hasVideo||!active)return;
    stop.current={a,b};v.currentTime=a;safePlay(v);
  }
  function toggle(){
    const v=video.current;
    if(!v||!hasVideo)return;
    if(!v.paused){v.pause();return}
    if(active&&v.currentTime>=a&&v.currentTime<b)stop.current={a,b};
    else stop.current=null;
    safePlay(v);
  }
  function step(dir){
    if(hasVideo&&fps>0)seek(stepTime(video.current.currentTime,dir,fps,duration));
  }
  function update(v){
    setNow(v.currentTime);
    if(!stop.current||v.paused||v.seeking||v.currentTime<stop.current.b-.005)return;
    if(loop){v.currentTime=stop.current.a;return}
    const limit=stop.current.b;stop.current=null;v.pause();v.currentTime=Math.min(limit,duration);
  }
  const token=active?rowKey(active):'';
  useEffect(()=>{
    if(!hasVideo)return;
    if(draft)return;
    if(active&&autoplay?.key===token&&pending.current!==autoplay){
      pending.current=autoplay;excerpt();
    }else if(active)seek(active.peak+.1/(fps||30));
    else{video.current.pause();stop.current=null}
  },[token,report?.scan_id,hasVideo,autoplay]);
  useEffect(()=>{if(video.current)video.current.playbackRate=rate},[rate,duration]);
  useEffect(()=>{
    if(!playing)return;
    const t=setInterval(()=>{if(video.current)update(video.current)},45);
    return ()=>clearInterval(t);
  },[playing,loop,duration]);
  function begin(note){
    if(!hasVideo||!book||saving||draft)return;
    const v=video.current;
    v.pause();stop.current=null;choose('');
    if(note)seek(note.at+.08/(fps||30));
    setDraft(note||makeNote(v.currentTime,fps,book.duration,report?.variable_timing));
  }
  useEffect(()=>{if(edit){begin(edit);setEdit(null)}},[edit]);
  function keyboard(e){
    if(e.target!==e.currentTarget||e.ctrlKey||e.altKey||e.metaKey)return;
    if(e.key==='m'||e.key==='M')begin();
    else if(e.key===' ')toggle();
    else if(e.key==='ArrowLeft')step(-1);
    else if(e.key==='ArrowRight')step(1);
    else if(!draft&&e.key==='ArrowUp'&&index>0)select(rows[index-1]);
    else if(!draft&&e.key==='ArrowDown'&&index+1<rows.length)select(rows[index+1]);
    else return;
    e.preventDefault();
  }
  return <div className="pc-viewer">
    <div className={'rv-display'+(other?' compare':'')+(other&&split?' split':'')}>
    <div className="pc-stage" role="group" tabIndex={0} aria-label="预览画面，空格播放或暂停，左右逐帧，上下切换疑点，M 添加批注" onKeyDown={keyboard} onClick={toggle}>
      <video src={source.url} ref={video} preload="auto" playsInline
        onError={()=>setFailed(true)} onPlay={()=>setPlaying(true)} onPause={()=>setPlaying(false)}
        onEnded={e=>{if(loop&&stop.current){e.target.currentTime=stop.current.a;safePlay(e.target)}}}
        onTimeUpdate={e=>update(e.target)}/>
      {!other&&hasVideo&&<Region video={video} draft={draft} setDraft={setDraft} note={active?.note} now={now} disabled={saving}/>}
      {failed?<p>浏览器无法播放这个文件。可以继续查看清单，或换用 H.264 预览。</p>:!hasVideo?<p>正在读取画面…</p>:null}
    </div>
    {other&&<ReviewCompare key={other.key} main={video} activeKey={token} {...{source,others,choose,other,api,path,split,setSplit}}/>}
    </div>
    <div className="pc-transport">
      <div className="pc-line">
        <span>{source.source==='asset'?'素材':'文件'} <b>{clockTime(now)}</b> / {clockTime(length)}</span>
        {source.source==='export'&&offset>0&&<span>时间线 <b>{clockTime(now+offset)}</b></span>}
        {fps>0&&<span>{+fps.toFixed(3)} fps</span>}
      </div>
      <div className="pc-seek">
        <input aria-label="画面播放位置" type="range" min={0} max={length||1} step={.001} disabled={!hasVideo}
          value={Math.min(now,length)} onChange={e=>seek(+e.target.value)}/>
        {length>0&&rows.map(row=><i key={rowKey(row)} className={(active===row?'selected ':'')+(row.note?'manual':'')} style={{left:(100*row.peak/length)+'%'}}/>)}
      </div>
      <div className="pc-line pc-controls">
        <Tool label="上一帧" disabled={!hasVideo||!fps} onClick={()=>step(-1)}><StepBack size={16}/></Tool>
        <Tool label={playing?'暂停':'播放'} disabled={!hasVideo} onClick={toggle}>{playing?<Pause size={18}/>:<Play size={18}/>}</Tool>
        <Tool label="下一帧" disabled={!hasVideo||!fps} onClick={()=>step(1)}><StepForward size={16}/></Tool>
        <button className="button small" disabled={!active||!hasVideo||!!draft} onClick={excerpt}>回放前后</button>
        <button className="button small" disabled={!active||!hasVideo} onClick={()=>seek(active.peak+.1/(fps||30))}>定位疑点</button>
        <Tool label="循环片段" aria-pressed={loop} disabled={!hasVideo||!active} onClick={()=>{if(!loop)excerpt();setLoop(!loop)}}><Repeat2 size={17}/></Tool>
        <span className="rv-divider-tools"/>
        <button className="button small rv-add" disabled={!hasVideo||!book||saving||!!draft} title="暂停并批注当前画面 (M)" onClick={()=>begin()}><MessagesSquare size={14}/>加批注</button>
        {others.length>0&&<button className="button small rv-toggle" disabled={!hasVideo||!!draft} aria-pressed={!!other} onClick={()=>choose(other?'':others[0].key)}><Columns2 size={14}/>版本对照</button>}
        <div className="pc-chips" role="group" aria-label="回放速度">{[.5,1].map(r=><button key={r} aria-pressed={rate===r} onClick={()=>setRate(r)}>{r}×</button>)}</div>
      </div>
    </div>
    {draft&&book&&<NoteForm {...{draft,setDraft,commit,saving,now,offset}} exists={book.notes.some(n=>n.id===draft.id)} duration={book.duration}/>}
  </div>;
}

export default function PictureCheck({project:p,api,busy,jobs=[],act,notice,go,job}){
  const sources=listSources(p);
  const [picked,setPicked]=useState(sources[0]?.key||'');
  const source=sources.find(s=>s.key===picked)||sources[0],key=source?.key;
  const [data,setData]=useState(null),[error,setError]=useState(''),[loading,setLoading]=useState(false);
  const [lastId,setLastId]=useState(''),[reload,setReload]=useState(0),[sending,setSending]=useState(false);
  const [kind,setKind]=useState(''),[state,setState]=useState(''),[sort,setSort]=useState('time');
  const [pick,setPick]=useState(''),[autoplay,setAutoplay]=useState(null);
  const [rate,setRate]=useState(1),[loop,setLoop]=useState(false);
  const [draft,setDraft]=useState(null),[edit,setEdit]=useState(null);
  const [saving,setSaving]=useState(false),[saveError,setSaveError]=useState('');
  const lock=useRef(false),generation=useRef(0);
  const repair=useRef(null),list=useRef(null);
  const path='/projects/'+p.id;
  const currentJob=jobs.find(j=>j.id===lastId);
  const scanning=jobs.find(j=>j.kind==='画面体检'&&['queued','running'].includes(j.status));
  const done=jobs.filter(j=>j.kind==='画面体检'&&j.status==='done').map(j=>j.id).join(',');
  const report=data?.key===key?data?.report:null;
  const book=data?.key===key?data.book:null;
  const {all,marks}=reviewed(report,book),rows=visibleRows(all,marks,kind,state,sort);
  const [count,setCount]=useState(null),sheet=useRef(null);
  const locked=!!draft||saving||count!==null;
  useEffect(()=>()=>sheet.current?.abort(),[key]);
  const active=rows.find(r=>rowKey(r)===pick)||rows[0],index=rows.indexOf(active);
  const offset=offsets(report||source);
  const select=row=>{if(locked)return;const k=rowKey(row);setPick(k);setAutoplay({key:k})};
  useEffect(()=>{
    setData(null);setKind('');setState('');setPick('');setAutoplay(null);setDraft(null);setEdit(null);setSaveError('');setError('');setLastId('');
  },[p.id,key]);
  useEffect(()=>{
    if(!source){setLoading(false);return}
    let live=true;
    const started=generation.current;
    setLoading(true);setError('');
    const params='?source='+source.source+'&id='+encodeURIComponent(source.id);
    Promise.all([api(path+'/picture-check'+params),api(path+'/review-notes'+params)]).then(([r,notes])=>{
      if(!live)return;
      const hasReport=r.available&&r.id===source.id&&r.source===source.source&&r.fingerprint===notes.source_fingerprint;
      let old={};
      if(hasReport&&!notes.version){
        try{old=legacyMarks(r,notes,localStorage.getItem('yx.picture.'+p.id+'.'+key+'.'+r.scan_id))}catch{}
      }
      setData(prev=>{
        const same=prev?.key===key&&prev.book?.fingerprint===notes.fingerprint;
        const newer=same&&(prev.book.version>notes.version||started!==generation.current);
        if(!same&&draft&&prev?.key===key)return prev;
        return {key,report:hasReport?r:null,book:newer?prev.book:{...notes,marks:{...old,...notes.marks}},
          legacy:newer?prev.legacy:!!Object.keys(old).length,expired:r.expired||r.available&&!hasReport};
      });
      if(!draft&&started===generation.current)setSaveError('');
    }).catch(e=>{if(live)setError(e.message)}).finally(()=>{if(live)setLoading(false)});
    return ()=>{live=false};
  },[p.id,p.revision,key,done,reload]);
  useEffect(()=>{
    const box=list.current,el=box?.querySelector('[aria-current="true"]');
    if(!el)return;
    const start=el.offsetTop,end=start+el.offsetHeight;
    if(start<box.scrollTop)box.scrollTop=start;
    else if(end>box.scrollTop+box.clientHeight)box.scrollTop=end-box.clientHeight;
  },[pick,index,sort,kind,state]);
  async function start(){
    if(!source||sending||scanning||busy)return;
    setSending(true);
    try{
      const result=await act(()=>api(path+'/jobs',{method:'POST',body:{kind:'picture_check',source:source.source,id:source.id}}));
      if(result?.job_id)setLastId(result.job_id);
    }finally{setSending(false)}
  }
  async function save(changes){
    if(!book||lock.current)return false;
    lock.current=true;setSaving(true);setSaveError('');generation.current++;
    try{
      const body={source:source.source,id:source.id,expected_version:book.version,fingerprint:book.fingerprint,
        notes:changes.notes,marks:changes.marks};
      const stored=await api(path+'/review-notes',{method:'POST',body});
      setData(prev=>prev?.key===key&&prev.book.fingerprint===stored.fingerprint?{...prev,book:stored,legacy:false}:prev);
      return true;
    }catch(e){setSaveError(e.message);return false}
    finally{lock.current=false;setSaving(false)}
  }
  async function mark(choice){
    if(!active||locked||!book)return;
    if(!await save(changeStatus(book,active,choice)))return;
    if(state&&state!==choice){
      const nearby=rows[index+1]||rows[index-1];setPick(nearby?rowKey(nearby):'');setAutoplay(null);
    }
  }
  async function commit(next){
    if(!book||!draft)return;
    const notes=book.notes.filter(n=>n.id!==draft.id);
    if(next)notes.push(next);
    if(!await save({notes,marks:book.marks}))return;
    setDraft(null);setState('');setKind('');setAutoplay(null);setPick(next?'manual:'+next.id:'');
  }
  async function exportReview(xml,html=false){
    if(locked||!book)return;
    try{
      const meta={name:source.name,source:source.source,width:book.width,height:book.height,
        duration:book.duration,offset,fps:book.fps,scan_id:report?.scan_id,stale,variable:!!report?.variable_timing};
      const rows=handoffRows(all,marks);
      const check=async()=>{
        const latest=await api(path+'/review-notes?source='+source.source+'&id='+encodeURIComponent(source.id));
        if(latest.fingerprint!==book.fingerprint||latest.version!==book.version)throw Error('视频或复核记录已更新，请重新载入后再导出。');
      };
      if(html){
        const controller=new AbortController();
        sheet.current=controller;setCount(0);
        await check();
        const content=await exportSheet(source.url,rows,meta,controller.signal,setCount);
        await check();
        if(!controller.signal.aborted)download(content,meta,false,true);
      }else{
        await check();
        download(xml?reviewMarkers(rows,meta):reviewCsv(rows,meta),meta,xml);
      }
    }catch(e){if(e.name!=='AbortError')notice(e.message,true)}
    finally{if(html){sheet.current=null;setCount(null)}}
  }
  function changeFilter(setter,value){setter(value);setPick('');setAutoplay(null)}
  function showRepair(){
    const el=repair.current?.querySelector('details');
    if(el)el.open=true;
    repair.current?.scrollIntoView({behavior:'smooth',block:'start'});
  }
  const repairButton=<button className="button small" onClick={showRepair}>等长试修<ArrowDown size={14}/></button>;
  const stale=source?.stale||report?.stale;
  const unresolved=all.filter(r=>!marks[rowKey(r)]||marks[rowKey(r)]==='pending').length;
  const repairs=all.filter(r=>marks[rowKey(r)]==='repair').length;
  return <section className="pc-panel">
    <div className="pc-toolbar">
      {source?<select aria-label="体检视频" value={source.key} disabled={!!scanning||sending||locked} onChange={e=>setPicked(e.target.value)}>
        {['export','asset'].map(type=>{
          const group=sources.filter(s=>s.source===type);
          return group.length?<optgroup key={type} label={type==='export'?'工作台导出':'视频素材'}>{group.map(s=><option key={s.key} value={s.key}>{s.stale?'旧版 · ':''}{s.label}</option>)}</optgroup>:null;
        })}
      </select>:<strong>暂时没有可检查的视频</strong>}
      {source?<button className="button primary" disabled={!!busy||!!scanning||sending||loading||locked||data?.legacy} onClick={start}><ScanLine size={16}/>{scanning?'体检中 '+Math.round(scanning.progress)+'%':report?'重新体检':'开始体检'}</button>:
       <button className="button primary" onClick={()=>go('assets')}><Film size={15}/>去素材库</button>}
      <button className="button small" disabled={!book||locked||(!report&&!all.length)} title="包含全部疑点、手动批注和复核状态" onClick={()=>exportReview(false)}><Download size={15}/>导出 CSV</button>
      {count===null?<button className="button small" disabled={!repairs||locked} title="含需修位置的画面和批注，可离线打开或打印" onClick={()=>exportReview(false,true)}><MessagesSquare size={15}/>返修图单</button>:
       <button className="button small" onClick={()=>sheet.current?.abort()}>取消取帧 {count}/{repairs}</button>}
      <button className="button small" disabled={!repairs||locked||report?.variable_timing} title="仅将需修项导出为独立的 Premiere 标记序列" onClick={()=>exportReview(true)}><FileCode2 size={15}/>返修 XML{repairs?' · '+repairs:''}</button>
      {repairButton}
    </div>
    {data?.legacy&&<p className="pc-warn">发现此浏览器的旧版标记。可同步到工程，保留给下次体检。 <button className="button small" disabled={locked} onClick={()=>save(book)}>同步旧标记</button></p>}
    {data?.expired&&<p className="pc-warn">这份体检报告对应的视频已变化，请重新体检。</p>}
    {saveError&&<p role="alert" className="pc-warn">{saveError} {draft?'请先复制输入内容，再取消批注并重新载入。':<button className="button small" disabled={locked} onClick={()=>setReload(n=>n+1)}>重新载入</button>}</p>}
    {stale&&<p className="pc-warn">这是旧版导出，时间码按当时的版本显示。请核对当前镜头与时长。</p>}
    {report?.variable_timing&&<p className="pc-warn">视频帧间隔不固定。体检按实际时间戳定位，手动步进按平均帧率估算。</p>}
    {error&&<p className="pc-warn">{error} <button className="button small" onClick={()=>setReload(n=>n+1)}><RefreshCw size={14}/>重试</button></p>}
    {currentJob?.status==='error'&&<p className="pc-warn">{currentJob.message}</p>}
    {scanning&&<div className="pc-progress"><progress value={scanning.progress} max="100"/><span>{scanning.message}{report?' · 正在显示上次结果':''}</span></div>}
    {source&&<div className="pc-grid">
      <div className="pc-card pc-main">
        <Viewer key={p.id+':'+key} {...{source,report,active,rows,index,select,autoplay,rate,setRate,loop,setLoop,notice,api,path,sources,book,draft,setDraft,commit,edit,setEdit}} saving={saving||count!==null}/>
        {active&&!draft&&<div className="pc-detail">
          <div className="pc-line">
            <strong>{active.note?.category||types[active.kind]||active.kind}</strong>
            <span>{clockTime(active.start+offset)}{active.end!==active.start?' – '+clockTime(active.end+offset):''}</span>
            {Number.isInteger(active.scene_index)&&<span>镜头 {active.scene_index+1}</span>}
            {active.note&&<button className="button small" disabled={locked} onClick={()=>setEdit(active.note)}><Pencil size={13}/>编辑批注</button>}
            <div className="pc-chips">{Object.entries(decisions).map(([v,label])=><button key={v}
              aria-pressed={(marks[rowKey(active)]||'pending')===v} disabled={locked} onClick={()=>mark(v)}>{label}</button>)}</div>
          </div>
          <p>{active.detail}</p>
        </div>}
      </div>
      <aside className="pc-card pc-results">
        <div className="pc-line pc-heading"><strong>审片清单</strong>{book&&<small>{unresolved} 待查 · {repairs} 需修 / {all.length}</small>}
          <Tool label="上一处" disabled={locked||index<1} onClick={()=>select(rows[index-1])}><ChevronLeft size={16}/></Tool>
          <Tool label="下一处" disabled={locked||index<0||index+1>=rows.length} onClick={()=>select(rows[index+1])}><ChevronRight size={16}/></Tool>
        </div>
        {(!!report||!!all.length)&&<>
          <div className="pc-filters">
            <select disabled={locked} aria-label="疑点类型" value={kind} onChange={e=>changeFilter(setKind,e.target.value)}>
              <option value="">全部类型</option>{Object.entries(types).map(([v,label])=><option key={v} value={v}>{label} · {all.filter(r=>r.kind===v).length}</option>)}
            </select>
            <select disabled={locked} aria-label="复核状态" value={state} onChange={e=>changeFilter(setState,e.target.value)}>
              <option value="">全部状态</option>{Object.entries(decisions).map(([v,label])=><option key={v} value={v}>{label}</option>)}
            </select>
            <select disabled={locked} aria-label="排列顺序" value={sort} onChange={e=>setSort(e.target.value)}>
              <option value="time">时间顺序</option><option value="score">优先复核</option>
            </select>
          </div>
          <small>{source.source==='asset'?'素材时间':stale?'旧版时间线':'时间线'} · 点击回放前后各 1 秒</small>
        </>}
        {rows.length?<div ref={list} className="pc-list">{rows.map(r=>{
          const k=rowKey(r),status=marks[k]||'pending';
          return <button key={k} disabled={locked} aria-current={active===r} onClick={()=>select(r)}>
            <span>{clockTime(r.peak+offset)}</span><b>{r.note&&<MessagesSquare size={12}/>}{r.note?.category||types[r.kind]||r.kind}{r.note?.rect&&<Scan size={12}/>}</b>
            <small data-mark={status}>{decisions[status]}</small><p>{r.detail}</p>
          </button>;
        })}</div>:<div className="pc-empty"><Clapperboard size={26}/><p>{loading?'正在读取报告…':scanning?'正在检查画面，完成后自动更新。':error?'暂时无法读取报告。':all.length?'当前筛选下没有记录。':!report?'直接在当前帧加批注，或开始体检，查找虚焦、抖动、卡顿和闪帧。':'没有发现明显疑点，仍建议检查重点镜头。'}</p></div>}
        {book&&<div className="pc-saved rv-save">
          <small aria-live="polite">{saving?'正在保存…':saveError?'尚未保存':draft?'编辑中 · 尚未保存':data.legacy?'旧标记等待同步':book.version?'已保存到工程 · 第 '+book.version+' 版':'批注按视频保存在工程中'}</small>
          <Tool label="重新读取批注" disabled={locked||loading} onClick={()=>setReload(n=>n+1)}><RefreshCw size={13}/></Tool>
        </div>}
      </aside>
    </div>}
    <p className="pc-note">{report&&<b>{Number(report.frames_scanned).toLocaleString()} 帧 · {report.created}　</b>}{report?.scope||'这里只列出需要目视复核的候选片段，不自动修改素材或工程。'}</p>
    <div ref={repair} className="pc-repair"><ShotPolish project={p} sceneId={source?.source==='export'&&!stale?active?.scene_id||'':''} {...{api,busy,act,notice,job}}/></div>
  </section>;
}
