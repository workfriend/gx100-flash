import numpy as np
from PIL import Image
A=np.load('R0014797.npy');B=np.load('R1083201.npy')
def off(p,ax,win=None):
    q=p if ax==0 else p.T            # ax0: offsets per row
    d=q[1:-1]-(q[:-2]+q[2:])/2
    m=(q[1:-1]<np.percentile(q,60))&(np.minimum(np.minimum(q[1:-1],q[:-2]),q[2:])>0)
    if win: d=d[:,win];m=m[:,win]
    d=np.where(m,np.clip(d,-150,150),np.nan); return np.nanmean(d,1)
c=lambda a,b:np.corrcoef(np.nan_to_num(a),np.nan_to_num(b))[0,1]
P={'R':(0,0),'G1':(0,1),'G2':(1,0),'B':(1,1)}
for ax,nm in((0,'rows'),(1,'cols')):
    print('##',nm)
    for k,(y,x) in P.items():
        a=A[y::2,x::2];b=B[y::2,x::2]; n=(a.shape[1] if ax==0 else a.shape[0])
        h1=slice(0,n//2);h2=slice(n//2,n)
        print(f' {k}: same photo, half vs half: 400 {c(off(a,ax,h1),off(a,ax,h2)):.2f}  800 {c(off(b,ax,h1),off(b,ax,h2)):.2f} | between photos {c(off(a,ax),off(b,ax)):.2f} | sd 400 {np.nanstd(off(a,ax)):.2f} 800 {np.nanstd(off(b,ax)):.2f}')
    print('  between colour planes (800): G1-R',round(c(off(B[0::2,1::2],ax),off(B[0::2,0::2],ax)),2),'G2-B',round(c(off(B[1::2,0::2],ax),off(B[1::2,1::2],ax)),2),'G1-G2',round(c(off(B[0::2,1::2],ax),off(B[1::2,0::2],ax)),2))
# periodic peaks averaged over many tiles, full-res per plane
def spec(p):
    N=256;w=np.outer(np.hanning(N),np.hanning(N));S=0;k=0
    d=p-(np.roll(p,1,0)+np.roll(p,-1,0)+np.roll(p,1,1)+np.roll(p,-1,1))/4
    for y in range(0,p.shape[0]-N,N):
        for x in range(0,p.shape[1]-N,N):
            t=p[y:y+N,x:x+N]
            if np.median(t)<np.percentile(p,70) : S=S+np.abs(np.fft.fft2(np.clip(d[y:y+N,x:x+N],-150,150)*w))**2;k+=1
    return np.fft.fftshift(S/k),k
for n,r in(('400',A),('800',B)):
  for kk,(y,x) in P.items():
    S,k=spec(r[y::2,x::2]); 
    from numpy.lib.stride_tricks import sliding_window_view as sw
    pad=np.pad(S,6,'wrap'); bg=np.median(sw(pad,(13,13)).reshape(256,256,-1),-1); R=S/bg
    R[118:139,118:139]=0
    ix=np.argsort(R.ravel())[::-1][:8]; print(n,kk,'tiles',k,[(round(float(R.flat[i]),1),int(i//256-128),int(i%256-128)) for i in ix], 'share of noise power in peaks>3x: %.1f%%'%(100*(S-bg)[R>3].sum()/S.sum()))
# contrast-stretched dark crops at 1:1 (G1+G2 avg), pick darkest-smooth 400x600 tile
for n,r in(('400',A),('800',B)):
    g=(r[0::2,1::2]+r[1::2,0::2])/2; best=None
    for y in range(0,g.shape[0]-400,100):
        for x in range(0,g.shape[1]-600,100):
            t=g[y:y+400,x:x+600]; m=t.mean()
            if 25<m<250:
                bl=t[:400,:600].reshape(10,40,15,40).mean((1,3)); s=bl.std()/np.sqrt(m)
                if best is None or s<best[0]: best=(s,y,x,m)
    s,y,x,m=best; print(n,'tile',y,x,'mean',m); t=g[y:y+400,x:x+600]
    Image.fromarray(np.clip((t-t.mean())/(4*t.std())*127+128,0,255).astype(np.uint8)).resize((1200,800),0).save(f'crop{n}.png')
