import {buildTable} from './color-gpu.js'
import {gradeFunctions} from './color-shared.js'
import {regionAt} from './color-utils.js'
import {matteFrame} from './native-matte.js'

// Only the main plane uses this program. Captions and graphics stay in the
// project coordinate system, after the camera transform and both grades.
const frag=`#version 300 es
#define LAYERS 12
#define LUT 2048.0
#define ROWS 13.0
precision highp float;
precision highp sampler2D;
uniform sampler2D source,baseTable,curves,alpha0,alpha1,alpha2,artwork;
uniform vec4 artBox;
uniform vec3 mapX,mapY,finalGrade;
uniform vec4 red,green,blue;
uniform vec2 target;
uniform bool secondary;
in vec2 uv;
out vec4 pixel;
vec3 sourceAt(vec2 pos){
 vec3 p=vec3(pos*target-.5,1.);
 vec2 xy=(vec2(dot(p,mapX),dot(p,mapY))+.5)/vec2(textureSize(source,0));
 vec3 a=(texture(source,xy).rgb*255.+.5)/256.;
 vec4 c=vec4(texture(baseTable,vec2(a.r,.5)).r,texture(baseTable,vec2(a.g,.5)).g,texture(baseTable,vec2(a.b,.5)).b,1.);
 vec2 r=pos*target-artBox.xy;
 if(artBox.z>0.&&all(greaterThanEqual(r,vec2(0.)))&&all(lessThan(r,artBox.zw))){
  vec4 ink=texture(artwork,clamp(r,vec2(.5),artBox.zw-.5)/vec2(textureSize(artwork,0)));
  c.rgb=ink.rgb+c.rgb*(1.-ink.a);
 }
 return clamp(vec3(dot(c,red),dot(c,green),dot(c,blue)),0.,1.);
}
`+gradeFunctions+`
void main(){
 vec3 original=sourceAt(uv);
 vec3 c=original;
 if(secondary){
  c=grade(original,0,primarySat);
  for(int j=0;j<LAYERS;j++){
   if(j>=countLocal)break;
   float a=local[j].x;
   if(a<=0.)continue;
   a*=local[j].w< -1.5?local[j].y:maskAlpha(j);
   if(a>0.)c=mix(c,grade(c,j+1,local[j].z),a);
  }
  if(protection>0.)c=mix(c,clamp(original+dot(c-original,Y),0.,1.),protection*skin());
 }
 c=(c*finalGrade.x-.5)*finalGrade.y+.5;
 pixel=vec4(mix(vec3(dot(c,Y)),c,finalGrade.z),1.);
}`
export function nativePass(gl,vertex,doc){
 if(!gl.getExtension('OES_texture_float_linear'))throw Error('原生合成需要浮点纹理插值')
 const program=gl.createProgram(),textures=[]
 function close(){for(const t of textures)if(t)gl.deleteTexture(t);gl.deleteProgram(program)}
 function compile(type,src){
  const sh=gl.createShader(type)
  try{
   gl.shaderSource(sh,src);gl.compileShader(sh)
   if(!gl.getShaderParameter(sh,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(sh))
   gl.attachShader(program,sh)
  }finally{gl.deleteShader(sh)}
 }
 const loc=new Map()
 const u=k=>{if(!loc.has(k))loc.set(k,gl.getUniformLocation(program,k));return loc.get(k)}
 const use=i=>{gl.activeTexture(gl.TEXTURE0+i);gl.bindTexture(gl.TEXTURE_2D,textures[i-1])}
 const planes=[]
 // Slots 3..5 are the three lossless R8 subject textures. Slot 6 is a
 // premultiplied, output-space RGBA crop, independent of camera transforms.
 function upload(i,w,h,data,key){
  const art=i===6,format=art?gl.RGBA:gl.RED
  let p=planes[i]
  if(p&&p.key===key)return false
  if(!p){
   textures[i-1]=gl.createTexture()
   if(!textures[i-1])throw Error('无法分配图层纹理')
   use(i)
   gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR)
   gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR)
   gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE)
   gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE)
   gl.uniform1i(u(art?'artwork':'alpha'+(i-3)),i)
   planes[i]=p={w:0,h:0}
  }else use(i)
  const resize=art?(p.w<w||p.h<h):(p.w!==w||p.h!==h)
  if(resize){
   p.w=art?Math.max(p.w,Math.ceil(w/128)*128):w
   p.h=art?Math.max(p.h,Math.ceil(h/128)*128):h
   gl.texImage2D(gl.TEXTURE_2D,0,art?gl.RGBA8:gl.R8,p.w,p.h,0,format,gl.UNSIGNED_BYTE,null)
  }
  if(!art&&w%4)gl.pixelStorei(gl.UNPACK_ALIGNMENT,1)
  try{gl.texSubImage2D(gl.TEXTURE_2D,0,0,0,w,h,format,gl.UNSIGNED_BYTE,data)}
  finally{if(!art&&w%4)gl.pixelStorei(gl.UNPACK_ALIGNMENT,4)}
  if(resize&&gl.getError()!==gl.NO_ERROR)throw Error('图层纹理尺寸或显存不足')
  p.key=key
  return true
 }
 try{
  compile(gl.VERTEX_SHADER,vertex);compile(gl.FRAGMENT_SHADER,frag);gl.linkProgram(program)
  if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program))
  gl.useProgram(program)
  for(const name of ['stage','target','dims'])gl.uniform2f(u(name),doc.width,doc.height)
  for(const i of [1,2]){
   textures.push(gl.createTexture());use(i)
   gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR)
   gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR)
   gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE)
   gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE)
   gl.uniform1i(u(i===1?'baseTable':'curves'),i)
   gl.texStorage2D(gl.TEXTURE_2D,1,i===1?gl.RGBA8:gl.RGBA32F,i===1?256:2048,i===1?1:13)
  }
 }catch(e){close();throw e}finally{gl.activeTexture(gl.TEXTURE0)}
 const geometry=new Float32Array(96),shape=new Float32Array(96),local=new Float32Array(48)
 function position(m,i,n){
  const p=regionAt(m,n),angle=p.angle*Math.PI/180
  geometry.set([p.cx,p.cy,p.rx,p.ry],4*i)
  shape.set([Math.cos(angle),Math.sin(angle),p.feather/100,p.shape==='rect'?1:0],4*i)
  return (p.opacity??100)/100
 }
 let previous
 function select(recipe){
  if(previous===recipe)return
  const c=recipe.color
  const buf=new Uint8Array(1024)
  for(let i=0;i<256;i++)buf.set([recipe.curves[0][i],recipe.curves[1][i],recipe.curves[2][i],255],4*i)
  use(1);gl.texSubImage2D(gl.TEXTURE_2D,0,0,0,256,1,gl.RGBA,gl.UNSIGNED_BYTE,buf)
  for(const [i,k]of ['red','green','blue'].entries())gl.uniform4fv(u(k),recipe.color_matrix[i])
  gl.uniform1i(u('secondary'),c?1:0)
  if(c){
   use(2)
   for(const [j,m]of [c,...c.masks||[]].entries())gl.texSubImage2D(gl.TEXTURE_2D,0,0,j,2048,1,gl.RGBA,gl.FLOAT,buildTable(m))
   gl.uniform1f(u('primarySat'),(c.sat||0)/100)
   gl.uniform1f(u('protection'),(c.skin||0)/100)
   gl.uniform1i(u('countLocal'),c.masks?.length||0)
   gl.uniform1i(u('countSkin'),c.skinRegions?.length||0)
  }
  gl.activeTexture(gl.TEXTURE0)
  previous=recipe
 }
 function draw(recipe,n,box,uv,grade){
  gl.useProgram(program)
  select(recipe)
  const a=recipe.matrices[n],c=recipe.color
  const matte=matteFrame(recipe,n)
  try{
   const art=recipe.art?.frame(n)
   if(recipe.art&&!art)throw Error('图示帧与原片未同步')
   if(art&&(art.w||art.h)){
    const {x,y,w,h,rgba}=art
    if(![x,y,w,h].every(Number.isInteger)||w<=0||h<=0||w>doc.width||h>doc.height||
       !(rgba instanceof Uint8Array)||rgba.length!==w*h*4)throw Error('图示纹理无效')
    upload(6,w,h,rgba,art.key||art)
    gl.uniform4f(u('artBox'),x,y,w,h)
   }else gl.uniform4f(u('artBox'),0,0,0,0)
   matte?.frames.forEach((f,j)=>{
    if(f&&upload(3+j,f.w,f.h,f.pixels,f.key))matte.stats.uploaded++
   })
  }finally{if(matte||recipe.art)gl.activeTexture(gl.TEXTURE0)}
  gl.uniform3f(u('mapX'),a[0],a[1],a[2])
  gl.uniform3f(u('mapY'),a[3],a[4],a[5])
  if(c){
   c.masks?.forEach((m,j)=>{
    const strength=position(m,j,n)
    local.set([m.enabled===false?0:strength,m.invert?1:0,(m.sat||0)/100,matte?.slots[j]??-1],j*4)
   })
   c.skinRegions?.forEach((m,j)=>position(m,j+12,n))
   gl.uniform4fv(u('geometry[0]'),geometry)
   gl.uniform4fv(u('blurShape[0]'),shape)
   gl.uniform4fv(u('local[0]'),local)
  }
  gl.uniform4fv(u('box'),box.slice(0,4));gl.uniform4fv(u('rect'),uv)
  gl.uniform3f(u('finalGrade'),1+(grade?.brightness||0),grade?.contrast??1,grade?.saturation??1)
  gl.drawArrays(gl.TRIANGLE_STRIP,0,4)
 }
 return {draw,close}
}
