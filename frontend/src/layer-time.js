export const clamp = (n,min,max) => Math.max(min,Math.min(max,n))
export const activeAt = (item,frame) => frame>=item.start && frame<item.end
export const onFrame = (seconds,fps) => Math.floor(seconds*fps+1e-5)
export const dbGain = db => 10**((Number(db)||0)/20)

// As in Premiere's non-drop timecode, the frame counter uses the nominal rate.
export function clock(frame,fps,compact=false){
  const rate=Math.max(1,Math.round(fps))
  const n=Math.max(0,Math.round(frame))
  const sec=Math.floor(n/rate)
  const pad=x=>String(x).padStart(2,'0')
  const h=Math.floor(sec/3600),m=Math.floor(sec%3600/60)
  return (compact&&!h?'':pad(h)+':')+pad(m)+':'+pad(sec%60)+(compact?'':':'+pad(n%rate))
}
export function rulerStep(frames,fps,width){
  const rate=Math.max(1,Math.round(fps))
  const spacing=Math.max(1,frames)/Math.max(1,width)*72
  return [1,2,5,10,15,...[1,2,5,10,15,30,60,120,300,600,1200,1800,3600].map(s=>s*rate)]
    .find(n=>n>=spacing)||Math.ceil(spacing/rate)*rate
}
export function fraction(x,total){return (100*x/Math.max(total,1))+'%'}

export function snapDelta(delta,edges,marks,slack){
  let correction=slack+1
  for(const edge of edges){
    for(const mark of marks){
      const d=mark-(edge+delta)
      if(Math.abs(d)<Math.abs(correction)) correction=d
    }
  }
  return Math.abs(correction)<=slack?delta+correction:delta
}


let measure
export function fitSize(item,width,height){
  measure??=document.createElement('canvas').getContext('2d')
  const size=Math.round(item.size)
  measure.font='700 '+size+'px "HarmonyOS Sans SC","Microsoft YaHei",sans-serif'
  const tw=measure.measureText(item.text).width
  const max=width*.94-(item.kind==='caption'?0:2*Math.round(height/1080*24))
  return tw>max?Math.max(1,Math.floor(size*max/tw)):size
}


export function findSection(items,frame){
  const contains=k=>items.find(i=>i.kind===k&&activeAt(i,frame))
  return contains('voice')||contains('music')||contains('video')
}
export function moveAndDuck(items,range,height){
  if(!range)return []
  const ops=[]
  for(const i of items){
    if(i.start>=range.start&&i.end<=range.end){
      if(i.kind==='caption'&&i.y>0)ops.push({op:'set',id:i.id,fields:{y:Math.max(0,i.y-Math.round(height/15))}})
      if(i.kind==='music'&&i.gain>-60)ops.push({op:'set',id:i.id,fields:{gain:Math.max(-60,i.gain-6)}})
    }
  }
  return ops
}

export function pictureUrl(m,proxy){
  return (m.forceProxy||proxy)&&m.proxyUrl ? m.proxyUrl : m.url
}

export function activeBox(i,n) {
  const [dx,dy,s,rotation]=motionAt(i.keyframes,n-i.start)
  const sample=i.track?.[clamp(n-i.start,0,i.end-i.start-1)]
  if(!sample) return [i.x+dx,i.y+dy,i.w*s,i.h*s,(i.rotation||0)+rotation,1]
  // When dragging a tracked item the editor receives just the new reference
  // box until the back end commits the change to the whole curve.
  const root=i.track[0]
  return [sample[0]+i.x-root[0]+dx,sample[1]+i.y-root[1]+dy,(sample[2]+i.w-root[2])*s,
    (sample[3]+i.h-root[3])*s,sample[4]+(i.rotation||0)-root[4]+rotation,sample[5]]
}

// Same local frame and easing functions as backend.layer_effects.sample.
export function motionAt(keys,t){
  if(!keys?.length)return [0,0,1,0,1]
  if(t<=keys[0][0])return keys[0].slice(1,6)
  if(t>=keys.at(-1)[0])return keys.at(-1).slice(1,6)
  const j=keys.findIndex(k=>k[0]>t)
  const a=keys[j-1],b=keys[j]
  let u=(t-a[0])/(b[0]-a[0])
  if(a[6]==='out')u=1-(1-u)**3
  else if(a[6]==='smooth')u=u*u*(3-2*u)
  else if(a[6]==='hold')u=0
  return a.slice(1,6).map((v,n)=>v+u*(b[n+1]-v))
}

export function overlayOpacity(i,n) {
  return (i.opacity??1)*motionAt(i.keyframes,n-i.start)[4]*clamp(Math.min(i.fadeIn?(n-i.start)/i.fadeIn:1,i.fadeOut?(i.end-1-n)/i.fadeOut:1),0,1)
}

export function ringArc(degrees,w,h) {
  const [a=0,b=360]=degrees||[]
  const sweep=b-a
  if(sweep<=0)return ''
  const x=w/2,y=h/2
  function pt(t) {return [x*(1+Math.cos(t*Math.PI/180)),y*(1+Math.sin(t*Math.PI/180))].join(' ')}
  if(sweep>=359.9999)return 'M'+w+' '+y+' A'+x+' '+y+' 0 1 1 0 '+y+' A'+x+' '+y+' 0 1 1 '+w+' '+y+' Z'
  return 'M'+pt(a)+' A'+x+' '+y+' 0 '+(sweep>180?1:0)+' 1 '+pt(b)
}

// Existing time and clip IDs remain stable. Overwrite cuts only affected
// unlocked image ranges. It never ripples voice, captions or later scenes.
export function placeShot(doc,source,offset,start,length,uid){
  const end=start+length
  const m=doc.media[source]
  if(!m||!['video','image'].includes(m.kind)||length<1||offset<0||offset+length>m.frames||start<0||end>doc.frames)
    throw Error('源素材或可用时间线不足')
  const ops=[]
  for(const i of doc.items){
    if(i.kind!=='video'||i.end<=start||i.start>=end)continue
    if(i.locked)throw Error('覆盖范围内有锁定画面，请缩短选段或先解锁')
    if(i.start<start){
      ops.push({op:'set',id:i.id,fields:{end:start}})
      if(i.end>end)ops.push({op:'add',item:{id:uid(),kind:'video',source:i.source,name:i.name,start:end,end:i.end,offset:i.offset+end-i.start,hidden:i.hidden,...(i.crop?{crop:i.crop}:{})}})
    }else if(i.end>end)ops.push({op:'set',id:i.id,fields:{start:end,offset:i.offset+end-i.start}})
    else ops.push({op:'remove',id:i.id})
  }
  ops.push({op:'add',item:{kind:'video',id:uid(),source,offset,name:m.name.slice(0,64),start,end}})
  return ops
}

export function videoSpans(items) {
  const list=items.filter(i=>i.kind==='video'&&!i.hidden).sort((a,b)=>a.start-b.start)
  const out=[]
  for(const i of list){
    const prev=out.at(-1)
    if(prev&&prev.source===i.source&&String(prev.crop||[])===String(i.crop||[])&&prev.end===i.start&&prev.offset+prev.end-prev.start===i.offset)prev.end=i.end
    else out.push({...i})
  }
  return out
}

export function stackClips(items) {
  const ends=[],result=new Map()
  for(const i of [...items].sort((a,b)=>a.start-b.start)){
    let row=ends.findIndex(end=>i.start>=end)
    if(row<0)row=ends.length
    ends[row]=i.end
    result.set(i.id,row)
  }
  return {rows:Math.max(1,ends.length),index:result}
}

export function cropStyle(crop,m,doc) {
  if(!crop?.length||!m.width||!m.height)return {}
  const [x,y,w,h]=crop
  const scale=(m.fit==='contain'?Math.min:Math.max)(doc.width/w,doc.height/h)
  return {
   left:fraction((doc.width-w*scale)/2-x*scale,doc.width),top:fraction((doc.height-h*scale)/2-y*scale,doc.height),
   width:fraction(scale*m.width,doc.width),height:fraction(scale*m.height,doc.height),
   objectFit:'fill',clipPath:'inset('+[fraction(y,m.height),fraction(m.width-w-x,m.width),fraction(m.height-h-y,m.height),fraction(x,m.width)].join(' ')+')'
  }
}
