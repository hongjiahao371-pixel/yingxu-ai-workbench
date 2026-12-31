import {clockTime as tc} from './picture-check-utils.js';
export const states={early:'提前出场',check:'画面待核',unknown:'缺少依据',supported:'有对应线索',context:'叙述衔接',protected:'试听保护'};
export function allChecks(data){
 return [...(data?.rows||[]),...(data?.extra_checks||[])].sort((a,b)=>a.start-b.start);
}
export function previewTime(a){
 if(a.kind!=='video'||a.source_out==null)return a.source_in;
 return a.observed_at!=null&&a.observed_at>=a.source_in&&a.observed_at<a.source_out?a.observed_at:(a.source_in+a.source_out)/2;
}
export function order(rows){
 return [...rows].sort((a,b)=>{
  const r=x=>x.state==='early'?0:x.need?1:x.state==='check'?2:3;
  const overlap=x=>x.expected?Math.min(x.end,x.expected.end)-Math.max(x.start,x.expected.begin):0;
  return r(a)-r(b)||overlap(b)-overlap(a)||a.start-b.start;
 });
}
export function referenceFor(row,terms,chosen){
 const target=chosen||row?.expected?.term;
 return terms.find(t=>t.name===target&&t.reference!=null);
}
export function cueRows(rows,search,filter){
 const q=search.toLowerCase().trim();
 return rows.filter(r=>(!filter||(filter==='gap'?r.need:filter==='early'?r.expected:r.state===filter))&&(!q||
  [r.text,r.title,r.expected?.term,...r.evidence.map(e=>e.text)].some(t=>t?.toLowerCase().includes(q))));
}
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const tr=(cells,tag='td')=>'<tr>'+cells.map(v=>'<'+tag+'>'+esc(v)+'</'+tag+'>').join('')+'</tr>';
const table=(cols,rows)=>'<div><table><thead>'+tr(cols,'th')+'</thead><tbody>'+rows.map(r=>tr(r)).join('')+'</tbody></table></div>';
export function overview(p,d){
 const warnings=allChecks(d).filter(r=>r.expected||r.need);
 const sections=d.score.sections;
 const options=d.rows.map(r=>[tc(r.start)+' – '+tc(r.end),r.text,r.title+' · '+states[r.state],
   r.evidence.map(e=>e.kind+' '+e.text).join('\n')||'无画面依据',
   r.action+(r.expected?'\n'+r.expected.term+' 建议出场于 '+tc(r.expected.expected):''),
   r.alternatives.map(a=>a.name+'　'+tc(a.source_in)+(a.source_out!=null?' – '+tc(a.source_out):'')+'\n'+a.evidence+' '+a.detail+(a.cautions.length?'（'+a.cautions.join('，')+'）':'')).join('\n')||(r.need?'待找  '+r.need:'—')]);
 return '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'+
 '<meta http-equiv="Content-Security-Policy" content="default-src \'none\';style-src \'unsafe-inline\'"><title>剪辑判断 · '+esc(p.name)+'</title>'+
 '<style>body{background:#101519;color:#e5ecef;max-width:1400px;margin:28px auto;padding:0 3%;font:15px/1.7 system-ui,"Microsoft YaHei",sans-serif}b,a,h2{color:#c7ef90}a{margin-right:14px}p{color:#b5c3cf}h1{font-size:28px}h2{font-size:20px;margin:34px 0 8px}table{border-collapse:collapse;width:100%;text-align:left;font-size:14px}td,th{padding:12px;white-space:pre-line;border-bottom:1px solid #34414c;vertical-align:top;min-width:82px;overflow-wrap:anywhere}td:first-child{font-variant-numeric:tabular-nums;color:#c6e2f2}th{color:#c9d7e2;background:#23303a}tr:nth-child(even){background:#191f24}div{overflow-x:auto}section{display:flex;gap:3px;align-items:end;background:#1e262c;height:115px;border-radius:8px;padding:10px}i{background:#b9e68b;border-radius:3px;min-width:1px}@media print{body,td:first-child,p,b,a,h2{color:#101519;background:white}tr{break-inside:avoid}td,th{font-size:10px;min-width:1px;padding:5px}th{background:#eee;color:black}}</style>'+
 '<main><b>映序　/　剪辑判断　·　r'+Number(p.revision)+'</b><h1>'+esc(p.name)+'</h1><p>'+esc(d.mode==='srt'?'按临时字幕和素材描述提供建议，不推断当前时间线画面。':d.scope)+'<br>'+esc(d.mode==='srt'?'临时 SRT 与素材库对照，未关联当前工程镜头。':'使用工程带时间字幕和现有镜头。')+'</p>'+
 '<a href="#focus">出场与缺口</a><a href="#score">配乐节奏</a><a href="#cue">逐句选镜</a>'+
 (d.outside?'<p>有 '+Number(d.outside)+' 句字幕超出时间线，已略过。</p>':'')+
 (d.settings?.allow?'<p>已允许提前预告，未检查提前出场。</p>':d.settings?.term?'<p>仅核对 '+esc(d.settings.term)+' 的出场'+(d.settings.reveal!=null?'，指定时间 '+tc(d.settings.reveal):'')+'。</p>':'')+
 '<h2 id="focus">出场与缺口</h2><p>'+d.early_shots+' 个镜头可能提前出场　·　'+d.gaps+' 句需要查找素材。请先查素材库，描述不足也会造成缺口。</p>'+
 (warnings.length?table(['时间','对应字幕或插镜','画面依据或待找内容','处理建议'],warnings.map(r=>[tc(r.start),r.text,r.expected?tc(r.expected.begin)+' '+r.expected.evidence+' · '+r.expected.detail:r.need,r.expected?'将 '+r.expected.term+' 留到 '+tc(r.expected.expected)+' 附近。'+r.action:r.action])):'')+
 '<h2 id="score">配乐节奏</h2><p>'+esc(d.score.coverage_label)+'　'+esc(d.score.scope)+'</p><section>'+
 sections.map(r=>'<i title="'+esc(tc(r.start)+' '+r.title)+'" style="height:'+Math.max(2,Number(r.energy))+'%;flex:'+Number(r.end-r.start)+'"></i>').join('')+
 '</section>'+table(['起点','段落','建议强度','口播提示','调度建议','判断依据'],sections.map(r=>[tc(r.start),r.title,r.energy,r.cue,r.action,r.reason]))+
 '<h2 id="cue">逐句选镜 · '+options.length+' 句</h2>'+table(['时间','口播字幕','作用','当前画面线索','建议','候选素材与源时间'],options)+'</main></html>';
}
