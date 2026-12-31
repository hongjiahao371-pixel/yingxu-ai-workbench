import React from 'react';
import {Check,AlertTriangle,Focus,ShieldAlert} from 'lucide-react';
import {reviewPlayback} from './director-utils.js';
import {clockTime} from './picture-check-utils.js';
import {ActionComparison,ActionEvidence,PositionMap,SpatialEvidence} from './ScreeningEvidence.jsx';

const states={match:['相符','dr-review'],uncertain:['存疑','dr-warning'],conflict:['冲突','rr-error']};
const actions=new Map([['move','调整'],['remove','撤下'],['review','建议复核'],['apply','已调整'],['keep','保留']]);

function status(render){
 if(!render)return '—';
 if(render.blocked)return <span className="rr-error">未通过</span>;
 if(render.flags.length)return <span className="dr-warning">{render.flags.length} 处疑点</span>;
 return render.incomplete?'记录不全':'无标记';
}

function Point({item,playback}){
 const {frame,text,status,confidence,action,kind,objects,temporal,spatial}=item;
 const [label,color]=status?states[status]:[kind+' · '+(actions.get(action)||action),action==='review'?'dr-warning':'dr-review'];
 const clip=playback&&reviewPlayback(playback.project,playback.section,frame);
 return <div className={status?'rr-observation':'rr-operation'}>
   <div className="dr-line">
     <div className="rr-point-info">
       <strong className={color}>{label}</strong>
       {status&&<span>置信度 {Number((confidence*100).toFixed(2))}%</span>}
       {frame!=null&&<span>段内帧 {frame}</span>}
     </div>
     {clip&&<button className="rr-locate" aria-label={'回看'+playback.section.name+' · '+label+' · 段内帧 '+frame}
       onClick={()=>playback.onOpen({clip,name:playback.section.name,text})}>
       <Focus size={12}/>{clockTime(clip.seconds)}
     </button>}
   </div>
   <p>{text}</p>
   {temporal&&<div className="rr-point-temporal">{temporal}</div>}
   {spatial&&<div className="rr-point-spatial">{spatial}</div>}
   <PositionMap objects={objects} frame={frame}/>
 </div>;
}

function Points({items,playback,label}){
 if(!items.length)return null;
 // Keep the most actionable example visible, preserving the order of the rest.
 const first=items.find(a=>a.status==='conflict'||a.action==='review')||
   items.find(a=>a.status==='uncertain')||items.find(a=>a.objects?.length)||items[0];
 const located=items.filter(item=>item!==first&&item.objects?.length).length;
 return <>
   <Point item={first} playback={playback}/>
   {items.length>1&&<details className="rr-score-detail">
     <summary>其余 {items.length-1} 条{label}{located>0&&' · '+located+' 帧有定位'}</summary>
     {items.map((item,i)=>item!==first&&<Point key={i} item={item} playback={playback}/>)}
   </details>}
 </>;
}

const minimaxTopics={opening:'开场选镜',leader:'图注引线',prompt:'剪辑提示'};
function MiniMaxReview({record,playback}){
 const {summary,items}=record;
 const review=items.filter(item=>item.action==='review').length;
 return <aside className="rr-minimax47" aria-label="MiniMax 本地复审">
   <div className="rr-evidence-head">
     <strong>MiniMax · 本地复审</strong>
     {review>0&&<span className="dr-warning">{review} 项待核对</span>}
   </div>
   {summary&&<p>{summary}</p>}
   {items.map((item,i)=><Point key={i} playback={playback}
     item={{...item,kind:minimaxTopics[item.kind]}}/>)}
 </aside>;
}

function Recognition({name,content,playback}){
 return <div className="rr-recognition">
   <div className="rr-recognition-head">
     <strong>{name&&name+' · '}实片识别</strong>
     {!content?<span>无识别记录</span>:!content.samples?<span className="dr-warning">无样本，需人工核对</span>:<>
       <span>{content.samples} 个样本</span>
       <span className="dr-review">相符 {content.matched}</span>
       <span className={content.uncertain?'dr-warning':''}>存疑 {content.uncertain}</span>
       <span className={content.conflicts?'rr-error':''}>冲突 {content.conflicts}</span>
     </>}
   </div>
   {content?.summary&&<p className="rr-recognition-summary">{content.summary}</p>}
   <ActionEvidence temporal={content?.temporal} playback={playback}/>
   <SpatialEvidence spatial={content?.spatial}/>
   {content?.samples>0&&(!content.observations.length?<small>未记录逐帧识别明细</small>:
     <Points items={content.observations} label="识别记录" playback={playback}/>)}
 </div>;
}

function Evidence({name,render}){
 return <div>
   <strong>{name}</strong>
   <code>{render.hash}</code>
   {render.flags.map(({frame,text},i)=><p key={i}>{frame!=null?'段内帧 '+frame+' · ':''}{text}</p>)}
 </div>;
}

function LabelCheck({items,playback}){
 if(!items.length)return null;
 const {project,section,onOpen}=playback;
 return <aside className="rr-label-check">
   <strong>跨镜图注 · 仅供回看</strong>
   {items.map(({name,frame,overlap},i)=>{
     const clip=reviewPlayback(project,section,frame);
     const text='段内 '+frame+' 帧切镜 · 「'+name+'」'+
       (overlap==null?'切镜前后均检出':'延续至下一镜 '+overlap+' 帧');
     return <div className="dr-line" key={i}>
       <p>{text}</p>
       {clip&&<button className="rr-locate" aria-label={'回看'+section.name+' · '+text}
          onClick={()=>onOpen({clip,name:section.name,text})}>
          <Focus size={12}/>{clockTime(clip.seconds)}
       </button>}
     </div>;
   })}
 </aside>;
}

function LocalSelection({selection}){
 const {picture,labels,sound,reason,changed}=selection;
 return <aside className="rr-local43" aria-label="局部择优">
   <div className="rr-evidence-head">
     <strong>局部择优</strong>
     <span>{changed?'已调整':'未调整'}</span>
   </div>
   <dl>
     <div><dt>画面</dt><dd>{picture}</dd></div>
     <div><dt>图注</dt><dd>{labels==='组合'?'两稿组合':labels}</dd></div>
     <div><dt>声音</dt><dd>{sound}</dd></div>
   </dl>
   <p>{reason}</p>
 </aside>;
}

function ContinuitySelection({entry}){
 const {summary,decision,flags,protected:blocked}=entry.continuity44;
 const shown=new Set([...entry.reasons,...entry.guard,entry.local43?.reason]);
 const extra=flags.filter(flag=>flag!==summary&&flag!==decision&&!shown.has(flag));
 return <aside className="rr-continuity44" aria-label="跨段连看">
   <div className="rr-evidence-head">
     <strong>跨段连看</strong>
     {blocked&&<span className="dr-warning">防退步 · 已拦截</span>}
   </div>
   {summary!==decision&&!shown.has(summary)&&<p className="rr-continuity44-summary">{summary}</p>}
   {!shown.has(decision)&&<p className="rr-continuity44-decision">{decision}</p>}
   {extra.length>0&&<details className="rr-score-detail rr-continuity44-flags">
     <summary>查看{blocked?'拦截':'取舍'}依据 · {extra.length} 条</summary>
     <ul>{extra.map(flag=><li key={flag}>{flag}</li>)}</ul>
   </details>}
 </aside>;
}

export default function ScreeningReview({entry,available,project,section,onOpen,engine,carryovers=[]}){
 const {reviewed,candidates,rendered,chosen,reasons,guard,linkage,final,decision,single}=entry;
 const playback={project,section,onOpen};
 const compare=rendered.some(c=>c.render.content);
 const metrics=[
   ['叙事匹配度',c=>c.relevance],
   ['实测扣分',c=>c.render?.penalty],
   ['画面标记',c=>status(c.render)],
   ['综合评分',c=>c.score]
 ];
 if(compare)metrics.push(['实片相符 / 样本',c=>{
   const content=c.render?.content;
   return !content?'—':content.samples?content.matched+' / '+content.samples:<span className="dr-warning">无样本</span>;
 }]);
 return <>
   <div className="rr-screen-decision">
     <strong className={chosen?'':'dr-warning'}>
       {chosen&&<Check size={14}/>}{decision}
     </strong>
     <span>{single?'单稿回归':!reviewed?'暂未实测':rendered.length===2?'两版已渲染':'缺少候选文件指纹'}</span>
   </div>
   {entry.minimax47&&<MiniMaxReview record={entry.minimax47} playback={playback}/>}
   {entry.local43&&<LocalSelection selection={entry.local43}/>}
   {entry.quality46&&<Quality46 data={entry.quality46} engine={engine}/>}
   {entry.continuity44&&<ContinuitySelection entry={entry}/>}
   {entry.evidence45&&<Evidence45 data={entry.evidence45}/>}
   {reasons.map((reason,i)=>reason!==entry.local43?.reason&&reason!==entry.quality46?.decision&&<p key={i} className="rr-description">{reason}</p>)}
   {guard.length>0&&<aside className="rr-remaining rr-guard">
     <strong><ShieldAlert size={14}/>阻止退步的原因</strong>
     <ul>{guard.map((reason,i)=><li key={i}>{reason}</li>)}</ul>
   </aside>}
   {!single&&<table className="rr-metrics rr-screen-table" aria-label="初剪与复审对照">
     <thead><tr><th scope="col">段内对照</th>
       {candidates.map(c=><th key={c.name} scope="col" className={c===chosen?'rr-changed':''}>{c.name}</th>)}
     </tr></thead>
     <tbody>{metrics.map(([key,value])=><tr key={key} className={key==='综合评分'?'rr-score':''}>
       <th scope="row">{key}</th>
       {candidates.map(c=><td key={c.name} className={c===chosen?'rr-changed':''}>{value(c)??'—'}</td>)}
     </tr>)}</tbody>
   </table>}
   {rendered.some(c=>c.arc)&&<aside className="rr-editorial"><div className="rr-evidence-head"><strong>整段叙事</strong><span>按连续画面与用途区间核对</span></div>
     {rendered.map(c=>c.arc&&<p key={c.name} className="rr-editorial-summary"><b>{c.name}</b>　{c.arc}</p>)}
   </aside>}
   {!single&&<ActionComparison entry={entry} playback={playback}/>}
   {entry.editorial&&!!(entry.editorial.items.length||entry.editorial.summary)&&<aside className="rr-editorial">
     <div className="rr-evidence-head">
       <strong>选镜依据</strong>
       <span>复核记录 · 只读</span>
     </div>
     {entry.editorial.summary&&<p className="rr-editorial-summary">{entry.editorial.summary}</p>}
     <Points items={entry.editorial.items} label="选镜记录" playback={playback}/>
   </aside>}
   <LabelCheck items={carryovers} playback={playback}/>
   {!single&&compare&&<details className="rr-score-detail rr-candidate-content">
     <summary>对照两稿的实片识别、动作与定位</summary>
     {rendered.map(c=><Recognition key={c.name} name={c.name} content={c.render.content}/>)}
   </details>}
   <div className="rr-screen-final">
     <strong>合成后复核</strong>
     {final?<><span>实测扣分 {final.penalty??'—'}</span>{status(final)}</>:<span>待复核</span>}
   </div>
   {entry.playbackHash&&!available&&<p className="dr-warning"><AlertTriangle size={12}/> 缺少与记录匹配的当前版本成片，无法回看。</p>}
   {final&&<Recognition content={final.content} playback={playback}/>}
   {linkage.length>0&&<div className="rr-linkage">
     <strong>图注与声音跟随 · {linkage.length} 条{reviewed?'操作':'计划'}</strong>
     <Points items={linkage} label="跟随记录" playback={playback}/>
   </div>}
   {(rendered.length>0||final)&&<details className="rr-score-detail rr-screen-proof">
     <summary>{single?'成片文件指纹':'候选疑点与文件指纹'} · SHA-256</summary>
     {!single&&rendered.map(c=><Evidence key={c.name} name={c.name} render={c.render}/>)}
     {final&&<div><strong>最终成片</strong><code>{final.hash}</code></div>}
   </details>}
 </>;
}

function Span45({span,name}){
 return <div className="rr-span45">
   <strong>{name} · {span.blocked?'整段触发自动拦截':'整段未触发自动拦截'}</strong>
   {span.windows.map((w,i)=><div key={i} className="rr-window45">
     <div>{w.text} · 段内第 {w.start}–{w.end-1} 帧</div>
     <div className="rr-phases45">{w.phases.map(({hits,samples},j)=>
       <span key={j} className="rr-phase45" data-hit={hits>0}>
         {['前段','中段','后段'][j]} {samples?hits+'/'+samples:'未采样'}
       </span>)}</div>
   </div>)}
   {span.windows.length>0&&<small>符合动作的采样数 / 总采样数</small>}
   {span.labels.map((w,i)=><div key={i} className="rr-tail45">
     <div>{w.action==='passing'?'路过':'离开'} · 段内第 {w.start}–{w.end-1} 帧 · 追踪至 {w.stop-1} 帧</div>
     <div>尾部支持 {w.tail.length} 帧，静止冲突 {w.opposed.length} 帧，明确冲突 {w.hard.length} 帧</div>
     <div>{w.motion.valid?'轨迹连贯':'轨迹证据不足'} · {w.review?'静止冲突转人工复核':w.opposed.length?'保留原判定':'无静止冲突'}</div>
   </div>)}
 </div>;
}

function Evidence45({data:{supply,protection,final,trials}}){
 return <aside className="rr-evidence45" aria-label="素材与动作依据">
   <strong>素材与动作依据</strong>
   {supply&&<div className="rr-supply45">
     <div>稀缺素材预留 · {{applied:'已采用',declined:'未采用',keep:'沿用原方案'}[supply.status]} · 备选 {supply.alternatives} 个
       {supply.moved>0&&'，调整后段 '+supply.moved+' 处'}</div>
     <p>{supply.reason}</p>
   </div>}
   {protection.map((p,i)=><div key={i} className="rr-protection45">
     图注防误改 · {actions.get(p.action)}<p>{p.text}</p>
   </div>)}
   {final&&<div className="rr-final45"><Span45 span={final} name="合成后"/></div>}
   {trials.length>0&&<details className="rr-comparison45 rr-score-detail">
     <summary>候选动作证据 · {trials.length} 版</summary>
     {trials.map(span=><Span45 key={span.name} span={span} name={span.name}/>)}
   </details>}
 </aside>;
}

const bindingState46={supported:'画面相符',unknown:'待核对',conflict:'画面冲突'};
function Quality46({engine,data:{binding,allocation,decision,baseline,risks,blocked}}){
 const conflicts=binding.filter(b=>b.state==='conflict').length;
 const unknown=binding.filter(b=>b.state==='unknown').length;
 return <aside className="rr-quality46" aria-label={engine+' 成片复核'}>
   <div className="rr-quality46-head">
     <strong>{engine} · 成片复核</strong>
     {blocked!==null&&<span className={blocked?'dr-warning':''}>防退步 · {blocked?'已拦截':'未拦截'}</span>}
   </div>
   {decision&&<p className="rr-decision46">{decision}</p>}
   {baseline&&<p className="rr-baseline46">对照依据　{baseline}</p>}
   {risks.length>0&&<ul className="rr-risks46">{risks.map(r=><li key={r}>{r}</li>)}</ul>}
   {binding.length>0&&<details className="rr-binding46 rr-score-detail" open={!!(conflicts||unknown)}>
     <summary>图注与画面 · {binding.length} 条{conflicts>0&&'　'+conflicts+' 条冲突'}{unknown>0&&'　'+unknown+' 条待核对'}</summary>
     {binding.map(({frame,state,label,text},i)=>
       <div key={i} className="rr-binding46-item" data-state={state}>
         <span>第 {frame} 帧 · {bindingState46[state]}</span>
         <strong>{label}</strong>
         <p>{text.startsWith('「'+label+'」')?text.slice(label.length+2).trim():text}</p>
       </div>)}
   </details>}
   {allocation.length>0&&<details className="rr-allocation46 rr-score-detail">
     <summary>选镜与图注调整 · {allocation.length} 条记录</summary>
     {allocation.map(({frame,action,text,kind},i)=><div key={i} className="rr-allocation46-item">
       <span>第 {frame} 帧 · {kind&&kind+' · '}{actions.get(action)}</span><p>{text}</p>
     </div>)}
   </details>}
 </aside>;
}
