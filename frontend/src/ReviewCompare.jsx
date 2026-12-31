import React,{useEffect,useRef,useState} from 'react';
import {Columns2,AudioLines,ChevronsLeftRight,Minus,Plus,X} from 'lucide-react';
import {clockTime} from './picture-check-utils.js';
import {syncBase} from './review-utils.js';

// Only the main player controls time and sound. Small decoder jitter should
// not cause a continuous stream of seeks in the reference video.
export default function ReviewCompare({main,source,others,choose,other,api,path,split,setSplit,activeKey}){
  const video=useRef(null),serial=useRef(0);
  const base=syncBase(source,other);
  const [delta,setDelta]=useState(base),[pos,setPos]=useState(50);
  const [ready,setReady]=useState(false),[range,setRange]=useState(true),[failed,setFailed]=useState(false);
  const [waiting,setWaiting]=useState(false),[msg,setMsg]=useState(''),[anchor,setAnchor]=useState(null);
  const [input,setInput]=useState(base.toFixed(3)),[time,setTime]=useState(0);
  const [fps,setFps]=useState(Number(other.fps)||0);
  useEffect(()=>{
    let live=true;
    api(path+'/review-notes?source='+other.source+'&id='+encodeURIComponent(other.id))
      .then(r=>{if(live&&r.fps>0)setFps(r.fps)}).catch(()=>{});
    return ()=>{live=false};
  },[path,other.key]);
  useEffect(()=>{
    const a=main.current,b=video.current;
    let gone=false;
    const align=(force=false)=>{
      if(gone||!a||!b)return;
      if(b.error){setFailed(true);return}
      if(b.readyState<1||!Number.isFinite(b.duration))return;
      setReady(true);
      const t=a.currentTime+delta;
      const inside=t>=-.00001&&t<b.duration;
      setRange(inside);
      if(!inside){b.pause();return}
      b.playbackRate=a.playbackRate;
      if(a.paused||a.ended||a.seeking)b.pause();
      const drift=Math.abs(t-b.currentTime);
      if(drift>.0005&&(force||(!b.seeking&&drift>(a.paused ? .008 : .095))))b.currentTime=Math.max(0,t);
      if(!a.paused&&!a.seeking&&b.paused&&!a.ended)b.play().catch(e=>{
        if(!gone&&e.name!=='AbortError')setMsg('参考片播放受限，请暂停后重播。');
      });
      setTime(b.currentTime);
    };
    const match=()=>align(true);
    const events=['play','pause','seeking','seeked','ratechange','ended','playing'];
    events.forEach(e=>a.addEventListener(e,match));
    b.addEventListener('loadedmetadata',match);
    const timer=setInterval(()=>align(),110);
    match();
    return ()=>{gone=true;clearInterval(timer);b.pause();events.forEach(e=>a.removeEventListener(e,match));b.removeEventListener('loadedmetadata',match)};
  },[delta,main]);
  useEffect(()=>()=>{serial.current++},[]);
  useEffect(()=>{serial.current++;setWaiting(false);setMsg('')},[activeKey]);
  function setOffset(v,info){
    if(!Number.isFinite(v))return;
    setDelta(v);setInput(v.toFixed(3));setAnchor(activeKey);setMsg(info);
  }
  async function sync(){
    const a=main.current;
    a.pause();
    const at=a.currentTime,token=++serial.current;
    setWaiting(true);setMsg('');
    try{
      const result=await api(path+'/review-sync',{method:'POST',body:{
        source:source.source,id:source.id,at,other_source:other.source,other_id:other.id,guess:Math.max(0,at+delta)
      }});
      if(token!==serial.current)return;
      if(Math.abs(a.currentTime-at)>.08){setMsg('播放位置已变，请在目标处重新对齐。');return}
      if(result.matched&&Number.isFinite(result.at))setOffset(result.at-at,'已按这段原声对齐，切换段落后可重新对齐。');
      else setMsg(result.reason||'这里没有可靠的声音匹配，请手动微调。');
    }catch(e){if(token===serial.current)setMsg(e.message)}
    finally{if(token===serial.current)setWaiting(false)}
  }
  function nudge(step){
    main.current.pause();setOffset(delta+step/fps,'已微调参考片位置。');
  }
  const adjust=()=>{
    const n=Number(input);
    if(!input.trim()||!Number.isFinite(n)||Math.abs(n)>86400){setInput(delta.toFixed(3));return}
    if(n!==Number(delta.toFixed(3)))setOffset(n,'已按输入的秒数调整。');
  };
  const hint=msg||(anchor!==null&&activeKey!==anchor?'沿用上一处的偏移。删减过内容时建议重新对齐。':'A 播放声音，B 静音。可按当前位置的口播对齐。');
  return <>
    <div className="rv-refbar pc-line">
      <b>B</b>
      <select aria-label="参考视频" value={other.key} onChange={e=>choose(e.target.value)}>
        {others.map(o=><option value={o.key} key={o.key}>{o.label}</option>)}
      </select>
      <button className="button small" onClick={sync} disabled={waiting||failed||!ready}><AudioLines size={15}/>{waiting?'正在匹配':'按原声对齐'}</button>
      <button type="button" className="pc-tool" aria-label={split?'切换划线对照':'切换并排对照'} title={split?'切换划线对照':'切换并排对照'} onClick={()=>setSplit(!split)}>{split?<ChevronsLeftRight size={16}/>:<Columns2 size={16}/>}</button>
      <button type="button" className="pc-tool" aria-label="退出对照" onClick={()=>choose('')}><X size={16}/></button>
    </div>
    <div className="rv-over" style={{'--wipe':pos+'%'}}>
      <div className="rv-b">
        <video ref={video} src={other.url} preload="auto" playsInline muted onError={()=>setFailed(true)}/>
        {(failed||!ready||!range)&&<div className="rv-unavailable">{failed?'参考片无法播放':!ready?'正在载入参考片…':'超出参考片范围'}</div>}
      </div>
      <span className="rv-a-tag">A　当前</span><span className="rv-b-tag">B　{range?clockTime(time):'参考'}</span>
      {!split&&<>
        <div className="rv-divider"><ChevronsLeftRight size={24}/></div>
        <input type="range" min={0} max={100} aria-label="对照分界" value={pos} onChange={e=>setPos(+e.target.value)}/>
      </>}
    </div>
    <div className="rv-align pc-line">
      <button className="pc-tool" disabled={waiting||!fps} onClick={()=>nudge(-1)} title="参考片后退一帧" aria-label="参考片后退一帧"><Minus size={13}/></button>
      <label>B 偏移 <input type="number" step="any" value={input} disabled={waiting} aria-label="参考片偏移秒数" onChange={e=>setInput(e.target.value)} onBlur={adjust} onKeyDown={e=>{if(e.key==='Enter')e.target.blur()}}/> 秒</label>
      <button className="pc-tool" disabled={waiting||!fps} onClick={()=>nudge(1)} title="参考片前进一帧" aria-label="参考片前进一帧"><Plus size={13}/></button>
      <button className="rv-link" disabled={waiting} onClick={()=>setOffset(base,'已恢复默认偏移。')}>重置</button>
      <small role="status">{hint}</small>
    </div>
  </>;
}
