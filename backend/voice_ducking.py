"""Optional measured voice-priority music ducking, with lookahead and release."""
import numpy as np
from scipy.ndimage import minimum_filter1d

def envelope(voice,music,sr=48000,margin_db=14):
    if voice.shape!=music.shape or voice.ndim!=2:raise ValueError('口播与配乐格式不一致')
    if not len(voice):return np.empty((0,1),dtype=np.float32)
    if not np.isfinite(voice).all() or not np.isfinite(music).all():raise ValueError('声音包含无效采样')
    # 200 ms analysis is less sensitive to individual pitch cycles than peaks.
    size=max(1,round(sr*.2));n=(len(voice)+size-1)//size
    levels=[]
    for x in (voice,music):
        powers=np.mean(np.square(x,dtype=np.float64),axis=1)
        energies=np.add.reduceat(powers,np.arange(0,len(x),size))
        lengths=np.minimum(size,len(x)-np.arange(n)*size)
        levels.append(np.sqrt(energies/lengths))
    v,m=levels;active=v>10**(-42/20)
    target=np.ones(n,dtype=np.float64)
    target[active]=np.minimum(1,v[active]*10**(-margin_db/20)/np.maximum(m[active],1e-9))
    # Look ahead by 400 ms and hold around quiet syllables; no boosting.
    target=minimum_filter1d(target,size=5,mode='nearest')
    smooth=np.empty(n);gain=target[0]
    for i,t in enumerate(target):
        tau=.04 if t<gain else .8
        gain=t+(gain-t)*np.exp(-.2/tau);smooth[i]=gain
    # Smooth sample-domain interpolation instead of stepped block gains.
    times=(np.arange(n)+.5)*size
    return np.interp(np.arange(len(voice)),times,smooth,left=smooth[0],right=smooth[-1]).astype(np.float32)[:,None]

