import {nativePass} from './native-surface.js'
import {sourceOf} from './native-timeline.js'
// Timeline compositor. All positions and masks use the full output coordinate
// system. Only the optional proxy surface and its decoder run at a smaller size.
import {activeBox,fitSize,overlayOpacity} from './layer-time.js'
import {createTextures} from './play-resources.js'

const surfaces=new WeakMap()

export function mainRect(item,media,doc) {
 const w=media.width,h=media.height
 const [u,v,cw,ch]=item.crop?.length?item.crop:[0,0,w,h]
 const scale=(media.fit==='contain'?Math.min:Math.max)(doc.width/cw,doc.height/ch)
 return {
  box:[doc.width/2,doc.height/2,cw*scale,ch*scale,0],
  uv:[u/w,v/h,cw/w,ch/h]
 }
}

function sheet(w,h){
 if(!(w>0&&h>0&&w*h<=32e6))throw Error('图层纹理超出浏览器上限')
 const canvas=document.createElement('canvas')
 canvas.width=Math.ceil(w);canvas.height=Math.ceil(h)
 const ctx=canvas.getContext('2d')
 if(!ctx||w*h>32e6)throw Error('图层纹理超出浏览器上限')
 return ctx
}

export function highlightRanges(text,focus=[]){
 const ranges=[]
 for(const word of focus||[]){
  if(!word)continue
  let i=0
  while((i=text.indexOf(word,i))>=0){ranges.push([i,i+word.length]);i+=word.length}
 }
 const offsets=[...new Set([0,text.length,...ranges.flat()])].sort((a,b)=>a-b)
 return offsets.slice(1).map((end,j)=>{
  const start=offsets[j]
  return {start,end,hot:ranges.some(([a,b])=>a<=start&&b>=end)}
 })
}

// Text and static card components become tight RGBA textures once. Their
// placement, opacity, animation and compositing remain separate GPU operations.
function lettering(item,doc){
 const sz=fitSize(item,doc.width,doc.height)
 const font='700 '+sz+'px "HarmonyOS Sans SC","Microsoft YaHei",sans-serif'
 const measure=sheet(1,1);measure.font=font
 const label=item.kind==='label',k=doc.height/1080
 const width=measure.measureText(item.text).width
 const pad=label?k*24:Math.ceil(sz*.36)
 const ctx=sheet(width+pad*2,sz+(label?k*28:pad*2))
 const w=ctx.canvas.width,h=ctx.canvas.height
 if(label){
  ctx.fillStyle=(item.background||'#0b171e')+'e8'
  ctx.beginPath();ctx.roundRect(0,0,w,h,16*k);ctx.fill()
  ctx.fillStyle=item.accent;ctx.beginPath();ctx.roundRect(0,0,k*6,h,3*k);ctx.fill()
 }
 ctx.font=font;ctx.textAlign='left';ctx.textBaseline='middle'
 const y=h/2,x=(w-width)/2
 if(!label){
  ctx.strokeStyle='#080f12';ctx.lineWidth=sz*.18;ctx.lineJoin='round'
  ctx.shadowColor='#0009';ctx.shadowOffsetY=sz*.07;ctx.shadowBlur=sz*.1
  ctx.strokeText(item.text,x,y)
  ctx.shadowColor='transparent'
 }
 for(const {start,end,hot} of highlightRanges(item.text,item.focus)){
  ctx.fillStyle=hot?item.accent:item.color
  ctx.fillText(item.text.slice(start,end),x+measure.measureText(item.text.slice(0,start)).width,y)
 }
 return ctx.canvas
}
const families={
 bold:'700 $px "Source Han Sans CN","Microsoft YaHei",sans-serif',
 heavy:'900 $px "Source Han Sans CN","Microsoft YaHei",sans-serif',
 number:'700 $px Arial,"Microsoft YaHei",sans-serif',
 yahei:'700 $px "Microsoft YaHei",sans-serif'
}
function card({width,height,parts}){
 const ctx=sheet(width,height)
 for(const p of parts){
  const {x,y,w,h}=p
  ctx.save();ctx.fillStyle=p.color
  if(p.kind==='text'){
   ctx.textBaseline='middle';ctx.textAlign=p.align
   ctx.font=(families[p.font]||families.bold).replace('$',p.size)
   ctx.fillText(p.text,x,y)
  }else if(p.kind==='rect'){
   ctx.globalAlpha=p.opacity
   if(p.shadow){ctx.shadowColor='#0a131f73';ctx.shadowOffsetY=30;ctx.shadowBlur=35}
   ctx.beginPath();ctx.roundRect(x,y,w,h,Math.min(w/2,h/2,p.radius));ctx.fill()
  }else{
   ctx.translate(x,y);ctx.scale(w/100,h/100)
   ctx.beginPath();ctx.arc(50,50,50,0,Math.PI*2);ctx.fill()
   ctx.beginPath();ctx.arc(50,50,27,0,Math.PI*2);ctx.lineWidth=6;ctx.strokeStyle='white';ctx.stroke()
   ctx.beginPath();ctx.moveTo(50,29);ctx.lineTo(50,51);ctx.lineTo(64,59);ctx.stroke()
  }
  ctx.restore()
 }
 return ctx.canvas
}

const vs='#version 300 es\n'+String.raw`
uniform vec2 stage;
uniform vec4 box;
uniform float angle;
uniform vec4 rect;
out vec2 uv;
void main(){
 vec2 c=vec2(float(gl_VertexID & 1),float(gl_VertexID >> 1));
 vec2 q=(c-.5)*box.zw;
 float a=cos(angle),b=sin(angle);
 vec2 p=box.xy+mat2(a,b,-b,a)*q;
 uv=rect.xy+rect.zw*c;
 gl_Position=vec4((2.*p/stage-1.)*vec2(1.,-1.),0.,1.);
}`
const fs='#version 300 es\n'+String.raw`
precision highp float;
uniform sampler2D pic;
uniform vec3 grade;
uniform float opacity;
uniform vec4 arc;
uniform vec3 tint;
uniform float thick;
in vec2 uv;
out vec4 pixel;
void main(){
 if(thick>0.){
  vec2 q=(uv-.5)*arc.zw;
  vec2 e=q*2./(arc.zw-(thick+4.));
  float a=mod(atan(e.y,e.x)-arc.x,6.2831853);
  vec2 unit=normalize(e+1.e-9);
  float denom=max(length(2.*unit/(arc.zw-(thick+4.))),1.e-5);
  float d=abs(length(e)-1.)/denom;
  if(a>arc.y){
   vec2 r=(arc.zw-(thick+4.))*.5;
   vec2 s=vec2(cos(arc.x),sin(arc.x));
   vec2 t=vec2(cos(arc.x+arc.y),sin(arc.x+arc.y));
   d=min(distance(q,r*s),distance(q,r*t));
  }
  float edge=max(.5,fwidth(d)*.5);
  pixel=vec4(tint,1.-smoothstep(thick*.5-edge,thick*.5+edge,d));
 }else{
  vec4 c=texture(pic,uv);
  vec3 rgb=(c.rgb*grade.x-.5)*grade.y+.5;
  rgb=mix(vec3(dot(rgb,vec3(.2126,.7152,.0722))),rgb,grade.z);
  pixel=vec4(rgb,c.a*opacity);
 }
}`

export function createSurface(canvas,doc,proxy,stats={}){
 let camera,attempted=false
 const token={}
 surfaces.set(canvas,token)
 const scale=proxy?Math.min(1,1280/Math.max(doc.width,doc.height)):1
 canvas.width=Math.round(doc.width*scale);canvas.height=Math.round(doc.height*scale)
 const gl=canvas.getContext('webgl2',{alpha:false,antialias:false,powerPreference:'high-performance',depth:false,stencil:false})
 if(!gl)throw Error('需要 WebGL 2')
 if(gl.drawingBufferWidth!==canvas.width||gl.drawingBufferHeight!==canvas.height)throw Error('设备不支持当前分辨率')
 const ext=gl.getExtension('WEBGL_debug_renderer_info')
 const renderer=gl.getParameter(ext?.UNMASKED_RENDERER_WEBGL||gl.RENDERER)
 if(/swiftshader|llvmpipe|software rasterizer|Microsoft Basic Render/i.test(renderer))throw Error('浏览器硬件加速不可用')
 const program=gl.createProgram()
 if(!program)throw Error('无法创建合成程序')
 function shader(type,code){
  const sh=gl.createShader(type)
  if(!sh)throw Error('无法创建合成着色器')
  try{
   gl.shaderSource(sh,code);gl.compileShader(sh)
   if(!gl.getShaderParameter(sh,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(sh))
   gl.attachShader(program,sh)
  }finally{gl.deleteShader(sh)}
 }
 try{
  shader(gl.VERTEX_SHADER,vs);shader(gl.FRAGMENT_SHADER,fs);gl.linkProgram(program)
  if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program))
 }catch(error){gl.deleteProgram(program);throw error}
 gl.useProgram(program)
 const locations={}
 for(const uniform of ['stage','box','angle','rect','opacity','grade','arc','tint','thick'])locations[uniform]=gl.getUniformLocation(program,uniform)
 const u=locations
 gl.viewport(0,0,canvas.width,canvas.height)
 gl.uniform2f(u.stage,doc.width,doc.height)
 gl.enable(gl.BLEND);gl.blendFuncSeparate(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA,gl.ONE,gl.ONE_MINUS_SRC_ALPHA)
 gl.clearColor(0,0,0,1)
 const textures=createTextures(gl,stats),pending=[]
 const texture=textures.bind
 const full=[0,0,1,1]
 function paint(box,uv=full,opacity=1,grade=null,stroke=0){
  gl.uniform4f(u.box,...box.slice(0,4));gl.uniform1f(u.angle,(box[4]||0)*Math.PI/180)
  gl.uniform4fv(u.rect,uv);gl.uniform1f(u.opacity,opacity)
  gl.uniform3f(u.grade,1+(grade?.brightness||0),grade?.contrast??1,grade?.saturation??1)
  gl.uniform1f(u.thick,stroke)
  gl.drawArrays(gl.TRIANGLE_STRIP,0,4)
 }
 // Always bind a complete texture, including on a ring-only frame.
 try{texture('blank',sheet(1,1).canvas)}catch(error){close();throw error}
 const videoKey='moving'
 const prepare=(item,source)=>{
  if(textures.has(item)||item.kind==='ring'||item.kind==='grade')return
  if(source){texture(item,source);return}
  const art=item.panel?card(item.panel):lettering(item,doc)
  // WebGL owns the uploaded copy now. Don't leave large backing canvases
  // around until a later JS garbage collection.
  try{texture(item,art)}finally{art.width=0}
 }
 // Warm the actual upload path once, without advancing the GPU fence
 // sequence or showing a frame before activation. Reuse by object identity.
 let primed=null
 function ensureNative(){
  if(!attempted){
   attempted=true
   try{camera=nativePass(gl,vs,doc)}
   catch(e){stats.nativeError=e.message}
   finally{gl.useProgram(program)}
  }
  return !!camera
 }
 function prime(main,frameFor){
  const image=main&&frameFor(main)
  if(!image)return false
  texture(videoKey,image)
  primed=image
  gl.flush()
  return true
 }
 const staged=new WeakMap()
 function stage(item,image){
  if(staged.get(item)===image)return false
  texture(item,image)
  staged.set(item,image)
  return true
 }
 function draw(n,main,layers,frameFor,hidden=false){
  if(gl.isContextLost())throw Error('GPU 上下文已重置')
  gl.clear(gl.COLOR_BUFFER_BIT)
  const grade=layers.find(i=>i.kind==='grade')
  let picture
  const moving=main&&frameFor(main)
  if(!moving)textures.release(videoKey)
  if(main){
   const {box,uv}=mainRect(main,doc.media[main.source],doc)
   picture=moving?texture(videoKey,primed===moving?undefined:moving):texture(main)
   if(!hidden)primed=null
   const src=sourceOf(moving)
   if(src){
    try{camera.draw(src.recipe,moving.timestamp,box,uv,grade)}
    finally{gl.activeTexture(gl.TEXTURE0);gl.useProgram(program)}
   }else paint(box,uv,1,grade)
  }else texture('blank')
  for(const i of layers){
   if(i.kind==='grade')continue
   if(i.kind==='ring'){
    const [a,b]=i.arcs?.[n-i.start]||[0,360]
    if(b<=a)continue
    const [x,y,w,h,angle]=activeBox(i,n),d=i.size+4
    gl.uniform4f(u.arc,a*Math.PI/180,(b-a)*Math.PI/180,w+d,h+d)
    gl.uniform3fv(u.tint,i.color.slice(1).match(/../g).map(x=>parseInt(x,16)/255))
    paint([x,y,w+d,h+d,angle],full,1,null,i.size)
   }else if(i.kind==='overlay'){
    const image=frameFor(i)
    if(image&&staged.get(i)===image)texture(i)
    else texture(i,image)
    if(image)staged.delete(i)
    paint(activeBox(i,n),full,overlayOpacity(i,n))
   }else{
    const t=texture(i)
    paint([i.x,i.y,t.width,t.height,0])
   }
  }
  if(hidden){gl.flush();return}
  const sync=gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE,0)
  if(!sync)throw Error('GPU 合成失败')
  pending.push({n,sync});gl.flush()
  textures.state.peakFences=Math.max(textures.state.peakFences,pending.length)
  return {width:picture?.width||0,height:picture?.height||0}
 }
 function poll(){
  let last=-1
  while(pending.length){
   const head=pending[0],state=gl.clientWaitSync(head.sync,0,0)
   if(state===gl.TIMEOUT_EXPIRED)break
   if(state===gl.WAIT_FAILED)throw Error('GPU 复核失败')
   gl.deleteSync(head.sync);last=head.n;pending.shift()
  }
  if(pending.length>12)throw Error('GPU 积压过多画面')
  return last
 }
 function close(){
  if(textures.state.closed)return
  camera?.close();textures.close()
  for(const x of pending)gl.deleteSync(x.sync)
  pending.length=0;gl.useProgram(null);gl.deleteProgram(program)
  // A rapid pause / resume reuses this DOM canvas. Never resize the new
  // owner's drawing buffer, nor blank the last frame before React hides it.
  requestAnimationFrame(()=>{
   if(surfaces.get(canvas)===token&&!canvas.classList.contains('ls-visible')){
    canvas.width=1;canvas.height=1
    surfaces.delete(canvas)
   }
  })
 }
 return {prepare,ensureNative,prime,stage,draw,poll,evict:textures.evict,close,renderer}
}
