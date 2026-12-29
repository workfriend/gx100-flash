import numpy as np
from PIL import Image
from numpy.lib.stride_tricks import sliding_window_view as sw
N=256; w=np.sqrt(np.outer(np.hanning(N+1)[:-1],np.hanning(N+1)[:-1]))
def planes(r): return {k:r[y::2,x::2] for k,(y,x) in {'R':(0,0),'G1':(0,1),'G2':(1,0),'B':(1,1)}.items()}
def med(S): return np.median(sw(np.pad(S,6,'wrap'),(13,13)).reshape(N,N,-1),-1)
for n,f in(('400','R0014797'),('800','R1083201')):
    r=np.load(f+'.npy'); P=planes(r); out={}; 
    # peak map from all planes, darkish tiles
    S=0
    for p in P.values():
        hi=np.percentile(p,70)
        for y in range(0,p.shape[0]-N,N//2):
            for x in range(0,p.shape[1]-N,N//2):
                t=p[y:y+N,x:x+N]
                if np.median(t)<hi:
                    t=np.minimum(t,np.median(t)+200); S=S+np.abs(np.fft.fft2((t-t.mean())*w*w))**2
    R=S/np.fft.ifftshift(med(np.fft.fftshift(S)))
    fy=np.minimum(np.arange(N),N-np.arange(N))[:,None];fx=fy.T
    M=(R>5)&(np.hypot(fy,fx)>14)&(fy>1)&(fx>1)   # keep off the axes, where scene edges live
    print(n,'notched bins',int(M.sum()),'of',N*N)
    # presence per tile: strongest pair
    Rm=np.where((np.hypot(fy,fx)>14)&(fy>1)&(fx>1),R,0); k=np.unravel_index(Rm.argmax(),R.shape); print(' strongest',k,'ratio',round(float(R[k]),1),'period in full-res px: x %.1f y %.1f'%(2*N/min(k[1],N-k[1]),2*N/min(k[0],N-k[0])))
    g=P['G1']; hit=tot=0
    for y in range(0,g.shape[0]-N,N):
        for x in range(0,g.shape[1]-N,N):
            t=np.minimum(g[y:y+N,x:x+N],np.median(g[y:y+N,x:x+N])+200); F=np.abs(np.fft.fft2((t-t.mean())*w*w))**2
            b=np.median(F[(np.arange(-6,7)+k[0])%N][:,(np.arange(-6,7)+k[1])%N]); tot+=1; hit+=F[k]>8*b
    print(' tiles across whole frame showing it: %d/%d (chance alone ~%.1f)'%(hit,tot,tot*2**-8))
    G=1/(1+np.where(M,R,0)) # wiener-ish
    G=np.where(M,1/np.sqrt(np.maximum(R,1)),1)
    for kk,p in P.items():
        H,W=p.shape;pp=np.pad(p,N,'reflect');o=np.zeros_like(pp);ws=np.zeros_like(pp)
        for y in range(0,pp.shape[0]-N+1,N//2):
            for x in range(0,pp.shape[1]-N+1,N//2):
                t=pp[y:y+N,x:x+N]; o[y:y+N,x:x+N]+=np.fft.ifft2(np.fft.fft2(t*w)*G).real*w; ws[y:y+N,x:x+N]+=w*w
        out[kk]=(o/np.maximum(ws,1e-6))[N:N+H,N:N+W]
    g=(P['G1']+P['G2'])/2;q=(out['G1']+out['G2'])/2; print(' removed amplitude rms (DN):',{a:round(float((P[a]-out[a]).std()),2) for a in P})
    y,x=(400,300) if n=='400' else (700,1200)
    a=g[y:y+330,x:x+330];b=q[y:y+330,x:x+330];d=a-b;m,s=a.mean(),a.std()
    f=lambda t,m,s:np.clip((t-m)/(3*s)*127+128,0,255)
    Image.fromarray(np.hstack([f(a,m,s),f(b,m,s),f(d,0,d.std()*1.2)]).astype(np.uint8)).resize((1980,660),0).save(f'fix{n}.png')
