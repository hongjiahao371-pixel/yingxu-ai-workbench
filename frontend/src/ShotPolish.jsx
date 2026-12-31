import React,{useEffect,useState} from 'react';
import {Check,ChevronRight,Clapperboard,Play,ScanLine} from 'lucide-react';
import './shot-polish.css';

const modes={stabilize:'仅增稳',both:'慢放并增稳',slow:'仅慢放'};
const rate=v=>Number(Number(v).toFixed(4));
const stamp=t=>{
 const n=Math.round(t*1000);
 return String(Math.floor(n/60000)).padStart(2,'0')+':'+String(Math.floor(n/1000)%60).padStart(2,'0')+'.'+String(n%1000).padStart(3,'0');
};

export default function ShotPolish({project:p,sceneId,api,busy,act,notice,job}){
 const [id,setId]=useState(sceneId||''),[mode,setMode]=useState('stabilize');
 const [trial,setTrial]=useState(null),[saved,setSaved]=useState(null),[checking,setChecking]=useState(false);
 const [error,setError]=useState('');
 const scenes=p.scenes||[],assets=new Map((p.assets||[]).map(a=>[a.id,a]));
 const index=scenes.findIndex(s=>s.id===id),shot=scenes[index],asset=assets.get(shot?.asset_id);
 const label=s=>assets.get(s.asset_id)?.name||s.title||s.subtitle||s.id;
 const disabled=busy||checking;
 const current=trial?.scene_id===id&&trial.mode===mode&&trial.revision===p.revision?trial:null;
 const result=saved?.revision===p.revision?saved:null;
 function clear(){setTrial(null);setError('')}
 useEffect(()=>{setId(sceneId||'');clear()},[sceneId,p.id]);
 useEffect(()=>{clear()},[p.revision]);
 async function submit(dry){
  if(disabled||(!dry&&!current))return;
  const body={scene_id:id,mode,expected_revision:p.revision,dry_run:dry};
  if(!dry)body.check_id=current.check_id;
  const request=()=>api('/projects/'+p.id+'/shot-polish',{method:'POST',body});
  clear();setChecking(true);
  try{
   if(dry)setTrial(await request());
   else{
    const response=await act(request,'已保存等长试修，可从历史版本恢复');
    if(response)setSaved(response);
   }
  }catch(e){setError(e.message||'试修失败，请稍后重试')}
  finally{setChecking(false)}
 }
 function preview(){
  const start=Math.max(0,result.start-.5);
  job('preview',{start,seconds:Math.max(1,Math.min(60,result.start+result.duration+.5-start))});
 }
 return <details className="sp-card">
  <summary><Clapperboard size={17}/>单镜头试修 <small>保留时长、口播和字幕</small><ChevronRight className="sp-chevron" size={16}/></summary>
  {p.production?<p>已进入精剪制作，请回到源时间线后再试修。</p>:!scenes.length?<p>工程还没有镜头。先在镜头编排中选择实拍视频。</p>:<>
   <p>仅处理普通时间线中的静音实拍。按原片帧率计算慢放倍率，保留原入点和成片时长。请复核动作尾部、画面边缘与标注位置。</p>
   <div className="sp-controls">
    <label>目标镜头<select aria-label="试修镜头" value={shot?id:''} disabled={disabled} onChange={e=>{setId(e.target.value);clear()}}>
      <option value="">请选择时间线镜头</option>
      {scenes.map((s,i)=><option value={s.id} key={s.id}>#{i+1}　{label(s)}</option>)}
    </select></label>
    <label>处理方式<select aria-label="试修方式" value={mode} disabled={disabled} onChange={e=>{setMode(e.target.value);clear()}}>
      {Object.entries(modes).map(([key,text])=><option value={key} key={key}>{text}</option>)}
    </select></label>
    <button type="button" className="button small" onClick={()=>submit(true)} disabled={disabled||!shot}><ScanLine size={15}/>预检镜头</button>
   </div>
   {shot&&<p>#{index+1} · {rate(shot.frames/p.fps)} 秒　素材 {asset?.fps?rate(asset.fps):'待检测'} fps → 时间线 {rate(p.fps)} fps　当前 {rate(shot.speed||1)}×{shot.stabilize?' · 已增稳':''}</p>}
   {error&&<p className="sp-error" role="alert">{error}</p>}
   {current&&<div className="sp-trial" role="status">
    <div><strong>预检通过 · 尚未保存</strong>
      <p>#{current.scene_index+1}　{stamp(current.start)}　{current.frames} 帧　{rate(current.source_fps)} fps 原片　{rate(current.before_speed)}× → {rate(current.speed)}×{current.stabilize?' · 增稳开启':''}</p>
      <p>原片入点 {stamp(current.source_in)}　出点 {stamp(current.old_out)} → {stamp(current.source_out)}。{current.speed!==current.before_speed?'试修后原片末段不再出现。':''}保存后用普通预览或导出检查效果。</p>
    </div>
    <button type="button" className="button primary small" disabled={disabled} onClick={()=>submit(false)}><Check size={15}/>确认保存</button>
   </div>}
   {result&&!current&&<div className="sp-trial"><div><strong>镜头 #{result.scene_index+1} 已保存 · r{result.revision}</strong><p>可通过顶栏历史版本回退。{result.duration>59?'本次预览最多 60 秒。':''}</p></div>
    <button type="button" className="button small" disabled={disabled} onClick={preview}><Play size={15}/>生成试修预览</button>
   </div>}
  </>}
 </details>
}
