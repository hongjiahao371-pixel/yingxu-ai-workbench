// A decoder owns exactly one timeline source. Keep the compressed I/O window
// separate from the much smaller decoded picture queue. No full-file copies.
import {rangeReader} from './play-ranges.js'
import {firstKey} from './play-key.js'
let decoder,pack,reader,chunk,index,last,high=0,end,flushed=false,feeding=false,failed=false
const meta={readBytes:0,requests:0,maxRequest:0,maxWindow:0}
function report(){self.postMessage({meta})}
function fail(error){
 if(failed)return
 failed=true
 self.postMessage({error:error.message||'辅助解码失败'})
}
async function send(){
 if(!decoder||flushed||feeding||failed)return
 feeding=true
 try{
  while(index<high){
   if(!chunk||index>=chunk.until){
    chunk=null
    chunk=await reader.window(pack.samples,index,end)
   }
   const {type,start,end:stop}=pack.samples[index]
   decoder.decode(new EncodedVideoChunk({type,timestamp:index,data:new Uint8Array(chunk.data,start-chunk.start,stop-start)}))
   index++
  }
  if(index===end){
   flushed=true
   chunk=null
   await decoder.flush()
   if(last!==end-1)throw Error('解码尾帧不完整')
   report()
   decoder.close()
  }
 }catch(error){fail(error)}
 finally{feeding=false}
}
async function open(info){
 const start=performance.now()
 end=info.end
 reader=rangeReader(info.url,meta,report)
 pack=await reader.open(info.frames)
 meta.loadMs=performance.now()-start
 report()
 if(info.first<0||info.first>=end||end>pack.samples.length)throw Error('媒体帧范围异常')
 index=firstKey(pack.samples,info.first)
 decoder=new VideoDecoder({
  output(frame){
   if(last!=null&&frame.timestamp!==last+1){frame.close();fail(Error('媒体解码顺序异常'));return}
   last=frame.timestamp
   self.postMessage({frame},[frame])
  },
  error:fail
 })
 const {codec,description}=pack
 decoder.configure({codec,description,optimizeForLatency:true,hardwareAcceleration:'prefer-hardware'})
 send()
}
self.onmessage=({data})=>{
 if(data.url){open(data).catch(fail);return}
 if(!Number.isInteger(data.high)||data.high<high||data.high>end){fail(Error('预览队列边界无效'));return}
 high=data.high;send()
}
