import re,pickle,sys
exec(open(__import__('os').path.join(__import__('os').path.dirname(__file__),'show.py')).read().split("if __name__")[0])
A=[a for a,t in L]; T=dict(L)
import bisect
# function starts: instruction after 'jmp lr' that is a known call target
ents=sorted(k for k in refs if k in T)
targets=set()
reg={}
callsites=[]
for a,t in L:
    x=re.search(r'seth (\w+),#(0x[0-9a-f]+)',t)
    if x: reg[x[1]]=int(x[2],16)<<16
    x=re.search(r'or3 (\w+),(\w+),#(0x[0-9a-f]+)',t)
    if x and x[2] in reg: reg[x[1]]=reg[x[2]]|int(x[3],16)
    x=re.search(r'jl (\w+)',t)
    if x and x[1] in reg: targets.add(reg[x[1]]); callsites.append((a,reg[x[1]]))
starts=sorted(targets)
def fs(a): 
    i=bisect.bisect_right(starts,a)-1; return starts[i]
pickle.dump((starts,callsites),open(f'dis/{m}.fn.pkl','wb'))
callers={}; callees={}
for a,t in callsites: callers.setdefault(t,[]).append(a); callees.setdefault(fs(a),[]).append(t)
def up(f,d,ind=0,seen=set()):
    if d<0: return
    for a in callers.get(f,[])[:10]:
        g=fs(a); print('  '*ind+f'{f:08x} <- {g:08x} @{a:08x}')
        if g not in seen: up(g,d-1,ind+1,seen|{g})
    if not callers.get(f): print('  '*ind+f'{f:08x} no direct callers; refs',[hex(x) for x in refs.get(f,[])])
print('## raw save'); up(fs(0x1821b1bc),3)
print('## JPEG/file write senders'); 
for a in (0x1821aae4,0x18206760,0x1820e8e4,0x1820ed1c,0x18203954,0x181ef264): print(hex(a),'in',hex(fs(a))); up(fs(a),2,1)
print('## speed test'); up(0x18298590,3)
