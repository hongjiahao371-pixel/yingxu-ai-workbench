export const groups={vision:'画面理解',rhythm:'剪辑节奏',color:'调色'};
export const maxBytes=1024*1024;
function requireField(ok,message='报告缺少必填项，或字段格式不符合要求。'){
 if(!ok)throw new Error(message);
}
function line(value,max){
 requireField(typeof value==='string'&&value.trim()&&value.length<=max&&!/[\u0000\u202a-\u202e\u2066-\u2069]/.test(value));
 return value.trim();
}
function isObject(x){return x!==null&&typeof x==='object'&&!Array.isArray(x)}
const letter=value=>typeof value==='string'&&/^[A-Z]$/.test(value);

// Keep only the fields needed for display. No embedded links or file paths are opened.
export function parseRehearsal(data){
 requireField(isObject(data)&&data.schema==='yingxu-rehearsal-1','请选择映序实拍复核 JSON。内置样题记录不能用于实拍对照。');
 requireField(Number.isSafeInteger(data.requests)&&data.requests>=0);
 requireField(data.complete===undefined||typeof data.complete==='boolean');
 requireField(data.method===undefined||['visual','measured'].includes(data.method),'不支持该报告的测试方法。');
 requireField(Array.isArray(data.cases)&&data.cases.length<=300,'报告需要包含题目列表，最多可显示 300 题。');
 const ids=new Set();
 const cases=data.cases.map(row=>{
  requireField(isObject(row)&&typeof row.category==='string'&&Object.hasOwn(groups,row.category)&&letter(row.gold));
  const id=line(row.id,128);
  requireField(!ids.has(id),'题号重复，无法对齐两份报告。');
  ids.add(id);
  const picks=row.picks;
  requireField(picks===null||Array.isArray(picks)&&(data.complete===false?[0,1,2]:[1,2]).includes(picks.length)&&picks.every(v=>v===null||letter(v)),
    '每题需要一至两轮选项，未测请填 null。');
  return {id,category:row.category,prompt:line(row.prompt,4000),gold:row.gold,reason:line(row.reason,4000),picks:picks??[]};
 });
 let mix=null;
 if(data.mix!==null){
  requireField(isObject(data.mix));
  const {source,passed,before_lufs,after_lufs,true_peak_dbtp}=data.mix;
  requireField(['local','model'].includes(source)&&typeof passed==='boolean'&&
   [before_lufs,after_lufs,true_peak_dbtp].every(Number.isFinite),'混音结果缺少有效的来源、响度、真峰值或验收状态。');
  mix={source,passed,before_lufs,after_lufs,true_peak_dbtp};
 }
 return {suite:line(data.suite,160),model:line(data.model,180),created:line(data.created,80),requests:data.requests,cases,mix,method:data.method??'visual',incomplete:data.complete===false};
}

export async function readRehearsal(file){
 requireField(file.size>0&&file.size<=maxBytes,'请选择不超过 1 MB 的非空 JSON 文件。');
 let data;
 try{data=JSON.parse(await file.text())}
 catch{throw new Error('无法读取 JSON，请检查文件内容与编码。')}
 return parseRehearsal(data);
}

export function alignReports(reports){
 requireField(reports.length>=1&&reports.length<=2,'一次最多对照两份报告，请先移除一份。');
 if(reports.length===1)return reports;
 const [a,b]=reports;
 const byId=new Map(b.cases.map(x=>[x.id,x]));
 requireField(a.suite===b.suite&&a.cases.length===byId.size&&a.cases.every(x=>{
   const y=byId.get(x.id);
   return y&&x.category===y.category&&x.gold===y.gold&&x.prompt===y.prompt;
 }),'两份报告的题组、题目或参考答案不同，无法直接对照。');
 return [a,{...b,cases:a.cases.map(x=>byId.get(x.id))}];
}

export function judgement(row){
 const [a,b]=row.picks;
 if(!a&&!b)return '未测';
 if(!a||!b)return (a||b)===row.gold?'单轮命中':'单轮选偏';
 if(a!==b)return '换序分歧';
 return a===row.gold?'两轮命中':'两轮选偏';
}
export function score(rows){
 const done=rows.filter(r=>r.picks[0]&&r.picks[1]);
 return {both:done.filter(r=>r.picks.every(p=>p===r.gold)).length,complete:done.length,total:rows.length};
}
