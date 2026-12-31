import React,{useEffect,useRef,useState} from 'react';
import {LockKeyhole,Unlock,Play,FileText,Download,FolderOpen,Check,RefreshCw,Clapperboard,AudioLines,ChevronLeft,ChevronRight} from 'lucide-react';
import './cut-review.css';

const categories={order:'错序',missing:'漏段',repeat:'重复起句',wording:'措辞差异',visual:'画面时机'};
const stamp=t=>{const ms=Math.round(t*1000);return [Math.floor(ms/60000),Math.floor(ms/1000)%60].map(n=>String(n).padStart(2,'0')).join(':')+'.'+String(ms%1000).padStart(3,'0')};
const keyOf=q=>[q.kind,q.start,q.end,q.script_start,q.term,q.text].join('|');
const checkpointKey=p=>'yx.cut-review.'+p.id+'.'+p.revision;
const readChecks=p=>{try{return new Set(JSON.parse(sessionStorage.getItem(checkpointKey(p))||'[]'))}catch{return new Set()}};

function Controls({project:p,save,busy}) {
 const c=p.caption_style||{};
 const [locks,setLocks]=useState(p.cut_locks||{}),[fixed,setFixed]=useState(!!c.fixed_baseline);
 const [size,setSize]=useState(c.font_size||p.caption_size||48);
 const currentY=c.y??({top:.15,center:.5,lower_third:.8}[c.position]??.887);
 const [y,setY]=useState(Math.round(1000*currentY)/10);
 const [words,setWords]=useState((c.highlight_words||[]).join('，'));
 const targets=[
  ['format','画幅与帧率',p.width+' × '+p.height+' · '+Number(p.fps.toFixed(3))+' fps',true],
  ['script','原稿正文',p.script?.trim()?'保留原文与段落顺序':'请先导入文稿',!!p.script?.trim()],
  ['dialogue','口播与原声','保持选段、顺序和成片时长',!!(p.narration||p.mix_path||p.scenes.length)],
  ['captions','字幕与时间码',p.captions.length?p.captions.length+' 条，样式仍可调整':'请先导入或生成字幕',!!p.captions.length]
 ];
 const selected=targets.filter(([k])=>locks[k]).length;
 const patch={fixed_baseline:fixed};
 if(fixed) Object.assign(patch,{font_size:Number(size),y:Number(y)/100,highlight_words:[...new Set(words.split(/[，,、\n]/).map(w=>w.trim()).filter(Boolean))]});
 const dirty=targets.some(([key])=>!!locks[key]!==!!p.cut_locks?.[key]);
 const subtitleChanged=!p.production&&(fixed!==!!c.fixed_baseline||(fixed&&(
    Number(size)!==(c.font_size||p.caption_size||48)||Number(y)!==Math.round(1000*currentY)/10||
    JSON.stringify(patch.highlight_words)!==JSON.stringify(c.highlight_words||[]))));
 return <form className="cr-card cr-controls" onSubmit={e=>{e.preventDefault();save({locks,...(subtitleChanged?{subtitle:patch}:{})})}}>
  <div className="cr-head"><strong>定稿保护</strong><small>{selected} / 4</small></div>
  <p>勾选并保存后，手动和 Agent 修改都要遵守。原声锁定时仍可等长替换静音画面。</p>
  {targets.map(([k,label,hint,ok])=><button type="button" key={k} className="cr-switch" aria-pressed={!!locks[k]} disabled={busy||(!ok&&!locks[k])} onClick={()=>setLocks({...locks,[k]:!locks[k]})}>
    {locks[k]?<LockKeyhole size={16}/>:<Unlock size={16}/>}<span>{label}<small>{hint}</small></span><i/></button>)}
  <div className="cr-head cr-split"><strong>口播字幕</strong><small>{fixed?'固定基线':'沿用排版'}</small></div>
  {p.production?<p>精剪已锁定，返回源时间线后可改样式。</p>:<>
   <button type="button" className="cr-switch" aria-pressed={fixed} disabled={busy} onClick={()=>setFixed(!fixed)}><span>全片统一字号和高度<small>多行字幕以末行对齐</small></span><i/></button>
   {p.width>p.height&&<button type="button" className="cr-preset" disabled={busy} onClick={()=>{setFixed(true);setSize(66);setY(88.7)}}>套用数码笔记横屏排版 · 66 / 88.7%</button>}
   {fixed&&<fieldset disabled={busy}>
    <div className="cr-pair">
     <label>字号 · 短边 1080<input type="number" min="18" max="120" required value={size} onChange={e=>setSize(e.target.value)}/></label>
     <label>距顶部 %<input type="number" min="5" max="95" step="0.1" required value={y} onChange={e=>setY(e.target.value)}/></label>
    </div>
    <label>重点词<input placeholder="多个词用逗号分开" value={words} onChange={e=>setWords(e.target.value)}/></label>
    <small>输出字号约 {Math.round(size*Math.min(p.width,p.height)/1080)} px，末行基线在第 {Math.round(y*p.height/100)} 像素。过长的句子会提示拆分。</small>
   </fieldset>}
  </>}
  <button className="button primary cr-save" disabled={busy||(!dirty&&!subtitleChanged)}><Check size={15}/>保存保护和排版</button>
 </form>
}

function download(p,report,done){
 const lines=['# '+p.name+' · 原稿复核 r'+p.revision,'',report.scope,''];
 for(const row of report.issues){
   lines.push('## '+stamp(row.start)+' – '+stamp(row.end)+'  '+categories[row.kind]+'  '+(done.has(keyOf(row))?'已核对':'待核对'),
             row.note, '','原稿　'+(row.script_text||'—'),'','字幕　'+row.text,'');
 }
 const a=document.createElement('a');
 a.href=URL.createObjectURL(new Blob([lines.join('\n')],{type:'text/markdown;charset=utf-8'}));
 a.download=p.name+'-原稿复核-r'+p.revision+'.md';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000);
}

export default function CutReview({project:p,busy,api,act,notice,go,job}){
 const [data,setData]=useState(null),[fail,setFail]=useState(''),[scan,setScan]=useState(0);
 const [filter,setFilter]=useState('all'),[done,setDone]=useState(()=>readChecks(p)),[pick,setPick]=useState('');
 const [local,setLocal]=useState(null),[source,setSource]=useState('');
 const player=useRef(null),file=useRef(null),stop=useRef(null),screen=useRef(null);
 const path='/projects/'+p.id;
 useEffect(()=>{
  let alive=true;
  setData(null);setFail('');setFilter('all');setPick('');setDone(readChecks(p));
  (async()=>{
   let info=await api(path+'/cut-review?limit=500');
   while(alive&&info.issues.length<info.total){
    const next=await api(path+'/cut-review?limit=500&offset='+info.issues.length);
    if(info.revision!==next.revision||!next.issues.length)throw Error('工程已更改，请重新检查');
    info.issues.push(...next.issues);
   }
   if(alive&&info.revision===p.revision)setData(info);
   else if(alive)setFail('工程已更改，请刷新后复查');
  })().catch(err=>alive&&setFail(err.message));
  return ()=>{alive=false};
 },[p.id,p.revision,scan]);
 useEffect(()=>()=>{if(local)URL.revokeObjectURL(local.url)},[local]);
 const exports=[...p.exports].reverse().map(x=>({id:x.id,label:x.name+' · r'+x.revision,url:'/api'+path+'/exports/'+x.id,start:x.start||0,duration:x.duration,stale:x.revision!==p.revision})).sort((x,y)=>Number(x.stale)-Number(y.stale));
 const sources=local?[local,...exports]:exports;
 const current=sources.find(x=>x.id===source)||sources[0];
 const rows=(data?.issues||[]).filter(r=>filter==='all'||r.kind===filter||filter==='pending'&&!done.has(keyOf(r)));
 const active=rows.find(q=>keyOf(q)===pick)||rows[0];
 const index=rows.indexOf(active);
 function selectRow(row){
  if(!row)return;
  setPick(keyOf(row));
  if(current)play(row.start,row.end);
  const view=screen.current;
  if(view&&view.getBoundingClientRect().top<0)view.scrollIntoView({block:'start'});
 }
 const save=body=>act(()=>api(path+'/cut-settings',{method:'POST',body:{expected_revision:p.revision,...body}}),'已保存定稿保护与字幕排版');
 function play(start,end){
  const v=player.current;
  if(!v||!current)return;
  const limit=current.duration||v.duration;
  if(!v.readyState||!Number.isFinite(limit))return notice('请等待视频加载完成，或选择其他审片文件',true);
  if(start<current.start-.001||start>=current.start+limit){
   v.pause();stop.current=null;
   return notice('当前文件未覆盖这个时刻，请选择对应版本或完整成片',true);
  }
  stop.current=Math.min(end-current.start+1,limit);
  v.currentTime=Math.max(0,start-current.start-1);
  v.play().catch(error=>{
   // Pausing or switching issues/files during a seek cancels the old play promise.
   if(error.name==='AbortError'||player.current!==v)return;
   notice('请在播放器中开始播放，或选择浏览器能解码的文件',true);
  });
 }
 function mark(q){
  const next=new Set(done),k=keyOf(q);
  if(next.has(k))next.delete(k);else next.add(k);
  setDone(next);
  try{sessionStorage.setItem(checkpointKey(p),JSON.stringify([...next]))}catch{}
 }
 function loadLocal(e){
  const f=e.target.files[0];if(!f)return;
  setLocal({id:'local',start:0,label:f.name+' · 本地',url:URL.createObjectURL(f)});
  setSource('local');e.target.value='';
 }
 return <div className="cut-review">
  <section className="cr-body">
   <div className="cr-card cr-score">
    <div><small>原稿段落已定位</small><b>{data?.script_count?data.matched_count+' / '+data.script_count:'—'}</b></div>
    <div><small>时间字幕</small><b>{data?.caption_count??'—'}</b></div>
    <div><small>本次待核对</small><b>{data?Math.max(0,data.total-done.size):'—'}</b></div>
    <span/>
    <button className="button small" disabled={!data?.issues.length} onClick={()=>download(p,data,done)}><Download size={15}/>清单</button>
    <button className="button small" onClick={()=>setScan(a=>a+1)}><RefreshCw size={14}/>复查</button>
   </div>
   <div className="cr-card cr-play" ref={screen}>
    <div className="cr-head"><strong>对照回放</strong>
     {active&&<div className="cr-nav"><button aria-label="上一处" disabled={index<=0} onClick={()=>selectRow(rows[index-1])}><ChevronLeft size={16}/></button>
      <small>{index+1} / {rows.length}</small>
      <button aria-label="下一处" disabled={index>=rows.length-1} onClick={()=>selectRow(rows[index+1])}><ChevronRight size={16}/></button></div>}
     <button className="button small" onClick={()=>file.current.click()}><FolderOpen size={15}/>选择本地成片</button>
    </div>
    <input type="file" hidden ref={file} accept="audio/*,video/*" onChange={loadLocal}/>
    {current&&<select aria-label="审片文件" value={current.id} onChange={e=>{stop.current=null;setSource(e.target.value)}}>{sources.map(s=><option key={s.id} value={s.id}>{s.label}</option>)}</select>}
    {current?.stale&&<p className="cr-warn">此文件来自另一个版本，请确认时间码仍然一致。</p>}
    {current&&<video key={current.url} controls preload="metadata" ref={player} src={current.url} onLoadedMetadata={()=>{stop.current=null}} onTimeUpdate={e=>{if(!e.currentTarget.seeking&&stop.current!=null&&e.currentTarget.currentTime>=stop.current){e.currentTarget.pause();stop.current=null}}}/>}
    {active&&<div className="cr-detail">
     <div className="cr-head"><strong>{categories[active.kind]} · {stamp(active.start)}</strong><small>{active.script_start?'原稿第 '+active.script_start+' 段':''}</small></div>
     {active.script_text&&<div><small>原稿</small>{active.script_text}</div>}<div><small>字幕</small>{active.text}</div>
     <p>{active.note}</p>
     <footer>
      {current?<button className="button primary small" onClick={()=>play(active.start,active.end)}><Play size={15}/>回放前后</button>:
       <button className="button primary small" onClick={()=>file.current.click()}><AudioLines size={15}/>载入成片回听</button>}
      {current&&active.expected_start!=null&&<button className="button small" onClick={()=>play(active.expected_start,active.expected_start+2)}>播放对照点</button>}
      {!current&&p.scenes.length>0&&<button className="button small" disabled={busy} onClick={()=>job('preview',{start:Math.max(0,active.start-1.5),seconds:Math.min(60,Math.max(5,active.end-active.start+3))})}>生成片段预览</button>}
      <button className="button small" onClick={()=>mark(active)}><Check size={15}/>{done.has(keyOf(active))?'撤销核对':'标为已核对'}</button>
     </footer>
    </div>}
    {!current&&<p>本地成片从 00:00 对齐，只在浏览器中播放。也可以选择工作台导出的预览。</p>}
   </div>
   <div className="cr-card cr-list">
    <div className="cr-head"><strong>复核清单</strong><small>r{p.revision} · 核对标记仅保留在当前标签页和版本</small></div>
    {fail?<p className="cr-warn">{fail}</p>:!data?<p>正在与原稿比对…</p>:<>
     {!data.available||!data.script_count?<div className="cr-empty"><span>{data.reason||'没有可匹配的原文，仅检查字幕与镜头线索。'}</span><button className="button small" onClick={()=>go('script')}><FileText size={15}/>导入文稿或字幕</button></div>:null}
     <div className="cr-tabs">{Object.entries({all:'全部',pending:'待核对',...categories}).map(([k,label])=><button key={k} className={filter===k?'sel':''} onClick={()=>setFilter(k)}>{label} {k==='all'?data.total:k==='pending'?data.total-done.size:data.counts[k]||0}</button>)}</div>
     <div className="cr-rows">{rows.map((r,i)=><button key={i} className={active===r?'current':''} onClick={()=>selectRow(r)}>
      <span>{stamp(r.start)}</span><b>{categories[r.kind]}</b><span>{r.text}</span>{done.has(keyOf(r))?<Check size={15}/>:<Play size={14}/>}</button>)}</div>
     {!rows.length&&data.available&&<p>{data.total?'这组没有待显示的条目。':'没有发现明显差异，未匹配的段落仍建议抽查。'}</p>}
     <p>{data.scope}</p>
     <footer><button className="button small" onClick={()=>go('narration')}><AudioLines size={15}/>口播精剪</button><button className="button small" onClick={()=>go('storyboard')}><Clapperboard size={15}/>镜头编排</button></footer>
    </>}
   </div>
  </section>
  <Controls key={p.revision} project={p} save={save} busy={busy}/>
 </div>
}
