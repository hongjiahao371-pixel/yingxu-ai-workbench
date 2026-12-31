import React,{useCallback,useEffect,useRef,useState} from 'react'
import {
  AlertCircle, Archive, ArchiveRestore, CheckCircle2, Database, HardDrive, History,
  FolderOpen, LoaderCircle, RefreshCw, ShieldCheck, X, Link2, Timer, Brush
} from 'lucide-react'
import {space,storageDate,diskUsage,backupSlots} from './storage-utils.js'
import StorageCleanup from './StorageCleanup.jsx'
import './storage-panel.css'

const labels={backup:'创建并校验备份',verify:'校验备份',restore:'恢复到新工程',cleanup:'清理测试残留'}

function TaskStatus({task,onOpen}) {
  if(!task || task.state==='idle') return null
  const {action,state,project_id}=task
  const working=state==='running'
  const failed=state==='error'
  const Icon=working ? LoaderCircle : failed ? AlertCircle : CheckCircle2
  const progress=Math.min(100,Math.max(0,Number(task.progress)||0))
  return <div className={'ds-task '+state} role={failed?'alert':'status'}>
    <Icon size={16} className={working?'ds-spin':''}/>
    <div>
      <strong>{task.message||labels[action]}</strong>
      {working&&<progress value={progress} max="100" aria-label={labels[action]}/>}
    </div>
    {working&&<b>{Math.round(progress)}%</b>}
    {state==='done'&&action==='restore'&&project_id&&
      <button className="button small" onClick={()=>onOpen(project_id)}><FolderOpen size={14}/>打开新工程</button>}
  </div>
}

function Snapshot({slot,label,entry,disabled,onAction}) {
  const Icon=slot==='latest'?Archive:History
  return <section className={'ds-snapshot '+(entry?'':'ds-empty')} aria-label={label}>
    <div className="ds-snapshot-title">
      <Icon size={16}/><h4>{label}</h4>
      {entry&&<span className={entry.verified?'ds-ok':'ds-warning'}>
        {entry.verified?<ShieldCheck size={13}/>:<AlertCircle size={13}/>}
        {entry.verified?'已校验':'待校验'}
      </span>}
    </div>
    {!entry?<p>{slot==='latest'?'尚未备份当前工程。':'下次完整备份通过校验后，上一版会保留在这里。'}</p>:<>
      <p className="ds-date">{storageDate(entry.created)}</p>
      <p className="ds-entry" title={entry.name}>{space(entry.bytes)} · {entry.files} 个文件{entry.version?' · v'+entry.version:''}</p>
      <div className="ds-buttons">
        <button className="button small" disabled={disabled} onClick={()=>onAction('verify',entry)}>
          <ShieldCheck size={14}/>校验
        </button>
        <button className="button small" disabled={disabled||!entry.verified} onClick={()=>onAction('restore',entry)}>
          <ArchiveRestore size={14}/>恢复为新工程
        </button>
      </div>
    </>}
  </section>
}

function Capacity({disk,project,scratch,disabled,cleanup}) {
  const pct=diskUsage(disk)
  return <section className="ds-usage" aria-label="存储空间">
    <div className="ds-heading">
      <h3>工作盘可用空间</h3>
      <span>共 {space(disk.total)}{pct!==null&&' · 已用 '+pct+'%'}</span>
    </div>
    <strong>{space(disk.free)}</strong>
    {pct!==null&&<div className="ds-bar" role="meter" aria-label="磁盘已用比例" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
      <i style={{width:pct+'%',backgroundColor:pct>=95?'#ef8e84':pct>=90?'#dfbb7c':undefined}}/>
    </div>}
    <dl>
      <div><dt><Database size={14}/>工程目录</dt><dd>{space(project.bytes)}</dd><dd>{project.files} 个文件{project.shared_bytes>0?' · 含共享 '+space(project.shared_bytes):''}</dd></div>
      <div><dt><Link2 size={15}/>原路径引用</dt><dd>{space(project.referenced_bytes)}</dd><dd>{project.referenced_files} 个文件 · 无需复制</dd></div>
      <div><dt><Timer size={15}/>测试临时文件</dt><dd>{space(scratch.bytes)}</dd><dd>{scratch.active} 个运行中 · {scratch.pending} 个待清理</dd></div>
    </dl>
    <div className="ds-clean">
      <p>测试结束后自动清理临时文件。{scratch.pending?'仅清理已闲置的测试目录。':'当前没有测试残留。其他文件可在「清理数据」中查看。'}</p>
      {scratch.pending>0&&<button className="button small" disabled={disabled} onClick={cleanup}>清理残留</button>}
    </div>
  </section>
}

export default function StoragePanel({api,project,busy,onClose,onOpen,onRestore}) {
  const modal=useRef(null), active=useRef(false), timer=useRef(null), lock=useRef(false)
  const [cleaning,setCleaning]=useState(false)
  const cleanupRef=useRef(null)
  const [data,setData]=useState(null),[error,setError]=useState(''),[sending,setSending]=useState(false)
  const [confirm,setConfirm]=useState(null)
  const endpoint='/projects/'+encodeURIComponent(project.id)+'/storage'
  const task=data?.task
  const running=task?.state==='running'
  const disabled=running||sending||!!confirm||!!error
  const restored=task?.state==='done'&&task.action==='restore'&&task.project_id
  const callback=useRef(onRestore)
  callback.current=onRestore
  useEffect(()=>{if(restored) callback.current?.()},[restored])

  const load=useCallback(async(action,entry)=>{
    if(lock.current) return
    lock.current=true
    setError('')
    clearTimeout(timer.current)
    setSending(true)
    try {
      if(action) {
        const result=await api(endpoint,{method:'POST',body:entry?{action,id:entry.id}:{action}})
        if(!active.current) return
        setData(prev=>({...prev,task:result}))
      }
      const status=await api(endpoint)
      if(!active.current) return
      setData(status)
      if(status.task?.state==='running') timer.current=setTimeout(()=>load(),1400)
    } catch(e) {
      if(active.current) setError(e.message||'读取失败，请刷新磁盘信息。')
    } finally {
      lock.current=false
      if(active.current) setSending(false)
    }
  },[endpoint,api])

  useEffect(()=>{
    active.current=true
    const panel=modal.current
    panel.showModal()
    load()
    return ()=>{
      active.current=false
      clearTimeout(timer.current)
      panel.close()
    }
  },[load])

  const request=(action,entry)=>{
    if(disabled) return
    if(action==='restore'||(action==='backup'&&data.backup.entries.length>=2)){
      setConfirm({action,entry})
    } else load(action,entry)
  }

  const back=()=>{setCleaning(false);load()}
  return <dialog className={'ds-panel'+(cleaning?' ds-cleaning':'')} aria-labelledby="ds-title" ref={modal}
    onKeyDown={e=>e.stopPropagation()}
    onCancel={e=>{
      e.preventDefault()
      if(cleaning) cleanupRef.current?.cancel()
      else if(confirm) setConfirm(null)
      else onClose()
    }}>
    {cleaning?<StorageCleanup ref={cleanupRef} api={api} endpoint={endpoint} project={project}
      busy={busy||running} onBack={back} onClose={onClose} onRefresh={load}/>:<>
    <header>
      <div className="ds-symbol"><HardDrive size={23}/></div>
      <div className="ds-title">
        <h2 id="ds-title">磁盘管理</h2><p title={project.name}>{project.name}</p>
      </div>
      <button className="button primary ds-clean-open" disabled={!!confirm||running||sending}
        onClick={()=>setCleaning(true)}><Brush size={15}/>清理数据</button>
      <button className="icon-button" title="刷新磁盘信息" aria-label="刷新磁盘信息" disabled={sending||!!confirm} onClick={()=>load()}>
        <RefreshCw className={sending?'ds-spin':''} size={16}/>
      </button>
      <button className="icon-button" title="关闭" aria-label="关闭磁盘管理" onClick={onClose}><X size={18}/></button>
    </header>
    {!data&&!error&&<p className="ds-loading" role="status"><LoaderCircle size={18} className="ds-spin"/>正在读取工程和磁盘信息…</p>}
    {error&&<div className="ds-task error" role="alert"><AlertCircle size={16}/><div>{error}</div><button className="button small" onClick={()=>load()}>刷新</button></div>}
    {data&&<>
      <Capacity {...data} disabled={disabled} cleanup={()=>request('cleanup')}/>
      <div className="ds-heading ds-manage">
        <div><h3>工程备份</h3><p>备份已保存的剪辑、分层时间线和关联素材。<br/>导出成片、独立迁移包和历史快照不在备份范围内。</p></div>
        <button className="button small primary" disabled={disabled||busy} onClick={()=>request('backup')}>
          <Archive size={14}/>新建完整备份
        </button>
      </div>
      {busy&&<p className="ds-warning">请等当前工程任务结束后再备份。</p>}
      <div className="ds-entries">{backupSlots(data.backup.entries).map(slot=>
        <Snapshot key={slot.slot} {...slot} disabled={disabled} onAction={request}/>
      )}</div>
      {confirm?<div className="ds-task ds-confirm" role="alert">
        <AlertCircle size={16}/>
        <div>{confirm.action==='restore'?
          '将 '+storageDate(confirm.entry.created)+' 的备份恢复为独立工程，约需 '+space(confirm.entry.bytes)+'。当前工程保留。':
          '工程未变时仅校验。若有改动，新备份通过校验后将保留上一版，移除原回退版本。'}</div>
        <button className="button small" autoFocus onClick={()=>setConfirm(null)}>取消</button>
        <button className="button small primary" disabled={confirm.action==='backup'&&busy}
          onClick={()=>{setConfirm(null);load(confirm.action,confirm.entry)}}>
          {confirm.action==='restore'?'确认恢复':'继续备份'}
        </button>
      </div>:!error&&<TaskStatus task={task} onOpen={onOpen}/>}
      <footer>
        <p>备份占用 <b>{space(data.backup.bytes)}</b>{data.backup.saved_bytes>0&&<> · 复用文件节省 <b>{space(data.backup.saved_bytes)}</b></>} · 仅轮换本目录下当前工程的两份备份</p>
        <p>两版在同一块磁盘上共享媒体。迁移时请复制整个备份目录。</p>
        <code>{data.backup.path}</code>
      </footer>
    </>}
    </>}
  </dialog>
}
