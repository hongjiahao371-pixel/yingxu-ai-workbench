// These counters describe owned RGBA8 texels, not driver allocations. The
// decoder surfaces and the browser's own swap chain have separate lifetimes.
export function createTextures(gl,stats={}){
 const entries=new Map()
 const state=stats.textures={
  created:0,deleted:0,active:0,peakActive:0,definitions:0,handleReuses:0,
  liveBytes:0,peakBytes:0,peakFences:0,closed:false
 }
 const target=gl.TEXTURE_2D
 const maxSide=gl.getParameter(gl.MAX_TEXTURE_SIZE)
 function release(key){
  const entry=entries.get(key)
  if(!entry)return
  gl.deleteTexture(entry.tex)
  entries.delete(key)
  state.liveBytes-=entry.bytes
  state.deleted++;state.active=entries.size
 }
 function bind(key,image){
  if(state.closed)throw Error('合成画面已释放')
  let entry=entries.get(key)
  if(!entry&&!image)throw Error('画面图层未就绪')
  if(!image){
   gl.bindTexture(target,entry.tex)
   return entry
  }
  const width=image.displayWidth||image.width,height=image.displayHeight||image.height
  if(!(width>0&&height>0&&width<=maxSide&&height<=maxSide))throw Error('画面尺寸超出显卡纹理上限')
  if(!entry){
   const tex=gl.createTexture()
   if(!tex)throw Error('GPU 纹理分配失败')
   entry={tex,bytes:0}
   entries.set(key,entry)
   state.created++;state.active=entries.size
   state.peakActive=Math.max(state.peakActive,state.active)
   gl.bindTexture(target,tex)
   gl.texParameteri(target,gl.TEXTURE_MIN_FILTER,gl.LINEAR)
   gl.texParameteri(target,gl.TEXTURE_MAG_FILTER,gl.LINEAR)
   gl.texParameteri(target,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE)
   gl.texParameteri(target,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE)
  }else gl.bindTexture(target,entry.tex)
  // Reuse the texture object, but preserve the original browser conversion
  // path. Chrome's texSubImage2D(VideoFrame) can round a few RGB values
  // differently. The driver decides whether to reuse physical backing memory.
  gl.texImage2D(target,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,image)
  if(entry.width===width&&entry.height===height){
   state.handleReuses++
  }else{
   if(gl.getError()!==gl.NO_ERROR)throw Error('无法写入画面纹理')
   state.definitions++
   state.liveBytes-=entry.bytes
   entry.width=width;entry.height=height;entry.bytes=width*height*4
   state.liveBytes+=entry.bytes
   state.peakBytes=Math.max(state.peakBytes,state.liveBytes)
  }
  return entry
 }
 function evict(n){
  for(const key of entries.keys())if(key.end<=n)release(key)
 }
 function close(){
  if(state.closed)return
  gl.bindTexture(target,null)
  for(const key of entries.keys())release(key)
  state.closed=true
 }
 return {bind,evict,close,release,has:key=>entries.has(key),state}
}
