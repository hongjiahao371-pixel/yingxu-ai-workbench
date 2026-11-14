// Mirrors label_renderer.composite_at; raster glyphs come from the backend.
export const smooth=x=>{x=Math.min(1,Math.max(0,x));return x*x*(3-2*x)};
export function visibility(label,layer,time,duration,style){
 const start=label.start??0,end=label.end??duration,t=time-start,len=end-start;
 if(t<0||t>=len)return {opacity:0,reveal:0};
 if(label.animation==='none')return {opacity:1,reveal:1};
 return {opacity:smooth((t-layer.delay)/style.fade_in_seconds)*smooth((len-t)/style.fade_out_seconds),
  reveal:label.animation==='reveal'?smooth((t-layer.delay)/.32):1};
}
export function moveLabel(label,dx,dy,width,height){
 return {...label,x:Math.round((label.x+dx/width)*100000)/100000,y:Math.round((label.y+dy/height)*100000)/100000};
}
