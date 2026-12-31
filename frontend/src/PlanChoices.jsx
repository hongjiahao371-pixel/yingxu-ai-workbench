import React from 'react';
import {Check} from 'lucide-react';
import {version} from '../package.json';

export function SequenceHelp(){
 return <details className="rr-guide">
   <summary>如何查看成片择优和审美取舍</summary>
   <p>在映序 {version} 打开含复核记录的工程，在「导演审片 → 剪辑复核」中点「开始复核」。在「成片择优」里查看开场试剪、原稿保护、整段叙事和匿名视觉复评依据。成片核验通过后，「局部择优」列出画面、图注和声音各用了哪一稿。「跨段连看」说明段落衔接时如何取舍，以及哪些改动被防退步规则拦截。点时码回看动作和切镜，核对图注与声音。</p>
   <p>对已核验的 MiniMax 方案，「本地复审」列出开场、图注引线和剪辑提示的变动。选择「仅看待核对段落」可集中检查未确认的处理。打开这些记录不会请求模型。</p>
   <p>用 <code>yingxu_revise.py --auto</code> 处理结构化方案时，通过 <code>--previous</code> 指定初剪，用 <code>--visual</code> 提供本地素材清单。用 <code>--trials</code> 与 <code>--trial-dir</code> 生成开场对照片。绑定报告后可查看方案取舍和素材复用记录。成片择优的实测数据来自初剪和复审的渲染文件，回看还需匹配当前工程的成片。</p>
 </details>;
}

export default function PlanChoices({entry}){
 const {winner,choices}=entry;
 const options=choices.filter(item=>item!==winner);
 return <>
   {winner&&<div className="rr-winner">
     <div className="rr-candidate">
       <span><Check size={13}/>采用</span><strong>{winner.name}</strong><b>{winner.score} 分</b>
     </div>
     {winner.reason&&<p>{winner.reason}</p>}
   </div>}
   {!!options.length&&<details className="rr-alternatives">
     <summary>{winner?'比较其余方案':'查看候选方案'} · {options.length}</summary>
     <ul>
       {options.map(({name,score,reason},i)=><li key={i}>
         <div className="rr-candidate"><strong>{name}</strong><b>{score} 分</b></div>
         {reason&&<p>{reason}</p>}
       </li>)}
     </ul>
   </details>}
   {!choices.length&&<small>此段没有可比较的方案记录。</small>}
 </>;
}
