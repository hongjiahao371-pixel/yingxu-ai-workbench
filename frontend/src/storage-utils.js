const units=['B','KiB','MiB','GiB','TiB','PiB']

export function space(bytes) {
  if(!Number.isFinite(bytes) || bytes < 0) return '—'
  let n=bytes, i=0
  while(n>=1024 && i<units.length-1) { n/=1024; i++ }
  const digits=i===0 ? 0 : n>=10 ? 1 : 2
  return Number(n.toFixed(digits))+' '+units[i]
}

export function storageDate(value) {
  if(!value) return '—'
  const when=new Date(typeof value==='number' && value<1e12 ? value*1000 : value)
  if(!Number.isFinite(when.getTime())) return '—'
  const two=n=>String(n).padStart(2,'0')
  return when.getFullYear()+'-'+two(when.getMonth()+1)+'-'+two(when.getDate())+' '+two(when.getHours())+':'+two(when.getMinutes())+':'+two(when.getSeconds())
}

export function diskUsage({free,total}) {
  if(!Number.isFinite(free) || !(total>0) || !Number.isFinite(total) || free<0 || free>total) return null
  return Math.round((1-free/total)*1000)/10
}

export function backupSlots(entries) {
  return ['latest','rollback'].map(slot=>({
    slot, label:slot==='latest' ? '最新完整备份' : '可回退版本',
    entry:entries.find(item=>item.slot===slot)
  }))
}

export const pageSize=20

export function linkedFiles(group,file) {
  if(!file.pair) return [file]
  return group.files.filter(other=>other.pair===file.pair)
}

export function cleanupGroups(response) {
  if(!Array.isArray(response?.groups)) throw new Error('未取得清理清单，请重新扫描。')
  const seen=new Set()
  const groups=response.groups.map(group=>{
    if(!Array.isArray(group.files)) throw new Error('清理清单不完整，请重新扫描。')
    let bytes=0
    for(const file of group.files){
      if(typeof file?.id!=='string'||!file.id||seen.has(file.id)||typeof file.path!=='string'||
        !Number.isSafeInteger(file.bytes)||file.bytes<0) throw new Error('文件记录有误，请重新扫描。')
      seen.add(file.id)
      bytes+=file.bytes
    }
    return {...group,bytes}
  })
  if(seen.size&&(!response.token||typeof response.token!=='string')) throw new Error('清理清单已失效，请重新扫描。')
  return groups
}

export function setCleanupSelection(selected,files,include) {
  const next=new Set(selected)
  for(const file of files) include?next.add(file.id):next.delete(file.id)
  return next
}

export function cleanupSummary(groups,selected) {
  let bytes=0,count=0,pickedBytes=0
  const ids=[]
  const rows=groups.map(group=>{
    bytes+=group.bytes
    count+=group.files.length
    const picked=group.files.filter(f=>selected.has(f.id))
    for(const file of picked){ids.push(file.id);pickedBytes+=file.bytes}
    return {...group,picked}
  })
  return {rows,bytes,count,pickedBytes,ids}
}
