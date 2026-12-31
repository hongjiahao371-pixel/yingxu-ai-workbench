import {grayPNG} from './native-matte-png.js'

self.onmessage=async ({data:{path,w,h,id,reuse}})=>{
 try{
  const url=new URL(path,self.location.origin)
  if(url.origin!==self.location.origin)throw Error('主体数据应来自本机工程')
  const res=await fetch(url,{redirect:'error',signal:AbortSignal.timeout(5000)})
  if(!res.ok||Number(res.headers.get('content-length'))>16*1024**2)throw Error('主体原始帧不可用')
  const bytes=await res.arrayBuffer(),pixels=await grayPNG(bytes,w,h,reuse)
  self.postMessage({id,pixels,bytes:bytes.byteLength},[pixels.buffer])
 }catch(e){self.postMessage({id,error:e.message||'无法解码主体帧'})}
}
