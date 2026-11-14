import React,{useEffect,useRef,useState} from 'react';
import {AudioLines,Wand2,AlertCircle,Check} from 'lucide-react';
import './sound-panel.css';
const sec=t=>{const s=Number(t);if(!isFinite(s))return '—';const m=Math.floor(s/60),r=s-m*60;return `${m}:${r.toFixed(1).padStart(4,'0')}`};
const f2=v=>{const n=Number(v);return isFinite(n)?n.toFixed(2):'—'};
const TYPES={click:'点击',whoosh:'嗖声',pop:'噗声',chime:'清音',impact:'冲击',typing:'打字'};
const readable=t=>String(t||'').replace(/（music_selected=false）|\(music_selected=false\)/g,'').replace(/music_selected=false[:：]?/g,'尚未选择配乐：').replace(/music_selected=true/g,'已选择配乐').replace(/\bgain_db\b/g,'增益').replace(/\bnarration\b/g,'口播').replace(/\boffset\b/g,'镜头内偏移');
export default function SoundPanel({project,busy,configured,job,jump,act,dirty=false}){
 const rs=project.reference_sound,engine=!!project.audio_engine_ready;
 const noRef=!project.reference,refValid=!!project.reference_sound_valid;
 const stale=!!rs&&!refValid,pending=!rs&&refValid;
 const noSfx=!!rs&&rs.status==='no_audio';
 const [budget,setBudget]=useState(12);
 const [page,setPage]=useState(0);
 const [aReady,setAReady]=useState(false);
 const pendingSeek=useRef(null),audio=useRef(null);
 const [sfxType,setSfxType]=useState('click');
 const [sfxErr,setSfxErr]=useState('');
 const draft=project.sound_design_draft,applied=project.sound_design;
 const draftStale=!!draft&&!project.sound_design_draft_valid;
 const appliedStale=!!applied&&!project.sound_design_valid;
 const canMatch=!!applied&&!!draft&&project.sound_design_valid&&applied.plan_id===draft.plan_id;
 const refComplete=refValid&&!!rs&&rs.status==='ready'&&!!rs.complete;
 const mixed=project.audio_mode==='mixed';
 const canAnalyze=!busy&&!dirty&&!noRef&&engine;
 const canDraft=!!configured&&!busy&&!noRef&&!dirty&&refComplete&&!mixed&&!project.production&&project.scenes?.length>0;
 useEffect(()=>{setPage(0)},[project.id,rs?.fingerprint]);
 useEffect(()=>{setAReady(false);pendingSeek.current=null;if(audio.current)audio.current.pause()},[project.id,rs?.fingerprint]);
 const segs=(rs?.segments||[]).filter(s=>isFinite(Number(s.start))),pages=Math.max(1,Math.ceil(segs.length/6)),cur=Math.min(page,pages-1);
 const show=segs.slice(cur*6,cur*6+6);
 const seek=t=>{if(stale||!isFinite(t))return;const el=audio.current;if(el){el.pause();if(el.readyState>=1){el.currentTime=t;pendingSeek.current=null}else pendingSeek.current=t}jump(t)};
 const onMeta=()=>{setAReady(true);if(pendingSeek.current!=null&&audio.current){audio.current.pause();audio.current.currentTime=pendingSeek.current;pendingSeek.current=null}};
 const apply=()=>act(()=>fetch('/api/projects/'+project.id+'/sound-design/apply',{method:'POST',headers:{'X-Workbench':'1'}}).then(async r=>{const d=await r.json();if(!r.ok)throw Error(d.detail||'应用失败');return d}),'音效方案已应用，重新导出后生效');
 const cues=(draft?.cues||[]).filter(c=>c&&isFinite(Number(c.offset)));
 const sceneStart=c=>{const scenes=project.scenes||[],index=scenes.findIndex(s=>s.id===c.scene_id);return index<0?NaN:scenes.slice(0,index).reduce((n,s)=>n+s.frames,0)/(Number(project.fps)||30)};
 return <div className="sp-page">
  <section className="an-card sp-card">
   <div className="an-title"><AudioLines size={16}/><h2>当前配乐与音效</h2></div>
   {project.production&&<p className="an-note">当前精剪已锁定声音。若需重新混音，在精剪制作中返回源时间线，修改后重新准备精剪。</p>}
   {applied?.origin==='agent_explicit'?<>
    <p className="sp-summary">{applied.summary}</p>
    <p className="an-note">{project.sound_design_valid?'方案有效':'方案已过期，请重新编排'} · {({selected:'使用项目配乐',segments:'分段配乐',none:'不使用配乐'})[applied.music?.mode]} · {applied.cues?.length||0} 个音效点位。试听对比期间，配乐与音效静音。</p>
    {(applied.music?.segments||[]).map((m,i)=><div className="sp-cue" key={'music'+i}><span>{sec(m.start)} → {sec(m.end)}</span><strong>{project.assets.find(a=>a.id===m.asset_id)?.name||'素材已缺失'}</strong><span>素材入点 {sec(m.source_in)} · {m.gain_db} dB</span></div>)}
    {(applied.cues||[]).map((c,i)=><div className="sp-cue" key={'cue'+i}><span>{sec(sceneStart(c)+c.offset)}</span><span className="sp-tag e">{TYPES[c.type]}</span><span>{c.gain_db} dB</span><span>{c.reason}</span></div>)}
   </>:<p className="an-note">Agent 可直接按动作编排音效、从本项目素材中分段选择配乐；也可以使用下方参考声音分析生成草案。</p>}
   <div className="sp-actions"><label htmlFor="sp-library">试听内置音效</label><select id="sp-library" value={sfxType} onChange={e=>setSfxType(e.target.value)}>{Object.keys(TYPES).map(k=><option key={k} value={k}>{TYPES[k]}</option>)}</select><audio controls preload="none" src={`/api/sound-effects/${sfxType}.wav`} aria-label="内置音效试听"/></div>
  </section>
  <section className="an-card sp-card">
   <div className="an-title"><AudioLines size={16}/><h2>声音风格候选</h2>
    {rs&&!stale&&refComplete&&<span className="sp-ok"><Check size={11}/>结果有效</span>}
    {stale&&<span className="an-stale"><AlertCircle size={11}/>参考片已变更，结果已过期</span>}
    {pending&&<span className="an-note">声音元数据尚未加载…</span>}
   </div>
   {!engine?<p className="an-note">尚未安装本地声音引擎。请双击项目目录中的「安装声音引擎.cmd」完成安装后重试。</p>
    :<>
    <div className="sp-actions">
     <label htmlFor="sp-budget">本次最多处理段数</label>
     <select id="sp-budget" value={budget} onChange={e=>setBudget(Number(e.target.value))}>
      <option value={12}>12</option><option value={40}>40</option><option value={120}>120</option>
     </select>
     <button className="an-btn primary" disabled={!canAnalyze} onClick={()=>job('sound_semantics',{max_segments:budget})}>{!rs?'开始声音分析':stale?'重新分析':refComplete?'读取声音缓存':'继续分析'}</button>
    </div>
    <small className="an-note">本地 CLAP 按 10 秒窗口分析声音，已完成段落可缓存续跑。候选按固定标签列表排序，相似度不是概率，也不能定位短促音效的准确发生点。生成草案时才把分析摘要交给配置的模型。{dirty&&' 请先保存参考路径。'}</small>
    {rs&&<strong className="sp-progress">已分析 {rs.analysed_segments} / {rs.total_segments} 段 · {stale?'已过期':rs.complete?'已完成':'可继续'}</strong>}
    {noSfx&&refValid&&<p className="an-note">参考片中没有音轨。</p>}
    {rs&&refValid&&!noSfx&&<audio key={`${project.id}-${rs.fingerprint}`} ref={audio} controls preload="metadata" onLoadedMetadata={onMeta} onLoadStart={()=>setAReady(false)} className="sp-audio" src={`/api/projects/${project.id}/reference/sound/media?fp=${rs.fingerprint}`} aria-label="声音风格证据回听"/>}
    {rs&&!stale&&segs.length?<>
     <div className="sp-list">
      {show.map((s,i)=>{const mix=s.mix||{};const top=(mix.genres||[]).slice().sort((a,b)=>(b.score||0)-(a.score||0)).slice(0,3);
       const ev=(mix.events||[]).map(e=>`${e.label} ${f2(e.score)}`);
       return <div key={s.id!=null?s.id:i} className="sp-seg">
        <div className="sp-seg-head"><button className="an-btn tiny" onClick={()=>seek(s.start)}>{sec(s.start)} → {sec(s.end)}</button><span className="sp-db">{s.rms_db!=null?f2(s.rms_db)+' dB':''}</span></div>
        <div className="sp-tags">{top.map((g,j)=><span key={j} className="sp-tag g">{g.label} {f2(g.score)}</span>)}</div>
        {!!ev.length&&<div className="sp-tags">{ev.map((e,j)=><span key={j} className="sp-tag e">{e}</span>)}</div>}
        {mix.silent&&<small className="an-note">低电平片段，未进行模型分类。</small>}
        {s.side&&<details className="sp-side"><summary>立体声差值候选（不是分离伴奏）</summary><div className="sp-tags">{[...(s.side.genres||[]),...(s.side.events||[])].map((g,j)=><span key={j} className="sp-tag">{g.label} {f2(g.score)}</span>)}</div></details>}
       </div>})}
     </div>
     {pages>1&&<div className="sp-pager"><button className="an-btn tiny" disabled={cur<=0} onClick={()=>setPage(cur-1)}>上一页</button><span>{cur+1} / {pages}</span><button className="an-btn tiny" disabled={cur>=pages-1} onClick={()=>setPage(cur+1)}>下一页</button></div>}
    </>:<p className="an-note">暂无片段记录，点击按钮开始。</p>}
    </>}
  </section>
  <section className="an-card sp-card">
   <div className="an-title"><Wand2 size={16}/><h2>音效设计草案</h2>
    {draft&&!draftStale&&<span className="sp-ok"><Check size={11}/>草案有效</span>}
    {draftStale&&<span className="an-stale"><AlertCircle size={11}/>场景或参考已变更，草案已过期，请重新生成</span>}
    {appliedStale&&<div className="an-stale sp-wide"><AlertCircle size={11}/>已应用的方案与当前项目不一致（已过期），重新导出前请检查。</div>}
   </div>
   <div className="sp-actions">
    <button className="an-btn primary" disabled={!canDraft} onClick={()=>job('sound_design')}>{!draft?'生成草案':draftStale?'重新生成草案':'读取草案缓存'}</button>
    <button className="an-btn" disabled={!!busy||!project.sound_design_valid} onClick={()=>job('preview',{start:0,seconds:15})}>生成带音效预览</button>
    {applied&&<button className="an-btn" disabled={!!busy||!!project.production} onClick={()=>act(()=>fetch(`/api/projects/${project.id}/sound-design/disable`,{method:'POST',headers:{'X-Workbench':'1'}}).then(async r=>{const d=await r.json();if(!r.ok)throw Error(d.detail);return d}),'音效方案已停用')}>停用音效方案</button>}
   </div>
   <p className="an-note">智谱接收本地声音候选与镜头文字，未直接听取原音频。草案是创作建议；试听并应用后，音效会写入新预览和导出。</p>
   {mixed&&<p className="an-note">当前项目使用完整混音。若要重新设计音效，请先在「文稿与声音」配置独立口播。</p>}
   {draft&&<>
    {draft.summary&&<p className="sp-summary">{readable(draft.summary)}</p>}
    {draft.music_direction&&<p className="sp-line"><i>音乐方向</i>{draft.music_direction}（仅作选曲建议，实际配乐请在「文稿与声音」中自行选择，不会复制参考音频。）</p>}
    {!!(draft.search_terms||[]).length&&<div className="sp-tags">{draft.search_terms.map((t,i)=><span key={i} className="sp-tag g">{t}</span>)}</div>}
    {draft.mix_notes&&<p className="sp-line"><i>混音提示</i>{readable(draft.mix_notes.join('；'))}</p>}
    {!!cues.length&&<div className="sp-cues">
     {cues.map((c,i)=>{const t=sceneStart(c)+Number(c.offset);const tt=Number(c.offset)+sceneStart(c);
      return <div key={i} className="sp-cue">
       <span className="sp-time">成片 {sec(tt)}</span>
       <span className="sp-tag e">{TYPES[c.type]||c.type}</span>
       <span className="sp-gain">{c.gain_db!=null?f2(c.gain_db)+' dB':''}</span>
       {c.reason&&<span className="sp-reason">{readable(c.reason)}</span>}
      </div>})}
    </div>}
    <div className="sp-actions">
     <label htmlFor="sp-sfx">试听内置音效</label>
     <select id="sp-sfx" style={{width:'auto'}} value={sfxType} onChange={e=>{setSfxType(e.target.value);setSfxErr('')}}>
      {Object.keys(TYPES).map(k=><option key={k} value={k}>{TYPES[k]}</option>)}
     </select>
     <audio controls preload="none" src={`/api/sound-effects/${sfxType}.wav`} onError={()=>setSfxErr('该音效文件不可用')} className="sp-audio sm"/>
     {sfxErr&&<small className="an-note">{sfxErr}</small>}
    </div>
    <button className="an-btn primary" disabled={!!busy||!!project.production||canMatch||mixed||!refComplete||!draft||draftStale} onClick={apply}>{canMatch?'已应用此草案':'应用音效草案'}</button>
    {applied&&!appliedStale&&canMatch&&<small className="an-note">方案已应用，重新导出后生效。</small>}
    {applied&&applied.plan_id!==draft.plan_id&&<small className="an-note">已应用方案与当前草案不同；应用将覆盖旧方案。</small>}
   </>}
   {!draft&&<p className="an-note">草案由模型基于参考声音摘要生成。直接编排可在「Agent」中选择声音范围，说明需要调整的段落和音效；每次修改都会保存恢复版本。</p>}
  </section>
 </div>}
