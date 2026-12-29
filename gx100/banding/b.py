import numpy as np, sys
from PIL import Image
import os; D=os.path.join(os.path.dirname(os.path.abspath(__file__)),'../../gx1 raw jpeg/')  # your own GX100 DNGs, not in the repo
def load(n):
    d=np.fromfile(D+n,np.uint8,count=13380960,offset=98304).reshape(2440,-1).astype(np.uint16)
    a=d[:,0::3];b=d[:,1::3];c=d[:,2::3]
    o=np.empty((2440,3656),np.uint16); o[:,0::2]=a<<4|b>>4; o[:,1::2]=(b&15)<<8|c
    return o.astype(np.float32)
def med(x,ax): return np.median(x,axis=ax)
for n in('R0014797.dng','R1083201.dng'):
    r=load(n); print('=====',n,'min/med/max',r.min(),np.median(r),r.max(),'unique vals',len(np.unique(r)))
    print(' percentiles',np.percentile(r,[0.1,1,5,25,50,75,95]).round(0), 'gaps(lsb use)',[round(float((r%k==0).mean()),3) for k in(2,4,8)])
    for nm,(y,x) in dict(R=(0,0),G1=(0,1),G2=(1,0),B=(1,1)).items():
        p=r[y::2,x::2]
        # high-pass: subtract local 2D neighbourhood along perpendicular axis
        dv=p[1:-1]-(p[:-2]+p[2:])/2     # row-to-row residual
        dh=p[:,1:-1]-(p[:,:-2]+p[:,2:])/2
        dark=p<np.percentile(p,40)
        mv=np.where(dark[1:-1],np.clip(dv,-200,200),np.nan); mh=np.where(dark[:,1:-1],np.clip(dh,-200,200),np.nan)
        rowoff=np.nanmedian(mv,1); coloff=np.nanmedian(mh,0)
        px=1.4826*np.nanmedian(np.abs(mv-np.nanmedian(mv)))/np.sqrt(1.5)
        nr=np.sum(~np.isnan(mv),1).mean(); nc=np.sum(~np.isnan(mh),0).mean()
        exp=lambda k:1.2533*px*np.sqrt(1.5)/np.sqrt(k)
        print(f' {nm} dark med {np.median(p[dark]):.0f} pixel noise {px:.1f} | row-offset sd {np.nanstd(rowoff):.2f} (random expect {exp(nr):.2f}) | col-offset sd {np.nanstd(coloff):.2f} (expect {exp(nc):.2f})')
    # segment-wise row lines: corr length of horizontal streaks: autocorr of dv along x vs y
    p=r[0::2,1::2]; d=p-(np.roll(p,1,0)+np.roll(p,-1,0)+np.roll(p,1,1)+np.roll(p,-1,1))/4
    d=np.where(p<np.percentile(p,40),np.clip(d,-150,150),0)
    F=np.abs(np.fft.fft2(d[:1024,:1024]*np.outer(np.hanning(1024),np.hanning(1024))))**2
    ps=np.fft.fftshift(F); bg=np.median(ps)
    pk=np.argwhere(ps>bg*60); 
    s=sorted([(float(ps[y,x]/bg),int(y-512),int(x-512)) for y,x in pk],reverse=True)[:14]; print(' FFT peaks (ratio, fy, fx per 1024 of G1 plane)',[(round(a),b,c) for a,b,c in s])
    print(' power along fy axis(fx=0)/bg %.1f  along fx axis(fy=0)/bg %.1f'%(np.median(ps[100:400,512])/bg,np.median(ps[512,100:400])/bg))
    # G1/G2 imbalance
    g=(r[0::2,1::2]-r[1::2,0::2]); print(' G1-G2 median',np.median(g))
    np.save(n[:-4],r)
    v=np.clip((r/ np.percentile(r,97)),0,1)**.45*255; q=(v[0::2,1::2]+v[1::2,0::2])/2
    Image.fromarray(q.astype(np.uint8)).resize((1200,800),Image.LANCZOS).save(n[:-4]+'_g.png')
