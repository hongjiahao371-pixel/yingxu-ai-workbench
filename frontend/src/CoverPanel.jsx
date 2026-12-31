import React, {useEffect,useLayoutEffect,useMemo,useRef,useState} from 'react';
import {AlignCenter,AlignLeft,AlignRight,Camera,ChevronLeft,ChevronRight,Download,ImagePlus,Move,RotateCcw,Scan,ZoomIn} from 'lucide-react';
import {SIZES,COLORS,CENTER,clamp,readDrafts,updateDraft,mediaSources,cropRect,pan,paintCover} from './cover-layout.js';
import './cover-panel.css';

const localFiles=new Map(); // File handles stay in this page, never in the project or persistent storage.
const keyFor=id=>'yingxu.cover.v1.'+id;

function loadDrafts(key){
  try {return readDrafts(JSON.parse(localStorage.getItem(key)));}
  catch {return readDrafts();}
}

function frameLabel(seconds){
  const ms=Math.round(seconds*1000);
  return [Math.floor(ms/60000),Math.floor(ms/1000)%60].map(n=>String(n).padStart(2,'0')).join(':')+'.'+String(ms%1000).padStart(3,'0');
}

// Only a successfully decoded frame matching the requested source and time can
// be exported. A project refresh must not restart the decoder while dragging.
function useFrame(source,selectedFrame){
  const [media,setMedia]=useState(null),[ready,setReady]=useState(null),[failure,setFailure]=useState(null);
  const {id,url,file,video,fps}=source || {};
  useEffect(()=>{
    setReady(null);setMedia(null);setFailure(null);
    if(!id || (!file && !url)) return;
    const src=file?URL.createObjectURL(file):url;
    const node=document.createElement(video?'video':'img');
    const fail=()=>setFailure({id,message:video?'浏览器暂时无法解码这段视频。请改选兼容的成片、预览或本地图片。':'图片无法打开，请更换图片。'});
    node.onerror=fail;
    if(video){
      node.muted=true;node.preload='auto';node.playsInline=true;
      node.onloadedmetadata=()=>{
        if(!Number.isFinite(node.duration) || !node.videoWidth || !node.videoHeight){fail();return;}
        const rate=Number(fps)>0?Number(fps):30;
        const last=Math.max(0,Math.ceil(node.duration*rate-0.001)-1);
        setMedia({id,node,width:node.videoWidth,height:node.videoHeight,rate,last});
      };
    }else{
      node.onload=()=>setMedia({id,node,width:node.naturalWidth,height:node.naturalHeight,rate:1,last:0});
    }
    node.src=src;
    return ()=>{
      node.onerror=node.onloadedmetadata=node.onload=null;
      if(video){node.removeAttribute('src');node.load();}
      if(file) URL.revokeObjectURL(src);
    };
  },[id,url,file,video,fps]);
  const current=media?.id===id?media:null;
  const index=Math.min(selectedFrame,current?.last||0);
  useEffect(()=>{
    if(!current) return;
    if(!video){setReady({current,index});return;}
    const {node,rate}=current;
    const time=index===0 ? 0 : Math.min((index+.5)/rate,Math.max(0,node.duration-.0001));
    setReady(null);
    setFailure(null);
    const timeout=setTimeout(()=>setFailure({id,message:'取帧超时，请换一个时间点或改用其他素材。'}),15000);
    const done=()=>{
      if(node.seeking || node.readyState<2) return;
      clearTimeout(timeout);
      if(node.currentTime<index/rate-.001 || node.currentTime>=(index+1)/rate+.001){
        setFailure({id,message:'浏览器未能跳到指定帧。请退回首帧或改选本地图片。'});
        return;
      }
      setFailure(null);
      setReady({current,index});
    };
    node.addEventListener('seeked',done);
    node.addEventListener('loadeddata',done);
    if(node.currentTime!==time) node.currentTime=time;
    done();
    return ()=>{
      clearTimeout(timeout);
      node.removeEventListener('seeked',done);
      node.removeEventListener('loadeddata',done);
    };
  },[current,index,video]);
  return {current,index,frame:current && ready?.current===current && index===ready.index?current:null,
    error:failure && failure.id===id?failure.message:''};
}

function Choices({items,selected,change,label}){
  return <div className="cov-choices" role="group" aria-label={label}>
    {items.map(([value,text,icon])=><button key={value} type="button" aria-pressed={value===selected}
      title={text} aria-label={text} onClick={()=>change(value)}>{icon || text}</button>)}
  </div>;
}

export default function CoverPanel({project,notice}){
  const storageKey=keyFor(project.id);
  const [book,setBook]=useState(()=>loadDrafts(storageKey));
  const [saved,setSaved]=useState(true), [guides,setGuides]=useState(true);
  const [warning,setWarning]=useState(''),[renderError,setRenderError]=useState('');
  const [saving,setSaving]=useState(false);
  const canvas=useRef(null),thumb=useRef(null),picker=useRef(null),drag=useRef(null);
  const {ratio,items}=book, [w,h]=SIZES[ratio], draft=items[ratio];
  const sources=useMemo(()=>mediaSources(project),[project]);
  const sourceId=draft.source || sources[0]?.id || '';
  const isLocal=sourceId.startsWith('local:');
  const src=isLocal?{id:sourceId,file:localFiles.get(sourceId)}:sources.find(s=>s.id===sourceId);
  const {current,index,frame,error}=useFrame(src,draft.frame);
  const ready=!!frame && !error && !renderError;
  const patch=changes=>setBook(b=>updateDraft(b,{source:sourceId,...changes}));

  // Pin a newly selected default as soon as it exists. Subsequent exports
  // must not silently replace a carefully selected frame.
  useEffect(()=>{
    if(!draft.source && sourceId) setBook(b=>b.items[ratio]?.source || b.ratio!==ratio?b:updateDraft(b,{source:sourceId}));
  },[draft.source,sourceId,ratio]);
  useEffect(()=>{
    try {localStorage.setItem(storageKey,JSON.stringify(book));setSaved(true);}
    catch {setSaved(false);}
    const active=new Set(Object.values(book.items).map(item=>item.source));
    for(const key of localFiles.keys()){
      if(key.startsWith('local:'+project.id+':') && !active.has(key)) localFiles.delete(key);
    }
  },[storageKey,book,project.id]);

  useLayoutEffect(()=>{
    setRenderError('');setWarning('');
    const small=thumb.current;
    if(!frame){
      small.getContext('2d').clearRect(0,0,small.width,small.height);
      return;
    }
    try {
      const stats=paintCover(canvas.current,frame,draft);
      const ctx=small.getContext('2d');
      ctx.imageSmoothingQuality='high';
      ctx.drawImage(canvas.current,0,0,small.width,small.height);
      if(stats?.small) setWarning('缩略图中的字较小，建议精简标题。');
      else if(stats?.shrunk) setWarning('已自动缩小字号，让完整标题留在安全区。');
    }catch {setRenderError('画面绘制失败，请重选素材或本地图片。');}
  },[frame,draft,w,h]);

  function localImage(e){
    const file=e.target.files?.[0];
    e.target.value='';
    if(!file) return;
    const id='local:'+project.id+':'+crypto.randomUUID();
    localFiles.set(id,file);
    // Reselecting a browser file after a reload restores the saved crop.
    patch({source:id,frame:0,...(isLocal && !src.file?{}:CENTER)});
  }
  function startDrag(e){
    if(!ready || e.button!==0 || !e.isPrimary) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current={id:e.pointerId,start:draft,crop:cropRect(frame.width,frame.height,w,h,draft),
      x:e.clientX,y:e.clientY,bounds:e.currentTarget.getBoundingClientRect()};
  }
  function move(e){
    const p=drag.current;
    if(!p || p.id!==e.pointerId || !ready) return;
    patch(pan(p.start,p.crop,frame,(e.clientX-p.x)/p.bounds.width,(e.clientY-p.y)/p.bounds.height));
  }
  function keyPan(e){
    const offsets={ArrowLeft:[-.03,0],ArrowRight:[.03,0],ArrowUp:[0,-.03],ArrowDown:[0,.03]};
    if(!ready || !Object.hasOwn(offsets,e.key)) return;
    e.preventDefault();
    patch(pan(draft,cropRect(frame.width,frame.height,w,h,draft),frame,...offsets[e.key]));
  }
  function download(){
    if(!ready || saving) return;
    setSaving(true);
    const filename=(project.name || '映序').replace(/[\\/:*?"<>|]/g,'_').slice(0,90)
      +'_封面_'+ratio.replace(':','比')+'_'+w+'x'+h+'.jpg';
    const failed=()=>{setSaving(false);notice?.('封面导出失败，请检查源图后再试。',true);};
    try {
      canvas.current.toBlob(blob=>{
        if(!blob || blob.type!=='image/jpeg'){failed();return;}
        const link=document.createElement('a');
        link.href=URL.createObjectURL(blob);
        link.download=filename;
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(()=>URL.revokeObjectURL(link.href),30000);
        setSaving(false);
        notice?.('已请求下载 '+filename);
      },'image/jpeg',.97);
    }catch {failed();}
  }

  const missing=sourceId && (!src || (isLocal && !src.file));
  const message=error || renderError || (missing ? (isLocal?'请重新选择本地图片，保留了上次的取景和标题。':'这份素材已不可用，请选择其他画面。') :
    (sourceId?'正在读取画面…':'选择一张本地图片，或使用项目中的成片和素材。'));
  const step=n=>patch({frame:clamp(n,0,current?.last || 0)});
  return <section className="cover-panel">
    <div className="cov-toolbar">
      <Choices label="封面画幅" items={Object.keys(SIZES).map(k=>[k,k])}
        selected={ratio} change={r=>setBook(b=>updateDraft(b,{},r))}/>
      <span className="cov-size">{w} × {h} px</span>
      <span className="cov-state">{saved?'各画幅单独保存在本浏览器':'浏览器存储不可用，草稿暂未保存'} · 不改成片</span>
      <button className="button primary" disabled={!ready || saving} onClick={download}><Download size={15}/>下载 JPG</button>
    </div>
    <div className="cov-grid">
      <div className="cov-work">
        <div className="cov-source">
          <select aria-label="封面画面来源" value={sourceId}
            onChange={e=>patch({source:e.target.value,frame:0,...CENTER})}>
            {isLocal && <option value={sourceId}>{src.file?.name || '请重新选择本地图片'}</option>}
            {!isLocal && !src && <option value={sourceId} disabled>{missing?'原素材已不可用':'项目中暂无视频或图片'}</option>}
            {sources.map(s=><option key={s.id} value={s.id}>{s.stale?'旧版 · ':''}{s.label}</option>)}
          </select>
          <input ref={picker} type="file" hidden accept="image/jpeg,image/png,image/webp,image/avif" onChange={localImage}/>
          <button className="button small" onClick={()=>picker.current.click()}><ImagePlus size={14}/>本地图片</button>
        </div>
        {src?.stale && <p className="cov-note">此导出早于当前项目版本，切换来源可更新画面。</p>}
        {isLocal && src.file && <p className="cov-note">本地图片仅在此页面使用，刷新后需重新选择。</p>}
        <div className="cov-stage">
          <div className="cov-paper" style={{'--cover-ratio':w/h,aspectRatio:w+'/'+h}} hidden={!ready}>
            <canvas ref={canvas} width={w} height={h} tabIndex={0} aria-label="封面取景，拖动或使用方向键平移"
              onPointerDown={startDrag} onPointerMove={move} onLostPointerCapture={()=>{drag.current=null;}} onKeyDown={keyPan}/>
            {guides && <div className="cov-guides" aria-hidden="true"/>}
          </div>
          {!ready && <div role="status" className="cov-placeholder"><Camera size={26}/><span>{message}</span></div>}
        </div>
        {src?.video && current && <div className="cov-row cov-time">
          <button title="上一帧" aria-label="上一帧" disabled={index===0} onClick={()=>step(index-1)}><ChevronLeft size={17}/></button>
          <input aria-label="视频取帧" type="range" min="0" max={current.last} step="1" value={index} onChange={e=>step(+e.target.value)}/>
          <button title="下一帧" aria-label="下一帧" disabled={index===current.last} onClick={()=>step(index+1)}><ChevronRight size={17}/></button>
          <output>{frameLabel(index/current.rate)}</output>
        </div>}
        <div className="cov-row cov-zoom">
          <ZoomIn size={16}/><input type="range" aria-label="封面缩放" max="4" min="1" step=".01" value={draft.zoom}
            onChange={e=>patch({zoom:+e.target.value})}/><output>{Math.round(draft.zoom*100)}%</output>
          <button className="button small" onClick={()=>patch(CENTER)} title="重置缩放并居中"><RotateCcw size={13}/>复位</button>
          <button className="button small" aria-pressed={guides} onClick={()=>setGuides(!guides)} title="辅助线不会导出"><Scan size={13}/>安全区</button>
        </div>
        <p className="cov-hint"><Move size={13}/>拖动画面调整取景。切换到新画幅会沿用当前设计，之后可以分别修改。</p>
      </div>
      <aside className="cov-settings">
        <label>封面标题<textarea rows={2} value={draft.title} maxLength={90} placeholder="按回车换行，留空导出纯图" onChange={e=>patch({title:e.target.value})}/></label>
        <label>强调文字<input value={draft.emphasis} maxLength={40} placeholder="输入标题中的词语" onChange={e=>patch({emphasis:e.target.value})}/></label>
        <div className="cov-swatches" role="group" aria-label="强调色">
          {COLORS.map((c,i)=><button key={c} style={{background:c}} aria-pressed={draft.color===c}
            aria-label={['薄荷绿','青柠绿','明黄','浅蓝','白色'][i]} onClick={()=>patch({color:c})}/>)}
          <input type="color" aria-label="自定义强调色" value={draft.color} onChange={e=>patch({color:e.target.value})}/>
        </div>
        <div className="cov-layout">
          <Choices label="标题位置" items={[['top','上方'],['middle','居中'],['bottom','下方']]} selected={draft.position} change={position=>patch({position})}/>
          <Choices label="文字对齐" items={[['left','左对齐',<AlignLeft size={15}/>],['center','居中对齐',<AlignCenter size={15}/>],['right','右对齐',<AlignRight size={15}/>]]} selected={draft.align} change={align=>patch({align})}/>
        </div>
        <div className="cov-row">字号<input type="range" aria-label="封面字号" min="60" max="150" step="5" value={draft.scale} onChange={e=>patch({scale:+e.target.value})}/><output>{draft.scale}%</output></div>
        {draft.emphasis.trim() && !draft.title.includes(draft.emphasis.trim()) && <p className="cov-note">标题里没有这段文字，暂未高亮。</p>}
        {warning && <p className="cov-note">{warning}</p>}
        <div className="cov-proof">
          <span>缩略预览</span>
          <canvas ref={thumb} width={384} height={Math.round(384*h/w)} aria-label="封面缩略图"/>
        </div>
      </aside>
    </div>
  </section>;
}
