import {gradeFunctions} from './color-shared.js'
// SDR display-referred GPU preview. The render path evaluates all operations in
// highp float, applies the contrast shoulder once, then grades each local mask.
// The final display surface is browser-managed, not a proof of monitor bit depth.
import {regionAt} from './color-utils.js'

const SIZE=2048, slots=12, rows=slots+1
const rgb=[.2126,.7152,.0722], zero=[0,0,0]
const clip=x=>Math.min(1,Math.max(0,x))

export function buildTable(c) {
 const gain=2**((c.exposure||0)/2.2),contrast=2**((c.contrast||0)/105)
 const y=[0,...(c.curve||zero).map((v,i)=>(i+1)*.25+v*.0012),1]
 const dy=y.slice(1).map((v,i)=>v-y[i])
 const slopes=[dy[0],...dy.slice(1).map((v,i)=>2*v*dy[i]/(v+dy[i])),dy[3]]
 const temp=(c.temp||0)*.00175,tint=(c.tint||0)*.0015
 const wb=[temp+tint,-tint,tint-temp]
 const mean=wb.reduce((s,v,i)=>s+v*rgb[i],0),mult=wb.map(v=>Math.exp(v-mean))
 const out=new Float32Array(SIZE*4),last=[0,0,0]
 for(let i=0;i<SIZE;i++){
  let x=i/(SIZE-1)*gain
  if(gain>1&&x>.65)x=.65+(x-.65)/(1+(x-.65)*(1/.35-1/(gain-.65)))
  x=clip((x-.45)*contrast+.45)
  const j=Math.min(3,Math.floor(x*4)),t=x*4-j
  x=y[j]+t*t*(3-2*t)*dy[j]+t*(1-t)*((1-t)*slopes[j]-t*slopes[j+1])
  const a=1-x
  const val=x+.0156*((c.shadows||0)*x*a**3+(c.highlights||0)*x**3*a)
             +.00145*((c.blacks||0)*a**4+(c.whites||0)*x**4)
  for(let k=0;k<3;k++){
   const v=val*mult[k]+.00135*((c.lift||zero)[k]*a*a+(c.mid||zero)[k]*4*x*a+(c.gain||zero)[k]*x*x)
   out[4*i+k]=last[k]=Math.max(last[k],clip(v))
  }
  out[4*i+3]=1
 }
 return out
}

const vertex = '#version 300 es\n'+
'out vec2 uv;\n'+
'void main(){vec2 a=vec2(float((gl_VertexID<<1)&2),float(gl_VertexID&2));'+
'uv=vec2(a.x,1.0-a.y);gl_Position=vec4(a*2.0-1.0,0.,1.);}'
const fragment = '#version 300 es\n'+
'#define LAYERS '+slots+'\n#define LUT '+SIZE+'.0\n#define ROWS '+rows+'.0\n'+
String.raw`
precision highp float;
precision highp sampler2D;
in vec2 uv;
out vec4 outputColor;
uniform sampler2D source,curves,alpha0,alpha1,alpha2;
vec3 sourceAt(vec2 p){return texture(source,p).rgb;}
`+gradeFunctions+String.raw`
void main(){
 vec3 original=texture(source,uv).rgb;
 if(mode==1||(mode==2&&uv.x<wipe)){outputColor=vec4(original,1.);return;}
 if(mode==3){outputColor=vec4(vec3(skin()),1.);return;}
 if(mode==4&&subjectIndex>=0&&subjectIndex<countLocal){outputColor=vec4(vec3(rawAlpha(subjectIndex)),1.);return;}
 vec3 current=grade(original,0,primarySat);
 for(int j=0;j<LAYERS;j++){
  if(j>=countLocal)break;
  float a=local[j].x;
  if(a<=0.)continue;
  a*=maskAlpha(j);
  if(a>0.)current=mix(current,grade(current,j+1,local[j].z),a);
 }
 if(protection>0.){
  vec3 fixedColor=clamp(original+dot(current-original,Y),0.,1.);
  current=mix(current,fixedColor,protection*skin());
 }
 outputColor=vec4(current,1.);
}
`

export function shaderGrade(canvas){
 const gl=canvas.getContext('webgl2',{powerPreference:'high-performance',alpha:false,depth:false,stencil:false,antialias:false,failIfMajorPerformanceCaveat:true})
 if(!gl)throw Error('未检测到硬件 WebGL 2')
 const info=gl.getExtension('WEBGL_debug_renderer_info')
 const renderer=info?gl.getParameter(info.UNMASKED_RENDERER_WEBGL):gl.getParameter(gl.RENDERER)
 if(/SwiftShader|llvmpipe|Software Raster|Basic Render/i.test(renderer))throw Error('浏览器正在使用软件渲染，请开启硬件加速')
 if(!gl.getExtension('OES_texture_float_linear'))throw Error('显示设备缺少浮点插值支持')
 const program=gl.createProgram()
 for(const [type,src] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]){
  const shader=gl.createShader(type)
  gl.shaderSource(shader,src);gl.compileShader(shader)
  if(!gl.getShaderParameter(shader,gl.COMPILE_STATUS))throw Error('WebGL 编译失败 '+gl.getShaderInfoLog(shader))
  gl.attachShader(program,shader);gl.deleteShader(shader)
 }
 gl.linkProgram(program);gl.useProgram(program)
 if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error('WebGL 链接失败 '+gl.getProgramInfoLog(program))
 const loc={},u=name=>loc[name]??(loc[name]=gl.getUniformLocation(program,name))
 const textures=[]
 function use(i){
  gl.activeTexture(gl.TEXTURE0+i)
  gl.bindTexture(gl.TEXTURE_2D,textures[i])
 }
 gl.pixelStorei(gl.UNPACK_ALIGNMENT,1)
 gl.disable(gl.DITHER)
 for(const [i,name] of ['source','curves','alpha0','alpha1','alpha2'].entries()){
  textures.push(gl.createTexture());use(i)
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR)
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR)
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE)
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE)
  gl.uniform1i(u(name),i)
  if(i===1)gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA32F,SIZE,rows,0,gl.RGBA,gl.FLOAT,null)
  if(i>1)gl.texImage2D(gl.TEXTURE_2D,0,gl.R8,1,1,0,gl.RED,gl.UNSIGNED_BYTE,new Uint8Array(1))
 }
 const {width,height}=canvas
 gl.uniform2f(u('dims'),width,height)
 const fbo=gl.createFramebuffer(),tex=gl.createTexture(),w=384,h=216
 gl.bindFramebuffer(gl.FRAMEBUFFER,fbo)
 gl.bindTexture(gl.TEXTURE_2D,tex)
 gl.texStorage2D(gl.TEXTURE_2D,1,gl.RGBA8,w,h)
 gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0,gl.TEXTURE_2D,tex,0)
 if(gl.checkFramebufferStatus(gl.FRAMEBUFFER)!==gl.FRAMEBUFFER_COMPLETE)throw Error('GPU 采样缓冲区不可用')
 gl.bindFramebuffer(gl.FRAMEBUFFER,null)
 use(4)
 const geometry=new Float32Array(96),blurShape=new Float32Array(96),local=new Float32Array(48)
 const oldTables=[],previousAlpha=[]
 function position(m,j,n){
  const at=regionAt(m,n),rad=at.angle*Math.PI/180
  geometry.set([at.cx,at.cy,at.rx,at.ry],4*j)
  blurShape.set([Math.cos(rad),Math.sin(rad),at.feather/100,at.shape==='rect'?1:0],4*j)
  return at.opacity??100
 }
 function table(m,j){
  const key=[m.exposure,m.temp,m.tint,m.shadows,m.highlights,m.blacks,m.whites,m.contrast,m.curve,m.lift,m.mid,m.gain].join('|')
  if(oldTables[j]===key)return
  use(1)
  gl.texSubImage2D(gl.TEXTURE_2D,0,0,j,SIZE,1,gl.RGBA,gl.FLOAT,buildTable(m))
  oldTables[j]=key
 }
 function render(video,n,cfg,planes,mode,wipe,subjectIndex,scope=false){
  const masks=cfg.masks||[],skin=cfg.skinRegions||[]
  if(video){
   use(0)
   gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,video)
  }
  table(cfg,0)
  let matte=0
  masks.forEach((m,i)=>{
   table(m,i+1)
   const opacity=position(m,i,n)
   let active=m.enabled!==false
   if(m.subject){
    const {width,height,images}=planes.get(m.subject.url)
    const frame=images[n-m.subject.offset]
    if(!frame)active=false
    if(frame!==previousAlpha[matte]){
     use(matte+2)
     if(frame)gl.texImage2D(gl.TEXTURE_2D,0,gl.R8,width,height,0,gl.RED,gl.UNSIGNED_BYTE,frame)
     else gl.texImage2D(gl.TEXTURE_2D,0,gl.R8,1,1,0,gl.RED,gl.UNSIGNED_BYTE,new Uint8Array(1))
     previousAlpha[matte]=frame
    }
   }
   local.set([active?opacity/100:0,m.invert?1:0,(m.sat||0)/100,m.subject?matte++:-1],i*4)
  })
  skin.forEach((m,i)=>position(m,i+slots,n))
  gl.uniform4fv(u('geometry[0]'),geometry)
  gl.uniform4fv(u('blurShape[0]'),blurShape)
  gl.uniform4fv(u('local[0]'),local)
  gl.uniform1i(u('countLocal'),masks.length)
  gl.uniform1i(u('countSkin'),skin.length)
  gl.uniform1f(u('primarySat'),(cfg.sat||0)/100)
  gl.uniform1f(u('protection'),(cfg.skin||0)/100)
  gl.uniform1f(u('wipe'),wipe/100)
  gl.uniform1i(u('subjectIndex'),subjectIndex)
  gl.uniform1i(u('mode'),({before:1,wipe:2,matte:3,subject:4})[mode]||0)
  gl.viewport(0,0,width,height)
  gl.drawArrays(gl.TRIANGLES,0,3)
  if(scope){
   // Read only an auxiliary small framebuffer. Never copy the 4K surface
   // to the CPU for metering, nor capture the ungraded half of a wipe.
   gl.bindFramebuffer(gl.FRAMEBUFFER,fbo)
   gl.viewport(0,0,w,h);gl.uniform1i(u('mode'),0)
   gl.drawArrays(gl.TRIANGLES,0,3)
   const pixels=new Uint8Array(w*h*4)
   gl.readPixels(0,0,w,h,gl.RGBA,gl.UNSIGNED_BYTE,pixels)
   gl.bindFramebuffer(gl.FRAMEBUFFER,null)
   return {pixels,w,h}
  }
 }
 function dispose(){
  for(const t of [...textures,tex])gl.deleteTexture(t)
  gl.deleteFramebuffer(fbo);gl.deleteProgram(program)
 }
 return {render,dispose,renderer}
}
