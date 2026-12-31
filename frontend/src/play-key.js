export function firstKey(samples,n){
 let k=n
 while(k>=0&&samples[k]?.type!=='key')k--
 if(k<0||k>n||n>=samples.length)throw Error('缺少对应源帧')
 return k
}
