import numpy as np
from PIL import Image
import os; D=os.path.join(os.path.dirname(os.path.abspath(__file__)),'../../gx1 raw jpeg/')  # your own GX100 DNGs, not in the repo
J=np.asarray(Image.open(D+'R1083201.JPG').convert('L')).astype(float)
# darkest smooth 330x330 windows, 1:1 -> 2x, shadows lifted
best=[]
for y in range(0,J.shape[0]-330,110):
    for x in range(0,J.shape[1]-330,110):
        t=J[y:y+330,x:x+330]
        if 8<t.mean()<90: best.append((t.reshape(11,30,11,30).mean((1,3)).std(),y,x))
best.sort(); print(best[:4])
o=[]
for s,y,x in (best[0],best[3],best[8]):
    t=J[y:y+330,x:x+330]; o.append(np.clip((t-t.mean())/(3.5*t.std())*127+128,0,255))
Image.fromarray(np.hstack(o).astype(np.uint8)).resize((1980,660),0).save('jpgdark.png')
# directional correlation of noise, raw vs jpeg
r=np.load('R1083201.npy')
def dc(t,name):
    t=t-np.median(t); F=np.abs(np.fft.fft2(t*np.outer(np.hanning(t.shape[0]),np.hanning(t.shape[1]))))**2
    ac=np.fft.ifft2(np.where(np.hypot(np.fft.fftfreq(t.shape[0])[:,None],np.fft.fftfreq(t.shape[1])[None])<.03,0,F)).real; ac/=ac[0,0]
    print(name,'along row lag1-6',ac[0,1:7].round(3),'| down column',ac[1:7,0].round(3))
for s,y,x in best[:3]:
    dc(J[y:y+330,x:x+330],'JPEG'); yy,xx=(y+4)//2,(x+4)//2
    dc(np.clip(r[0::2,1::2][yy:yy+165,xx:xx+165],0,600),'RAW G1')
