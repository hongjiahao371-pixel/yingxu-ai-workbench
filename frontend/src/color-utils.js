import {clamp} from './layer-time.js'

export const regionDefaults={cx:.5,cy:.5,rx:.22,ry:.26,angle:0,feather:35,keys:[]}
export const localDefaults={...regionDefaults,shape:'ellipse',name:'',enabled:true,invert:false,opacity:100}
export const mediaFrame=(shot,n)=>n-shot.start+(shot.offset||0)
const fields=['cx','cy','rx','ry','angle']
const positions=a=>Object.fromEntries(fields.map(k=>[k,a[k]??regionDefaults[k]]))
export function regionAt(mask,n){
 const keys=mask?.keys||[]
 const base={...regionDefaults,...mask}
 if(!keys.length)return base
 const right=keys.findIndex(k=>k.frame>=n)
 const b=keys[right]||keys.at(-1)
 const a=right>0?keys[right-1]:b
 const t=a===b?0:(n-a.frame)/(b.frame-a.frame)
 for(const k of fields){
  const l=a[k]??base[k],r=b[k]??base[k]
  if(k==='angle'&&t>0&&t<1)base[k]=(l+t*((r-l+540)%360-180)+540)%360-180
  else base[k]=l*(1-t)+r*t
 }
 if(a.opacity!=null||b.opacity!=null){
  const value=base.opacity??100
  base.opacity=(a.opacity??value)*(1-t)+(b.opacity??value)*t
 }
 return base
}
export function curvePath(values){
 const points=[0,...values.map((v,i)=>(i+1)*.25+v*.0012),1]
 const d=points.slice(1).map((v,i)=>v-points[i])
 const m=[d[0],...d.slice(1).map((v,i)=>2*d[i]*v/(v+d[i])),d[3]]
 return d.reduce((path,_,i)=>{
  const x=i*75,y=j=>110*(1-points[j])
  return path+' C'+[x+25,y(i)-110*m[i]/3,x+50,y(i+1)+110*m[i+1]/3,x+75,y(i+1)].join(' ')
 },'M0 110')
}
export function setGeometry(mask,n,update,keyed=!!mask.keys?.length){
 if(!keyed)return {...mask,...update}
 const at=regionAt(mask,n)
 const opacity=(mask.keys?.find(k=>k.frame===n)?.opacity!=null ||
    (!mask.keys?.some(k=>k.frame===n)&&mask.keys?.some(k=>k.opacity!=null)))?{opacity:at.opacity??100}:{}
 const point={...positions(at),...opacity,...update,frame:n}
 const keys=(mask.keys||[]).filter(k=>k.frame!==n).concat(point).sort((a,b)=>a.frame-b.frame)
 return {...mask,keys}
}
export function removeKey(mask,n){
 const keys=mask.keys.filter(k=>k.frame!==n)
 const at=regionAt(mask,n)
 return {...mask,...(keys.length?{}:{...positions(at),...(at.opacity!=null?{opacity:at.opacity}:{})}),keys}
}
// Rotate in image pixels (shape radii are relative to width and height separately).
export function dragGeometry(g,mode,dx,dy,w,h){
 const rad=g.angle*Math.PI/180
 const cos=Math.cos(rad),sin=Math.sin(rad)
 const tidy=n=>+n.toFixed(6)
 if(mode==='move')return {cx:tidy(clamp(g.cx+dx/w,0,1)),cy:tidy(clamp(g.cy+dy/h,0,1))}
 const sx=(cos*dx+sin*dy)/w,sy=(-sin*dx+cos*dy)/h
 if(mode==='rotate')return {angle:Math.round(Math.atan2(dx+Math.sin(rad)*h*g.ry,-dy+Math.cos(rad)*h*g.ry)*180/Math.PI)}
 return mode==='width'?{rx:tidy(clamp(g.rx+sx,.001,2))}:{ry:tidy(clamp(g.ry+sy,.001,2))}
}

export function scopePixels(pixels,width,height,parade){
 const size=parade?width*3:width
 const raster=new Uint32Array(size*256)
 let lum=0,black=0,white=0
 for(let i=0;i<width*height;i++){
  const x=i%width
  const r=pixels[i*4],g=pixels[i*4+1],b=pixels[i*4+2]
  const y=Math.round(.2126*r+.7152*g+.0722*b)
  lum+=y
  if(!y)black++
  if(y===255)white++
  if(parade){
   for(let c=0;c<3;c++)raster[(255-pixels[4*i+c])*size+x+c*width]++
  }else raster[(255-y)*size+x]++
 }
 return {raster,size,luma:lum/(width*height),black,white}
}

// Display-referred Rec.709 chroma, nominal full scale ±0.5, positive Cr upward.
export function chroma709(r,g,b){
 const y=.2126*r+.7152*g+.0722*b
 return [clamp(Math.round(127.5+(b-y)/1.8556),0,255),clamp(Math.round(127.5-(r-y)/1.5748),0,255)]
}
export function vectorDensity(pixels){
 const density=new Uint32Array(65536)
 for(let i=0;i<pixels.length;i+=4){
  const [x,y]=chroma709(pixels[i],pixels[i+1],pixels[i+2])
  density[y*256+x]++
 }
 return density
}
