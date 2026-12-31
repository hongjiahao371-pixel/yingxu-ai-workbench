import React,{useState} from 'react';
import {Focus,Headphones} from 'lucide-react';
import {nearestSample,shotStart} from './continuity-utils.js';
import {reviewPlayback} from './director-utils.js';
import {clockTime} from './picture-check-utils.js';

export function Jump({project,section,frame,label,text,onOpen}){
 const clip=reviewPlayback(project,section,frame);
 if(!clip)return <span>{label}</span>;
 return <button className="rr-locate" title={(clip.source==='export'?'成片':'原片')+' '+clockTime(clip.seconds)}
   onClick={()=>onOpen({clip,name:section.name,text})}><Focus size={12}/>{label}</button>;
}

export function ActionMoments({entry,project,section,onOpen}){
 return entry.events.map(({word,complete,moments},i)=>
   <div className="rr-motion" key={i}>
     <div className="dr-line"><strong>{word}</strong>
       <span className={complete?'dr-review':'dr-warning'}>{complete?'动作完整':'需核对'}</span>
     </div>
     <div className="rr-jumps">{moments.map(([name,frame])=>
       <Jump key={name} project={project} section={section} frame={frame} onOpen={onOpen}
         label={name+' '+(frame??'—')} text={word+' · '+name+' · 段内帧 '+frame}/>
     )}</div>
   </div>);
}

export function ReuseCounts({entry:{overlap,saved,items},project,sections,index,onOpen}){
 return <>
  {(overlap!=null||saved!=null)&&<dl className="rr-reuse">
   {overlap!=null&&<div><dt>本段重复</dt><dd>{overlap} 帧</dd></div>}
   {saved!=null&&<div>
     <dt>{saved<0?'调整后增加':saved>0?'调整后减少':'调整前后变化'}</dt>
     <dd className={saved<0?'dr-warning':saved>0?'dr-review':''}>{Math.abs(saved)} 帧</dd>
   </div>}
  </dl>}
  {!!items.length&&<details className="rr-evidence rr-reuse-items">
    <summary>复用明细 · {items.length} 个镜头</summary>
    {items.map(({frame,frames,first,asset,allowed},i)=>{
      const [prior,shot]=first||[];
      const earlier=sections[prior],at=shotStart(earlier,shot);
      const valid=earlier&&prior<=index&&shot<earlier.shots&&(prior!==index||at!=null&&at<frame);
      const text=asset+' · '+(allowed?'指定回看':'重复')+' '+frames+' 帧';
      return <div key={i}>{text}
        <div className="rr-jumps">
          <Jump project={project} section={sections[index]} frame={frame} label={'本次 · 帧 '+frame} text={text} onOpen={onOpen}/>
          {valid&&<Jump project={project} section={earlier} frame={at} onOpen={onOpen}
            label={'首见 · 第 '+(prior+1)+' 段第 '+(shot+1)+' 镜'} text={asset+' · 首次使用的镜头起点'}/>}
        </div>
      </div>;
    })}
  </details>}
 </>;
}

const signed=n=>(n>0?'+':'')+n;
const db=n=>n==null?'—':signed(Number(n.toFixed(2)))+' dB';

export function MusicCurve({entry,scale,project,section,onOpen}){
 const {samples,measuredSummary}=entry;
 const [index,select]=useState(0);
 if(!samples.length)return <p>{measuredSummary||'本段没有可绘制的配乐数据。'}</p>;
 const [low,high]=scale;
 const last=section.frames-1;
 const x=frame=>last?frame/last*100:0;
 const y=value=>(high-value)/(high-low)*100;
 const lines=[['plan','计划'],['actual','实测']].map(([key,title])=>({
    key,title,points:samples.filter(p=>p[key]!=null).map(p=>[x(p.frame),y(p[key])])
 }));
 const point=samples[index];
 const describe=p=>'段内帧 '+p.frame+' · '+lines.filter(l=>p[l.key]!=null)
   .map(l=>l.title+' '+db(p[l.key])).join(' · ');
 const clipAt=p=>reviewPlayback(project,section,p.frame);
 const clip=clipAt(point);
 function locate(i){
   select(i);
   const p=samples[i],at=clipAt(p);
   if(at)onOpen({clip:at,name:section.name,text:describe(p)});
 }
 function nearest(e){
   const rect=e.currentTarget.getBoundingClientRect();
   return nearestSample(samples,last*(e.clientX-rect.left)/rect.width);
 }
 function navigate(e){
   if(e.key==='Enter'||e.key===' '){e.preventDefault();locate(index);return}
   const next={ArrowLeft:index-1,ArrowDown:index-1,ArrowRight:index+1,ArrowUp:index+1,Home:0,End:samples.length-1};
   if(!Object.hasOwn(next,e.key))return;
   e.preventDefault();
   select(Math.min(samples.length-1,Math.max(0,next[e.key])));
 }
 const zero=y(0);
 return <figure className="rr-music">
   <figcaption>
     <strong>配乐相对电平</strong>
     {lines.map(({key,title,points})=>points.length?
       <span key={key} className={'rr-'+key}>{title} {db(point[key])}</span>:
       <span key={key}>暂无{title}</span>)}
   </figcaption>
   <div className="rr-graph">
     <div aria-hidden="true" className="rr-db">
       <span style={{top:0}}>{signed(high)}</span>
       {zero>16&&zero<84&&<span style={{top:zero+'%'}}>0</span>}
       <span style={{top:'100%'}}>{signed(low)}</span>
     </div>
     <div className="rr-plot" role="slider" tabIndex={0} aria-label={section.name+'配乐曲线，方向键查看采样点'+(clip?'，回车回听':'')}
       aria-valuemin={samples[0].frame} aria-valuemax={samples.at(-1).frame} aria-valuenow={point.frame}
       aria-valuetext={describe(point)} data-playable={!!clip}
       onPointerMove={e=>{if(e.pointerType==='mouse')select(nearest(e))}}
       onClick={e=>locate(nearest(e))} onKeyDown={navigate}>
       <svg aria-hidden="true" viewBox="0 0 100 100" preserveAspectRatio="none">
         <line x2="100" y1={zero} y2={zero}/>
         {lines.map(({key,points})=>points.length>1&&
            <polyline key={key} className={'rr-'+key} points={points.join(' ')}/>)}
       </svg>
       <i style={{left:x(point.frame)+'%'}}/>
       {lines.map(({key,points})=>points.length>0&&(points.length===1||point[key]!=null)&&
         <b key={key} className={'rr-'+key} style={{
           left:(points.length===1?points[0][0]:x(point.frame))+'%',
           top:(points.length===1?points[0][1]:y(point[key]))+'%'}}/>)}
     </div>
     <div className="rr-axis" aria-hidden="true"><span>0</span>{last>0&&<span>{last} 帧</span>}</div>
   </div>
   <div className="dr-line">
     <span>段内帧 {point.frame}</span>
     {clip&&<button className="rr-locate" onClick={()=>locate(index)}>
       <Headphones size={13}/>回听 {clockTime(clip.seconds)}
     </button>}
   </div>
   {measuredSummary&&<p>{measuredSummary}</p>}
   {!!entry.marks.length&&<div className="rr-jumps">{entry.marks.map(({text,range:[start,end]},i)=>
     <Jump key={i} project={project} section={section} frame={start} onOpen={onOpen}
       label={text+' · '+start+'–'+(end-1)+' 帧'} text={text}/>
   )}</div>}
 </figure>;
}
