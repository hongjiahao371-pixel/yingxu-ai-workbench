import React,{forwardRef,useEffect,useMemo,useRef,useState,useImperativeHandle} from 'react'
import {
  AlertCircle, ArrowLeft, CheckCircle2, ChevronDown, ChevronLeft, ChevronRight,
  LoaderCircle, RefreshCw, ShieldCheck, Trash2, X
} from 'lucide-react'
import {space,pageSize,cleanupGroups,cleanupSummary,setCleanupSelection,linkedFiles} from './storage-utils.js'

function FileGroup({row,selected,onToggle,review}) {
  const [expanded,expand]=useState(false)
  const [page,go]=useState(0)
  const {files,picked,label,description}=row
  const list=review?picked:files
  const pages=Math.ceil(list.length/pageSize)
  const some=picked.length>0&&picked.length<files.length
  const size=review?picked.reduce((s,f)=>s+f.bytes,0):row.bytes
  if(review&&!picked.length) return null
  return <section className="dc-group" aria-label={label}>
    <div className="dc-row">
      {!review&&<input type="checkbox" aria-label={'选择整类 '+label} disabled={!list.length}
        ref={el=>{if(el) el.indeterminate=some}} checked={!!files.length&&picked.length===files.length}
        onChange={e=>onToggle(files,e.target.checked)}/>}
      <button type="button" className="dc-expand" aria-label={label+'文件清单'} aria-expanded={expanded}
        disabled={!list.length} onClick={()=>expand(v=>!v)}>
        <span className="dc-category">
          <strong>{label}</strong>
          <small>{!review&&picked.length?'已选 '+picked.length+' / ':''}{list.length} 个文件</small>
          {!review&&description&&<span>{description}</span>}
        </span>
        <b>{space(size)}</b>
        <ChevronDown size={17}/>
      </button>
    </div>
    {expanded&&<div className="dc-files">
      {list.slice(page*pageSize,(page+1)*pageSize).map(file=>
        <label key={file.id} className="dc-file">
          {!review&&<input type="checkbox" aria-label={file.path} checked={selected.has(file.id)}
            onChange={e=>onToggle(linkedFiles(row,file),e.target.checked)}/>}
          <span title={file.path}>{file.path}{file.pair&&<em>成对清理</em>}</span>
          <small>{space(file.bytes)}</small>
        </label>)}
      {pages>1&&<div className="dc-pages">
        <button className="icon-button" aria-label="上一页" disabled={!page} onClick={()=>go(page-1)}><ChevronLeft size={15}/></button>
        <span>第 {page+1} / {pages} 页</span>
        <button className="icon-button" aria-label="下一页" disabled={page+1>=pages} onClick={()=>go(page+1)}><ChevronRight size={15}/></button>
      </div>}
    </div>}
  </section>
}

const StorageCleanup=forwardRef(function StorageCleanup({api,endpoint,project,busy,onBack,onClose,onRefresh},ref) {
  const [snapshot,setSnapshot]=useState(null)
  const [selection,setSelection]=useState(()=>new Set())
  const [phase,setPhase]=useState('scan')
  const [error,setError]=useState('')
  const [result,setResult]=useState(null)
  const [scanId,rescan]=useState(0)
  const deleting=useRef(false)
  const area=useRef(null)
  const apiPath=endpoint+'/cleanup'
  const summary=useMemo(()=>cleanupSummary(snapshot?.groups||[],selection),[snapshot,selection])
  const review=phase==='review'
  const removing=phase==='deleting'
  const scanning=phase==='scan'
  const protectedData=snapshot?.protected
  const back=()=>{
    if(deleting.current) return
    if(review) setPhase('select')
    else onBack()
  }
  useImperativeHandle(ref,()=>({cancel:back}))
  useEffect(()=>{
    if(area.current) area.current.scrollTop=0
  },[phase])
  useEffect(()=>{
    const ctl=new AbortController()
    setPhase('scan')
    setError('')
    setSnapshot(null)
    setSelection(new Set())
    api(apiPath,{method:'POST',body:{action:'scan'},signal:ctl.signal}).then(data=>{
      if(ctl.signal.aborted) return
      const groups=cleanupGroups(data)
      setSnapshot({...data,groups})
      setPhase('select')
    }).catch(err=>{
      if(ctl.signal.aborted) return
      setError(err.message||'扫描失败，请重试。')
      setPhase('error')
    })
    return ()=>ctl.abort()
  },[api,apiPath,scanId])

  const remove=async()=>{
    if(!review||busy||deleting.current||!summary.ids.length||!snapshot?.token) return
    deleting.current=true
    setPhase('deleting')
    setError('')
    setResult(null)
    try{
      const response=await api(apiPath,{method:'POST',body:{
        action:'delete',token:snapshot.token,ids:summary.ids,confirmed:true
      }})
      setResult(response)
      rescan(n=>n+1)
    } catch(err){
      setPhase('error')
      setError((err.message||'未能确认清理结果。')+' 请重新扫描并核对文件。')
    } finally {
      deleting.current=false
      onRefresh()
    }
  }
  const message=removing?'正在核对并清理所选文件…':'正在检查文件和工程引用…'
  const select=(files,include)=>setSelection(old=>setCleanupSelection(old,files,include))
  return <>
    <header>
      <button className="icon-button" aria-label={review?'返回选择':'返回磁盘管理'} disabled={removing}
        onClick={back}><ArrowLeft size={19}/></button>
      <div className="ds-title">
        <h2 id="ds-title">{review?'确认清理':'清理数据'}</h2>
        <p title={project.name}>{project.name}</p>
      </div>
      {!review&&!removing&&<button className="button small" disabled={scanning}
        onClick={()=>{setResult(null);rescan(n=>n+1)}}><RefreshCw size={14}/>重新扫描</button>}
      <button className="icon-button" aria-label="关闭清理数据" disabled={removing}
        onClick={onClose}><X size={17}/></button>
    </header>
    <div className="dc-body" ref={area}>
      {result&&<div className="ds-task done" role="status">
        <CheckCircle2 size={16}/><div>已清理 {result.removed} 个文件，释放 {space(result.bytes)}。
          {result.skipped>0&&'另有 '+result.skipped+' 个文件已跳过。'}</div>
      </div>}
      {error?<div className="ds-task error" role="alert"><AlertCircle size={17}/><div>{error}</div></div>:
        scanning||removing?<p className="ds-loading" role="status"><LoaderCircle size={18} className="ds-spin"/>{message}</p>:
        snapshot&&<>
          {review?<div className="dc-warning" role="alert">
            <AlertCircle size={18}/>
            <div><strong>将永久删除 {summary.ids.length} 个文件</strong>
              <p>所选文件不会进入回收站，删除后无法撤销。请展开下方清单核对。</p>
            </div>
          </div>:<>
            <div className="dc-headline">
              <div><p>预计可释放</p><strong>{space(summary.bytes)}</strong></div>
              <p>{summary.count?'共 '+summary.count+' 个文件，可展开逐项选择':'当前没有可清理的文件'}</p>
            </div>
            <div className="dc-protected">
              <ShieldCheck size={16}/>
              <div>原片、工程引用、导出成片和两份备份均受保护。
                {protectedData&&<p>原路径引用 {space(protectedData.referenced_bytes)} · 共享文件 {space(protectedData.shared_bytes)}</p>}
              </div>
            </div>
            {!summary.count&&<p className="dc-zero">没有发现符合条件的闲置文件。使用工作台一段时间后，可再次扫描。</p>}
          </>}
          {summary.rows.map(row=><FileGroup key={String(row.id)+'-'+review}
            row={row} selected={selection} onToggle={select} review={review}/>)}
          {!review&&snapshot.notes?.map((note,i)=><p className="dc-note" key={i}>{note}</p>)}
        </>}
    </div>
    {!scanning&&!removing&&!error&&summary.count>0&&<div className="dc-actions">
      <div aria-live="polite">
        <strong>已选 {summary.ids.length} 个文件</strong>
        <p>{busy?'请等待工程任务完成后再清理。':'预计释放 '+space(summary.pickedBytes)}</p>
      </div>
      {review?<div className="dc-buttons">
        <button className="button" autoFocus onClick={back}>取消</button>
        <button className="button dc-danger" disabled={busy} onClick={remove}>确认永久删除</button>
      </div>:<button className="button primary" disabled={busy||!summary.ids.length}
        onClick={()=>setPhase('review')}><Trash2 size={14}/>清理所选</button>}
    </div>}
  </>
})
export default StorageCleanup
