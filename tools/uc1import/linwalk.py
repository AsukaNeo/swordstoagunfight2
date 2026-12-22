import sys
from collections import defaultdict
from linstream import tables
from props119 import props
from upkg import R
d=open(sys.argv[1],'rb').read()
m=tables(d,0x205d); names=m['names']; exps=m['exps']
def cname(i):
    if i==0: return 'Class'
    if i<0: return m['imps'][-i-1][3]
    return exps[i-1]['name']
for i,e in enumerate(exps): e['i']=i+1; e['c']=cname(e['cls'])
def frame_props(p, stack):
    r=R(d,p)
    try:
        if stack:
            node=r.ci(); r.ci(); r.o+=12
            if node: r.ci()
    except IndexError: return None,None
    return props(d,r.o,names)
remaining={e['i']:e for e in exps if e['size']>0}
by_size=defaultdict(set)
for e in remaining.values(): by_size[e['size']].add(e['i'])
NATIVE={'Level','Model','Polys','TerrainInfo','TerrainSector','StaticMesh','StaticMeshInstance','Texture','ReachSpec','Package','LevelSummary','Shader','FinalBlend','Combiner','TexPanner','TexRotator','TexScaler','TexOscillator','ConstantColor','Sound','VertMesh','Mesh','Palette','Font','FluidSurfaceInfo','MaterialSwitch','TexEnvMap','TexCoordSource','Cubemap'}
def exact_at(p):
    """Props-only exports whose block fits exactly at p."""
    out=[]
    for stack in (True,False):
        pr,end=frame_props(p,stack)
        if pr is None or end is None or len(pr)<1: continue
        for i in by_size.get(end-p,()):
            e=remaining[i]
            if bool(e['flags']&0x02000000)==stack and e['c'] not in NATIVE: out.append(e)
    return out
def place(e,p,log):
    log.append((p,e)); del remaining[e['i']]; by_size[e['size']].discard(e['i'])
log=[]; p=0x93084; gaps=[]; end_data=0x502348
import time; t0=time.time()
while p<end_data:
    c=exact_at(p)
    if c:
        place(c[0],p,log); p+=c[0]['size']; continue
    # native objects: props parse fine, next position is an exact block
    found=None
    for stack in (True,False):
        pr,pe=frame_props(p,stack)
        if pr is None: continue
        for e in list(remaining.values()):
            if e['c'] in NATIVE and bool(e['flags']&0x02000000)==stack and pe-p<=e['size'] and p+e['size']<=len(d) and exact_at(p+e['size']):
                found=e; break
        if found: break
    if found: place(found,p,log); p+=found['size']; continue
    # foreign data: scan forward to the next exact block
    q=p+1
    while q<end_data and not exact_at(q): q+=1
    gaps.append((p,q-p)); p=q
    if time.time()-t0>500: print('time'); break
placed=len(log); total=sum(1 for e in exps if e['size']>0)
print('placed',placed,'of',total,'bytes',sum(e['size'] for _,e in log),'gaps',len(gaps),'gap bytes',sum(g for _,g in gaps), 'stopped at',hex(p))
from collections import Counter
print('unplaced classes',Counter(e['c'] for e in remaining.values()).most_common(15))
import pickle; pickle.dump((log,gaps),open(sys.argv[2] if len(sys.argv)>2 else 'linwalk.pkl','wb'))
