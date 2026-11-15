import HandoffPanel from './HandoffPanel';
import React,{useState,useEffect} from 'react';
import {CheckCircle2,Copy,Play,Plus,Trash2,RefreshCw,SlidersHorizontal,PlugZap} from 'lucide-react';
import './editorial.css';
import RecipeLibrary from './RecipeLibrary';
import ProductionPanel from './ProductionPanel';
import NativeToolsPanel from './NativeToolsPanel';
import CreativeLibrary from './CreativeLibrary';

export default function EditorialPanel({project,busy,api,act,job}){
 const [info,setInfo]=useState(null),[report,setReport]=useState(null),[sid,setSid]=useState(''),[labels,setLabels]=useState([]),[copied,setCopied]=useState(false),[error,setError]=useState(''),[connectionHost,setConnectionHost]=useState('zcode');
 const connectionConfig=info&&(connectionHost==='zcode'?{mcp:{servers:Object.fromEntries(Object.entries(info.config.mcpServers).map(([name,server])=>[name,{...server,type:'stdio',enabled:true,timeoutMs:120000}]))}}:info.config);
 const scene=project.scenes.find(s=>s.id===sid);
 const refresh=()=>api(`/projects/${project.id}/editorial`).then(setReport).catch(e=>setError(e.message));
 useEffect(()=>{let live=true;api('/agent/tools').then(v=>live&&setInfo(v)).catch(e=>live&&setError(e.message));return()=>{live=false}},[]);
 useEffect(()=>{setReport(null);refresh();if(!project.scenes.some(s=>s.id===sid))setSid(project.scenes[0]?.id||'')},[project.id,project.revision]);
 useEffect(()=>{setLabels((scene?.labels||[]).map(x=>({...x})))},[sid,project.id,project.revision]);
 const edit=(i,patch)=>setLabels(rows=>rows.map((r,n)=>n===i?{...r,...patch}:r));
 const start=scene?project.scenes.slice(0,project.scenes.indexOf(scene)).reduce((n,s)=>n+s.frames,0)/project.fps:0;
 const nativeProduction=project.production?.origin==='workbench';
 const labelMutation=()=>project.production?{name:'production_edit',arguments:{project_id:project.id,expected_revision:project.revision,changes:[nativeProduction?{kind:'labels',id:sid,value:labels}:{kind:'label',id:sid,value:labels.length?{primary:labels[0].primary,secondary:labels[0].secondary||'',x:labels[0].x*1920,y:labels[0].y*1080,on_light:!!labels[0].on_light,style:project.production.plan.scenes.find(s=>s.scene_id===sid)?.label?.style||'fade'}:null}]}}:{name:'project_edit',arguments:{project_id:project.id,expected_revision:project.revision,scope:'labels',operations:[{op:'update_scene',scene_id:sid,patch:{labels,title:''}}]}};
 const newLabel=()=>setLabels(rows=>[...rows,{primary:'产品型号',secondary:'核心参数',x:rows.length?.68:.32,y:.06,on_light:false,emphasis:true}]);
 return <div className="editorial-page">
  {error&&<p role="alert" className="editorial-error">{error}</p>}
  <div className="editorial-top">
   <section className="editorial-card editorial-profile"><span className="eyebrow">你的剪辑规范</span><h2>数码评测精剪</h2><p>把这次确认的制作方式带入下一条视频。实际画面、音色和口播仍需要审阅。</p>
    <ul>{info?.profile.rules.map(x=><li key={x}>{x}</li>)}</ul>
    <button className="button primary" disabled={busy||project.editing_profile==='tech-review-v1'} onClick={()=>act(()=>api(`/projects/${project.id}/editorial/profile`,{method:'POST',body:{expected_revision:project.revision}}),'精剪规范已应用')}><CheckCircle2 size={16}/>{project.editing_profile==='tech-review-v1'?'已应用到此项目':'应用到此项目'}</button>
   </section>
   <section className="editorial-card"><span className="eyebrow">AI Agent 连接</span><h2>让 Agent 操作真实工程</h2><p>读取素材和画面，提交修改，运行检查、预览与导出。每次修改保留版本，限定范围并检查冲突。</p>
    <div className="agent-capabilities"><span><PlugZap size={18}/>{info?.tools.length||'—'} 个可调用工具</span><span>本机运行 · MCP 接入</span></div>
    <div className="editorial-actions"><label>连接到 <select aria-label="Agent 客户端" value={connectionHost} onChange={e=>{setConnectionHost(e.target.value);setCopied(false)}}><option value="zcode">ZCode</option><option value="generic">其他 MCP 客户端</option></select></label><button className="button" disabled={!info} onClick={async()=>{try{await navigator.clipboard.writeText(JSON.stringify(connectionConfig,null,2));setCopied(true)}catch(e){setError('无法复制，请展开下方配置手动复制')}}}><Copy size={16}/>{copied?'已复制连接配置':`复制${connectionHost==='zcode'?' ZCode':' Agent'} 连接配置`}</button></div>
    <p>{connectionHost==='zcode'?'在 ZCode 设置 → MCP 服务器添加连接。写入配置文件时，将 mcp.servers 合并到已有设置，保留其他连接。':'把连接添加到客户端的 MCP 设置，保留已有连接。'} 连接后，在新会话中让 Agent 读取工作台状态以确认可用。</p>
    <details><summary>连接配置与调用范围</summary><pre>{connectionConfig&&JSON.stringify(connectionConfig,null,2)}</pre><p>工作台会自动启动。连接配置不包含密钥，外部 Agent 使用客户端中选择的模型。</p><div className="tool-tags">{info?.tools.map(t=><code key={t.name}>{t.name}</code>)}</div></details>
   </section>
  </div>
  <HandoffPanel project={project} api={api}/>
  <ProductionPanel project={project} busy={busy} api={api} act={act} job={job}/>
  <CreativeLibrary project={project} busy={busy} api={api} act={act}/>
  <NativeToolsPanel project={project} busy={busy} api={api} act={act}/>
  <RecipeLibrary api={api}/>
  <section className="editorial-card"><div className="editorial-section-head"><div><span className="eyebrow">标识样式</span><h2>两行信息，对齐产品</h2></div><select aria-label="选择标识镜头" value={sid} onChange={e=>setSid(e.target.value)}>{project.scenes.map((s,i)=><option key={s.id} value={s.id}>镜头 {i+1} · {s.subtitle?.slice(0,24)||s.title||'实拍画面'}</option>)}</select></div>
   <p>坐标按画幅比例设置，中心对准产品；先看实际画面再定位。文字在增稳之后合成，淡入时字形和位置固定。</p>
   {!scene?<p className="muted">生成或导入时间线后，可以在这里精修标识。</p>:<>
    <div className="label-edit-grid">{labels.map((label,i)=><div className="label-edit" key={i}><div className="label-edit-title"><b>标识 {i+1}</b><button className="icon-button" aria-label={`删除标识 ${i+1}`} onClick={()=>setLabels(rows=>rows.filter((_,n)=>i!==n))}><Trash2 size={16}/></button></div>
     <label>型号 / 主信息<input value={label.primary} onChange={e=>edit(i,{primary:e.target.value})}/></label><label>参数 / 用途<input value={label.secondary||''} onChange={e=>edit(i,{secondary:e.target.value})}/></label>
     <div className="label-position"><label>水平中心 %<input type="number" min="0" max="100" step=".5" value={+(label.x*100).toFixed(2)} onChange={e=>edit(i,{x:+e.target.value/100})}/></label><label>顶部位置 %<input type="number" min="0" max="100" step=".5" value={+(label.y*100).toFixed(2)} onChange={e=>edit(i,{y:+e.target.value/100})}/></label></div>
     <label className="editorial-check"><input type="checkbox" checked={!!label.on_light} onChange={e=>edit(i,{on_light:e.target.checked})}/>明亮背景，使用深色字</label><label className="editorial-check"><input type="checkbox" checked={label.emphasis!==false} onChange={e=>edit(i,{emphasis:e.target.checked})}/>参数使用蓝色重点</label>
    </div>)}</div>
    <div className="editorial-actions"><button className="button" disabled={busy||labels.length>=(project.production&&!nativeProduction?1:4)} onClick={newLabel}><Plus size={16}/>添加标识</button><button className="button primary" disabled={busy||scene.locked} onClick={()=>act(()=>api('/agent/call',{method:'POST',body:labelMutation()}),'标识已保存；其他镜头与声音保持')}><SlidersHorizontal size={16}/>只保存标识修改</button><button className="button" disabled={busy} onClick={()=>job('preview',{start,seconds:scene.frames/project.fps})}><Play size={16}/>生成此镜头预览</button></div>
    {scene.locked&&<p>此镜头已锁定，请在剪辑工作台解锁后修改。</p>}
   </>}
  </section>
  <section className="editorial-card"><div className="editorial-section-head"><div><span className="eyebrow">交付前检查</span><h2>{report?(report.ready_for_render?'结构检查通过，继续审片':'先处理这些问题'):'正在读取工程'}</h2></div><button className="button" onClick={refresh}><RefreshCw size={16}/>重新检查</button></div>
   <p>{report?.evidence_scope}</p><div className="editorial-checklist">{report?.issues.map((x,i)=><div key={i} className={x.severity==='error'?'is-error':''}><span>{x.severity==='error'?'需修复':'待审阅'}</span><p>{x.text}</p></div>)}{report&&!report.issues.length&&<div><span>已通过</span><p>当前工程没有检测到结构错误。画面与听感请结合预览检查。</p></div>}</div>
  </section>
 </div>
}
