import numpy as np
import subprocess as sp
def analyse(SONG,TOTAL):
 rate=12000;hop=400
 x=np.frombuffer(sp.check_output(['ffmpeg','-v','error','-i',str(SONG),'-map','0:a:0','-ac','1','-ar',str(rate),'-f','f32le','-']),'<f4')
 bands=[];edges=[2,5,9,15,24,40,65,105,175,290,490]
 for start in range(0,TOTAL,480):
  ids=(np.arange(start,min(TOTAL,start+480))*hop)[:,None]+np.arange(-512,512)
  spec=np.abs(np.fft.rfft(x[np.clip(ids,0,len(x)-1)]*np.hanning(1024)))
  bands.extend(np.stack([spec[:,a:b].mean(1) for a,b in zip(edges,edges[1:])],1))
 bands=np.log1p(bands);scaled=np.clip((bands-np.percentile(bands,5,0))/np.maximum(np.percentile(bands,97,0)-np.percentile(bands,5,0),.02),0,1)
 onsets=np.maximum(0,np.diff(bands,axis=0,prepend=bands[:1])).mean(1)
 return scaled,onsets
