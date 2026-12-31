// The export archive stores non-interlaced, 8-bit, single-channel PNGs. Keep
// those samples as R8 throughout, without an RGBA canvas or a colour transform.
function invalid(){throw Error('主体 PNG 尺寸或编码不符')}
function paeth(a,b,c){
 if(a===c)return b
 if(b===c)return a
 const da=Math.abs(b-c),db=Math.abs(a-c),dc=Math.abs(a+b-2*c)
 return da<=db&&da<=dc?a:db<=dc?b:c
}
export async function grayPNG(bytes,w,h,reuse){
 if(!Number.isSafeInteger(w)||!Number.isSafeInteger(h)||w<=0||h<=0||
    w>8192||h>8192||w*h>4096*2160||bytes.byteLength<57||bytes.byteLength>16*1024*1024)invalid()
 const view=new DataView(bytes),at=p=>view.getUint32(p)
 if(at(0)!==0x89504e47||at(4)!==0x0d0a1a0a||at(8)!==13||at(12)!==0x49484452||
    at(16)!==w||at(20)!==h||at(24)!==0x08000000||view.getUint8(28))invalid()
 let p=33,ended=false
 const parts=[]
 while(p+12<=bytes.byteLength){
  const len=at(p),type=at(p+4),next=p+12+len
  if(next>bytes.byteLength||parts.length>4096)invalid()
  if(type===0x49444154)parts.push(new Uint8Array(bytes,p+8,len)) // IDAT
  else if(type===0x49454e44){ended=!len&&next===bytes.byteLength;break}
  else if(!(type&0x20000000))invalid()
  p=next
 }
 if(!ended||!parts.length)invalid()
 const reader=new Blob(parts).stream().pipeThrough(new DecompressionStream('deflate')).getReader()
 const raw=new Uint8Array((w+1)*h)
 let offset=0
 while(true){
  const {value,done}=await reader.read()
  if(done)break
  if(offset+value.length>raw.length){await reader.cancel();invalid()}
  raw.set(value,offset);offset+=value.length
 }
 if(offset!==raw.length)invalid()
 const out=reuse?.byteLength===w*h?reuse:new Uint8Array(w*h)
 for(let y=0,i=0;y<h;y++,i+=w){
  const t=i+y,filter=raw[t],start=t+1
  if(!filter||(!y&&filter===2)){out.set(raw.subarray(start,start+w),i);continue}
  let left=0
  if(filter===1||(!y&&filter===4)){
   for(let x=0;x<w;x++)out[i+x]=left=(raw[start+x]+left)&255
  }else if(filter===2){
   for(let x=0;x<w;x++)out[i+x]=raw[start+x]+out[i-w+x]
  }else if(filter===3){
   for(let x=0;x<w;x++)out[i+x]=left=(raw[start+x]+((left+(y?out[i-w+x]:0))>>1))&255
  }else if(filter===4){
   let corner=0
   for(let x=0;x<w;x++){
    const above=out[i-w+x]
    out[i+x]=left=(raw[start+x]+paeth(left,above,corner))&255
    corner=above
   }
  }else invalid()
 }
 return out
}
