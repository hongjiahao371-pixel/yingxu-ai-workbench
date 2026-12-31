export const types = {manual:'手动批注',soft:'疑似虚焦',shake:'抖动',stutter:'卡顿',flash:'闪帧'};
export const decisions = {pending:'待查',keep:'保留',repair:'需修',done:'已修'};
export const clampTime = (value,duration) => Math.max(0,Math.min(value,duration));
export function clockTime(seconds) {
  const ms=Math.max(0,Math.round(seconds*1000));
  const parts=[Math.floor(ms/3600000),Math.floor(ms/60000)%60,Math.floor(ms/1000)%60];
  if(!parts[0])parts.shift();
  return parts.map(n=>String(n).padStart(2,'0')).join(':')+'.'+String(ms%1000).padStart(3,'0');
}
export function contextRange(item,duration) {
  return item?[clampTime(item.start-1,duration),clampTime(item.end+1,duration)]:[0,duration];
}
export function stepTime(seconds,delta,fps,duration) {
  // Seek inside the target frame. An exact boundary may be rounded down by a decoder.
  const frame=Math.floor(seconds*fps+1e-5)+delta;
  return clampTime((Math.max(0,frame)+.1)/fps,Math.max(0,duration-.001));
}
export function offsets(report) {
  return report?.source==='export'?Number(report.offset)||0:0;
}
export const rowKey = row => row.kind==='manual'?'manual:'+row.note.id:[row.kind,row.start,row.end,row.peak].join('|');
export function visibleRows(rows,marks,kind,state,sort) {
  const list=rows.filter(r=>(!kind||r.kind===kind)&&(!state||(marks[rowKey(r)]||'pending')===state));
  return list.sort((a,b)=>(sort==='score'?b.score-a.score:0)||a.start-b.start||a.end-b.end);
}
function csvCell(value) {
  let text=String(value??'');
  if(/^\s*[=+@-]|^[\r\n\t]/.test(text))text="'"+text;
  return '"'+text.replace(/"/g,'""')+'"';
}
export function reportCsv(report,marks) {
  const isExport=report.source==='export', offset=offsets(report);
  const header=['文件','来源','扫描编号','类型','复核状态','文件入点','文件疑点','文件出点','时间线入点','时间线疑点','时间线出点','镜头序号','镜头编号','提示'];
  const lines=report.candidates.map(r=>{
    const times=[r.start,r.peak,r.end];
    const seq=Number.isInteger(r.scene_index)?r.scene_index+1:'';
    return [report.name,isExport?report.stale?'旧版导出':'导出':'素材',report.scan_id,types[r.kind]||r.kind,decisions[marks[rowKey(r)]]||decisions.pending,
      ...times.map(clockTime),...(isExport?times.map(t=>clockTime(t+offset)):['','','']),seq,r.scene_id,r.detail];
  });
  return '\uFEFF'+[header,...lines].map(line=>line.map(csvCell).join(',')).join('\r\n')+'\r\n';
}
