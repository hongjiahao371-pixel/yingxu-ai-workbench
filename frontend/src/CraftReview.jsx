import React,{useEffect,useRef,useState} from 'react';
import PlanChoices,{SequenceHelp} from './PlanChoices.jsx';
import {MusicCurve,ReuseCounts,ActionMoments} from './ContinuityReview.jsx';
import {sequenceGroups,sequenceProject,sectionPlayback,watchSectionEnd} from './sequence-utils.js';
import DecisionComparison from './DecisionComparison.jsx';
import AestheticsReview from './AestheticsReview.jsx';
import ScreeningReview from './ScreeningReview.jsx';
import {matchesScreening,labelCarryovers,continuityTotals} from './screening-utils.js';
import {decisionGroup} from './automation-utils.js';
import {GalleryVerticalEnd,Radio,ListChecks,AudioLines,Clapperboard,Clock3,Focus,Play,X,ChartSpline,Blend,Copy,Scale,Film} from 'lucide-react';
import {clockTime} from './picture-check-utils.js';
import {craftGroups,reviewPlayback} from './director-utils.js';

const icons={screening:Film,aesthetics:Scale,narrative:GalleryVerticalEnd,joint:Radio,action:Blend,emotion:ChartSpline,reuse:Copy,
 automation:ListChecks,selection:Clapperboard,timing:Clock3,sound:AudioLines};
const guide={
 screening:'匹配度和综合评分满分 100 分，扣分越少越好。逐段查看采用理由，对照两稿与成片的动作。识别仅覆盖抽样画面，证据不足时请点帧号回看成片。横线表示暂无数据。',
 aesthetics:'满分 100 分，仅供段内比较。相似帧按已索引的画面估算，0 帧也可能是抽样不足。点镜头编号可对照构图。横线表示未记录。',
 narrative:'分数越高，方案与本段要求越吻合。分数只用于段内比较，回看显示实际采用的剪法。',
 joint:'点击时码核对成片里的动作、提示音与口播。没有提示的段落仍需人工复听。',
 action:'点击起势、接触或撤离的帧号回看。位置按原片标记换算，横线表示该时点无法在镜头内定位。',
 emotion:'曲线以本段配乐未收低时的电平为基准。实测包含原曲起伏和淡入淡出。移到曲线上查看数值，有对应成片时可点击回听。',
 reuse:'已用过的原片区间只计一次，按播放速度换算为时间线帧。指定回看的镜头单独统计，不计入重复帧。'
};

export function Moment({target,dismiss}){
 const modal=useRef(null),player=useRef(null);
 const [failed,setFailed]=useState(false),[ready,setReady]=useState(false);
 const {clip,name,text}=target,rendered=clip.source==='export';
 useEffect(()=>{
   const node=modal.current;
   node.showModal();
   return ()=>node.close();
 },[]);
 useEffect(()=>watchSectionEnd(player.current,clip),[clip,failed]);
 function seek(offset,play=false){
   const v=player.current;
   if(!v||!Number.isFinite(v.duration)||clip.offset>=v.duration){setFailed(true);return}
   v.pause();
   v.currentTime=Math.max(0,Math.min(v.duration-.001,offset));
   if(play)v.play().catch(()=>{ /* The player also has native controls. */ });
 }
 return <dialog ref={modal} className="dr-zoom rr-preview" aria-label="复核时间点" onClose={dismiss}
    onClick={e=>{if(e.target===e.currentTarget)modal.current.close()}}>
    <div className="dr-line">
      <strong>{name} · {clockTime(clip.seconds)} · 时间线第 {clip.absolute} 帧</strong>
      <button className="icon-button" aria-label="关闭回看" onClick={()=>modal.current.close()}><X size={17}/></button>
    </div>
    <p>{text}</p>
    {failed?<p className="dr-warning" role="alert">此处无法播放，请在剪辑台核对对应时码，或先导出覆盖此处的预览。</p>:
      clip.source==='image'?<img src={clip.url} alt="所选原片" onError={()=>setFailed(true)}/>:
      <>
       <video ref={player} className="dr-player" aria-label={rendered?'工程成片':'镜头原片'} playsInline controls
         src={clip.url} preload="auto"
         onLoadedMetadata={()=>{seek(clip.offset);setReady(true)}} onError={()=>setFailed(true)}/>
       <div className="rr-controls">
         <button disabled={!ready} className="button small" onClick={()=>seek(player.current.currentTime-clip.step)}>−1 帧</button>
         <button disabled={!ready} className="button small" onClick={()=>seek(clip.offset)}>回到标记</button>
         <button disabled={!ready} className="button small" onClick={()=>seek(player.current.currentTime+clip.step)}>+1 帧</button>
         <button disabled={!ready} className="button small" onClick={()=>seek(clip.stop==null?clip.offset-1:clip.offset,true)}><Play size={12}/>{clip.stop==null?'从前 1 秒播放':target.range?'播放动作区间':'播放本段'}</button>
       </div>
      </>}
    <small>{rendered?'当前版本导出画面与混音。':'仅供核对原片，字幕、特效和混音请在当前版本导出后核实。'}</small>
 </dialog>;
}

function CraftMark({project,section,note,onOpen}){
 const clip=reviewPlayback(project,section,note.frame);
 const label=note.level==='edit'?(note.kind||'调整'):note.level==='review'?(note.kind||'待核对'):'观察';
 return <li>
    <div className="dr-line">
      <span className={note.level==='review'?'dr-warning':'dr-review'}>{label}{note.frame!=null?' · 段内帧 '+note.frame:''}</span>
      {clip&&<button className="rr-locate" aria-label={'查看'+section.name+'段内帧 '+note.frame}
        onClick={()=>onOpen({clip,name:section.name,text:note.text})}>
         <Focus size={13}/>{clip.source==='export'?'成片':'原片'} {clockTime(clip.seconds)}
      </button>}
    </div>
    <p>{note.text}</p>
 </li>;
}

export default function CraftReview({project,sections,verified,hash,engine}){
 const [kind,choose]=useState(''),[only,filter]=useState(false),[target,open]=useState(null);
 const automation=decisionGroup(sections);
 const groups=craftGroups(sections);
 if(automation)groups.unshift(automation);
 const sequence=sequenceGroups(sections,{engine,verified,hash});
 groups.unshift(...sequence);
 const unavailable=<small>当前报告没有完整的自动决策记录。绑定结构化剪辑方案并执行自动纠错后，可在此查看前后变化。</small>;
 if(!groups.length)return <>{unavailable}<SequenceHelp/></>;
 const group=groups.find(g=>g.key===kind)||groups[0];
 const decisions=group.key==='automation',story=group.key==='narrative',music=group.key==='emotion';
 const focus=sequence.includes(group),needsMix=group.key==='joint'||music;
 const screening=group.key==='screening';
 const totals=screening&&continuityTotals(group.rows);
 const miniItems=screening?group.rows.flatMap(r=>r?.minimax47?.items||[]):[];
 const playback=focus?sequenceProject(project,verified,hash,needsMix||screening):project;
 return <section className="rr-craft" aria-label="剪辑表达">
    <div className="dr-line rr-mode">
      <div className="dr-filters" role="group" aria-label="复核角度">
        {groups.map(({key,label,flagged})=>{
          const Icon=icons[key];
          return <button key={key} aria-pressed={group.key===key} onClick={()=>choose(key)}>
            <Icon size={14}/>{label}<span aria-label={flagged+' 段待核对'}>{flagged}</span>
          </button>;
        })}
      </div>
      <label><input type="checkbox" checked={only} onChange={e=>filter(e.target.checked)}/>仅看待核对段落</label>
    </div>
    {!sequence.length&&<SequenceHelp/>}
    {!automation&&!focus&&unavailable}
    {focus&&<div className="rr-sequence-info">
      {guide[group.key]}
      {!!group.missing&&<span className="dr-warning"> 另有 {group.missing} 段缺少记录。</span>}
      {needsMix&&!playback.exports.some(e=>e.revision===project.revision)&&
         <span className="dr-warning"> 未找到对应的当前版本成片，无法回放混音。</span>}
    </div>}
    {miniItems.length>0&&<div className="rr-mini-count" aria-label="MiniMax 全片复审记录">
      <strong>MiniMax · 全片记录</strong>
      {['apply','keep','review'].map(action=>{
        const n=miniItems.filter(item=>item.action===action).length;
        return n>0&&<span key={action} className={action==='review'?'dr-warning':''}>
          {{apply:'已调整',keep:'保留',review:'待核对'}[action]} {n} 项
        </span>;
      })}
    </div>}
    {totals&&(totals.conflict?
      <small className="dr-warning">各段记录的全片重用帧数不一致，请核对报告。</small>:
      <div className="rr-continuity44-count">
        <strong>全片重用帧数</strong>
        <span>原首选组合 {totals.before} 帧</span>
        <span>→ 最终采用 {totals.after} 帧</span>
      </div>)}
    {decisions?<div className="rr-auto-intro" role="status">
      <strong>{sections.length-group.missing} 段有记录 · {group.adjusted} 段有调整 · {group.flagged} 段待核对</strong>
      {!!group.missing&&<span>另有 {group.missing} 段缺少完整记录。</span>}
      <small>对齐与达标数量按标记统计，横线表示未设目标。段内帧从 0 开始，点时码可回看当前画面。</small>
    </div>:<small>{group.key==='aesthetics'?'当前剪法':group.label} · {group.flagged} 段待核对。帧号从 0 开始，点时码可回看。</small>}
    {only&&group.flagged===0?<p role="status">这个角度暂无待核对的段落。</p>:
      <ol className="rr-list">
       {group.rows.map((entry,i)=>{
         if(!entry||only&&!(decisions||focus?entry.pending:entry.notes.some(n=>n.level==='review')))return null;
         const section=sections[i];
         const source=screening&&!matchesScreening(entry,hash)?{...playback,exports:[]}:playback;
         const clip=(focus&&sectionPlayback(source,section))||reviewPlayback(source,section,0);
         return <li key={i} className="rr-section">
           <div className="dr-line rr-title">
             <h3><span>{String(i+1).padStart(2,'0')}</span>{section.name||'未命名段落'}</h3>
             {clip&&<button className="rr-locate" onClick={()=>open({clip,name:section.name,text:entry.summary})} aria-label={clip.stop!=null?'回看第 '+(i+1)+' 段':'查看第 '+(i+1)+' 段开头'}>
               <Play size={12}/>{clip.stop!=null?'整段':'段首'} {clockTime(clip.seconds)}
             </button>}
           </div>
           {decisions?<DecisionComparison entry={entry}/>:
             screening?<ScreeningReview entry={entry} engine={engine} available={!!clip} project={source} section={section} onOpen={open}
               carryovers={labelCarryovers(section,i,entry,source,verified,hash,engine)}/>:
             group.key==='aesthetics'?<AestheticsReview entry={entry} sections={sections} index={i} project={playback} onOpen={open}/>:
             <p className="rr-description">{entry.summary}</p>}
           {story&&<PlanChoices entry={entry}/>}
           {group.key==='action'&&<ActionMoments entry={entry} project={playback} section={section} onOpen={open}/>}
           {music&&<MusicCurve entry={entry} scale={group.scale} project={playback} section={section} onOpen={open}/>}
           {group.key==='reuse'&&<ReuseCounts entry={entry} sections={sections} index={i} project={playback} onOpen={open}/>}
           {focus&&entry.incomplete&&<p className="dr-warning">部分记录缺失，请核对原始报告。</p>}
           {entry.notes.length>0&&<ul className="rr-notes">{entry.notes.map((note,j)=>
             <CraftMark key={j} project={source} section={section} note={note} onOpen={open}/>
           )}</ul>}
         </li>;
       })}
      </ol>}
    {target&&<Moment target={target} dismiss={()=>open(null)}/>}
 </section>;
}
