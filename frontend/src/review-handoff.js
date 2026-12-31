import {clockTime, decisions, offsets} from './picture-check-utils.js';

const origin=row=>row.manual?'手动批注':'画面体检';
const ordered=rows=>[...rows].sort((a,b)=>a.at-b.at);
const percent=n=>Number((n*100).toFixed(4))+'%';

function cell(value){
  let text=String(value??'').replace(/\0/g,'');
  // Quoting alone doesn't stop spreadsheet programs evaluating formulas.
  if(/^[\s\u200b-\u200f\ufeff]*[=+@\-＝＋＠－]|^[\r\n\t]/u.test(text))text="'"+text;
  return '"'+text.replace(/"/g,'""')+'"';
}

export function reviewCsv(rows,meta){
  const isExport=meta.source==='export',offset=offsets(meta);
  // Preserve the first fourteen columns for existing 0.22 review sheets.
  const header=['文件','来源','扫描编号','类型','复核状态','文件入点','文件疑点','文件出点','时间线入点','时间线疑点','时间线出点','镜头序号','镜头编号','提示',
    '记录编号','标记方式','框左边距','框上边距','框宽','框高'];
  const items=ordered(rows).map(r=>{
    const times=[r.start??r.at,r.at,r.end];
    return [
      meta.name,isExport?meta.stale?'旧版导出':'导出':'素材',r.manual?'':meta.scan_id,r.category,decisions[r.status]||decisions.pending,
      ...times.map(clockTime),...(isExport?times.map(t=>clockTime(t+offset)):['','','']),
      Number.isInteger(r.scene_index)?r.scene_index+1:'',r.scene_id,r.text,
      r.id,origin(r),...(r.rect?.map(percent)??['','','','']),
    ];
  });
  return '\uFEFF'+[header,...items].map(cols=>cols.map(cell).join(',')).join('\r\n')+'\r\n';
}

// xmeml stores a nominal integer timebase. NTSC divides that rate by 1.001.
function sequenceRate(fps){
  if(Number.isFinite(fps)&&fps>0){
    for(const base of [24,25,30,48,50,60,100,120]){
      const ntsc=[24,30,48,60,120].includes(base)&&Math.abs(fps-base*1000/1001)<.00051;
      if(ntsc||fps===base)return {
        exact:ntsc?base*1000/1001:base,
        xml:'<rate><timebase>'+base+'</timebase><ntsc>'+(ntsc?'TRUE':'FALSE')+'</ntsc></rate>',
      };
    }
  }
  throw new Error('当前视频帧率无法准确写入返修 XML，请改用 CSV。');
}

const entities={'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&apos;'};
function xml(value){
  return String(value??'')
    .replace(/[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\u{10000}-\u{10ffff}]/gu,'')
    .replace(/[&<>"']/g,ch=>entities[ch]);
}

function markerText(r){
  const area=r.rect?'　框选区域（左、上、宽、高）'+r.rect.map(percent).join('、'):'';
  const time=clockTime(r.at)+(r.end>r.at?' – '+clockTime(r.end):'');
  return [r.text,origin(r)+'　文件时间 '+time+area].join('\n');
}

export function reviewMarkers(rows,meta){
  const repairs=ordered(rows.filter(r=>r.status==='repair'));
  if(!repairs.length)throw new Error('请先将要交接的记录标为「需修」。');
  const {exact,xml:rate}=sequenceRate(meta.fps);
  const {width,height,duration}=meta;
  const offset=meta.source==='export'?(meta.offset??0):0;
  if(![width,height].every(n=>Number.isSafeInteger(n)&&n>0)||
     !Number.isFinite(duration)||duration<=0||!Number.isFinite(offset)||offset<0)
    throw new Error('请先读取视频尺寸、时长与起点，再导出返修 XML。');
  const start=Math.round(offset*exact),frames=Math.max(1,Math.round(duration*exact));
  const total=start+frames;
  const markers=repairs.map((r,i)=>{
    if(!Number.isFinite(r.at)||!Number.isFinite(r.end)||r.at<0||r.end<r.at||r.end>duration+.001)
      throw new Error('有批注超出当前视频的时间范围，请核对后再导出。');
    const first=start+Math.min(frames-1,Math.round(r.at*exact));
    const out=r.end>r.at?Math.min(total,Math.max(first+1,start+Math.round(r.end*exact))):-1;
    const label='需修 '+String(i+1).padStart(2,'0')+' · '+r.category;
    return '    <marker><name>'+xml(label)+'</name><comment>'+xml(markerText(r))+'</comment>'+
      '<in>'+first+'</in><out>'+out+'</out></marker>';
  });
  // Keep this sequence independent of the edit, with no file references.
  return [
    '<?xml version="1.0" encoding="UTF-8"?>','<!DOCTYPE xmeml>','<xmeml version="5">',
    '  <sequence id="sequence-1">',
    '    <name>映序返修 · '+xml(meta.name)+'</name>',
    '    <duration>'+total+'</duration>', '    '+rate,
    '    <timecode>'+rate+'<string>00:00:00:00</string><frame>0</frame><displayformat>NDF</displayformat></timecode>',
    ...markers,
    '    <media>',
    '      <video><format><samplecharacteristics>'+rate+'<width>'+width+'</width><height>'+height+'</height>',
    '        <anamorphic>FALSE</anamorphic><pixelaspectratio>square</pixelaspectratio><fielddominance>none</fielddominance>',
    '      </samplecharacteristics></format><track><enabled>TRUE</enabled><locked>FALSE</locked></track></video>',
    '      <audio><numOutputChannels>2</numOutputChannels><format><samplecharacteristics>',
    '        <depth>24</depth><samplerate>48000</samplerate>',
    '      </samplecharacteristics></format><track><enabled>TRUE</enabled><locked>FALSE</locked></track></audio>',
    '    </media>','  </sequence>','</xmeml>','',
  ].join('\n');
}
