import React,{useEffect,useState} from 'react';
import {BookOpen,Download,ChevronLeft,ChevronRight} from 'lucide-react';
const names={analog:'模拟信号示意',digital:'数字信号示意',app:'应用操作',blind:'盲听',buy:'选购建议',buyintro:'选购引入',chapter:'章节引入',compare:'参数对比',compare_reverse:'参数对比',crossover:'分频原理',desk:'桌面摆放',dimension:'尺寸说明',dual:'双设备连接',ending:'结尾',expand:'扩展连接',feature:'产品特点',listen_invite:'试听引入',listen_tail:'试听收束',listening:'音质实录',nearfield:'近场听音示意',opening:'开场',ports:'接口实拍',price:'价格介绍',prices:'价格介绍',question:'提出问题',reveal:'盲听揭晓',roadmap:'对比路线',room:'靠墙声学示意',shared:'共有特性',subport:'低音输出',test_intro:'测试条件',usbport:'USB 接口',verdict:'对比结论',wall:'靠墙摆放',xmos:'XMOS 示意'};

export default function RecipeLibrary({api}){
 const [recipes,setRecipes]=useState([]),[selected,setSelected]=useState(null),[rows,setRows]=useState(null),[audio,setAudio]=useState([]),[files,setFiles]=useState([]),[offset,setOffset]=useState(0),[error,setError]=useState(''),[loading,setLoading]=useState(false);
 useEffect(()=>{let alive=true;api('/production-recipes').then(v=>alive&&setRecipes(v)).catch(e=>alive&&setError(e.message));return()=>{alive=false}},[]);
 const read=(id,section,start=0,limit=100)=>api('/agent/call',{method:'POST',body:{name:'production_recipe_read',arguments:{recipe_id:id,section,offset:start,limit}}});
 const open=async r=>{setLoading(true);setError('');try{const [s,a,f]=await Promise.all([read(r.id,'scenes',0,12),read(r.id,'audio'),read(r.id,'files')]);setSelected(r);setRows(s);setAudio(a.items);setFiles(f.items);setOffset(0)}catch(e){setError(e.message)}finally{setLoading(false)}};
 const page=async n=>{setLoading(true);try{setRows(await read(selected.id,'scenes',n,12));setOffset(n)}catch(e){setError(e.message)}finally{setLoading(false)}};
 return <section className="editorial-card recipe-library"><span className="eyebrow">完整制作资料</span><h2>把实际做法留下来</h2><p>风格之外，还保存选段、处理参数、声音来源和原渲染代码。下面是独立项目的冻结配方，不会自动套到当前项目。</p>
 {error&&<p role="alert">{error}</p>}
 {!recipes.length&&!error&&<p>尚未登记制作配方。</p>}
 {recipes.map(r=><div className="recipe-item" key={r.id}><div><h3>{r.name}</h3><p>{r.description}</p><div className="tool-tags"><span>{r.counts.scenes} 个镜头</span><span>{r.counts.bases} 段底片</span><span>{r.counts.voice_takes} 个口播选段</span><span>{r.counts.listening} 段试听</span></div></div><button className="button" disabled={loading} onClick={()=>open(r)}><BookOpen size={16}/>查看制作配方</button></div>)}
 {selected&&<div className="recipe-detail"><div className="recipe-stages">{selected.stages.map(s=><div key={s.name}><b>{s.name}</b><p>{s.detail}</p></div>)}</div>
 <div className="editorial-section-head"><h3>逐镜头记录 · {rows?.total} 条</h3><div className="editorial-actions"><button className="button" disabled={loading||!offset} onClick={()=>page(Math.max(0,offset-12))}><ChevronLeft size={15}/>上一页</button><span>{offset+1}–{Math.min(offset+12,rows?.total||0)}</span><button className="button" disabled={loading||rows?.next_offset==null} onClick={()=>page(rows.next_offset)}>下一页<ChevronRight size={15}/></button></div></div>
 <div className="recipe-table-wrap"><table><thead><tr><th>镜头</th><th>成片时间</th><th>类型与原素材</th><th>已保存的处理</th></tr></thead><tbody>{rows?.items.map(s=><tr key={s.index}><td>{s.index+1}</td><td>{s.start.toFixed(2)}–{s.end.toFixed(2)} 秒</td><td><b>{names[s.kind]||s.kind}</b><small>{s.source?.split(/[\\/]/).pop()||'代码演示'}</small></td><td>{s.base_dependency?'已确认底片':'原图形渲染'}{s.stabilization?' · 增稳变换':''}{s.crop?' · 裁切':''}<details><summary>具体参数</summary><pre>{JSON.stringify(s,null,2)}</pre></details></td></tr>)}</tbody></table></div>
 <details><summary>声音版本与试听窗口</summary><pre>{JSON.stringify(audio,null,2)}</pre></details>
 <div className="recipe-files">{files.filter(f=>['开始阅读.md','replay_scene.py','snapshot/v7/timeline.json'].includes(f.relative_path)).map(f=><a className="button" key={f.id} href={`/api/production-recipes/${selected.id}/files/${f.id}`} download><Download size={15}/>{f.relative_path==='开始阅读.md'?'制作说明':f.relative_path==='replay_scene.py'?'单镜头复现入口':'完整时间线'}</a>)}</div>
 <p>复现方法：{selected.replay?.example}</p><ul>{selected.limits.map(x=><li key={x}>{x}</li>)}</ul>
 </div>}
 </section>
}
