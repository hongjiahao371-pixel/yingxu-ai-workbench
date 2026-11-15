import React,{useState} from 'react';
import {Monitor,RefreshCw} from 'lucide-react';

export default function RenderEngineStatus({api}){
 const [result,setResult]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const check=async()=>{setBusy(true);setError('');try{setResult(await api('/render-engine?refresh=true'))}catch(e){setResult(null);setError(e.message)}finally{setBusy(false)}};
 const features={lut:'LUT 还原',stabilization:'画面增稳',denoise:'降噪',grading:'调色'};
 return <div className="engine-card compact" aria-label="本地导出检测">
  <div><Monitor size={17}/><strong>本地导出检测</strong></div>
  <p>{result?result.message:'先试编码，再选择显卡或 CPU。仅使用合成画面，无模型费用。'}</p>
  {result&&<><div className={'engine-state '+(result.ready?'ready':'')} role="status">{result.ready?'视频编码与文件检查工具可用':'需要检查本机环境'}</div>
   <p>{Object.entries(features).map(([key,label])=>`${label} ${result.features[key]?'✓':'缺少滤镜'}`).join(' · ')}</p>
   {result.missing_fonts.length>0&&<p role="alert">缺少字体：{result.missing_fonts.join('、')}。请安装后再导出含文字的画面。</p>}
   <details><summary>查看检测详情</summary>{result.attempts.map(a=><p key={a.codec} style={{overflowWrap:'anywhere',whiteSpace:'pre-wrap'}}>{a.codec} · {a.ok?'通过':'未通过'}<br/>{a.detail}</p>)}<p>画面解码使用 CPU；不会改变调色、剪点或混音。</p></details>
  </>}
  {error&&<p role="alert">{error}</p>}
  <button className="button small" disabled={busy} onClick={check}><RefreshCw size={14}/>{busy?'正在试编码…':result?'重新检测':'检测导出环境'}</button>
 </div>;
}
