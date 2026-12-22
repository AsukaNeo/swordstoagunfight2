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
NATIVE={'Level','Model','Polys','TerrainInfo','TerrainSector','StaticMesh','StaticMeshInstance','Texture','Package','LevelSummary','Shader','FinalBlend','Combiner','TexPanner','TexRotator','TexScaler','TexOscillator','ConstantColor','Sound','VertMesh','Mesh','Palette','Font','FluidSurfaceInfo','MaterialSwitch','TexEnvMap','TexCoordSource','Cubemap'}
node_of={}      # class -> state frame node, learned from placements
def frame_node(p):
    try: return R(d,p).ci()
    except IndexError: return None
def tag_of(pr):
    for nm,ty,st,val,*_ in pr:
        if nm=='Tag' and ty=='Name':
            try: return names[R(val,0).ci()]
            except IndexError: return None
    return None
def exact_at(p):
    """Props-only exports whose block fits exactly at p, best class first.
    Same-size blocks of different classes are told apart by the actor's Tag
    (its class name unless a mapper changed it) and its state frame node,
    which points into the class's own script."""
    out=[]
    for stack in (True,False):
        pr,end=frame_props(p,stack)
        if pr is None or end is None or len(pr)<1: continue
        tag=tag_of(pr); node=frame_node(p) if stack else None
        has_loc=any(t[0]=='Location' for t in pr)
        if not plausible(pr): continue
        for i in by_size.get(end-p,()):
            e=remaining[i]
            if bool(e['flags']&0x02000000)!=stack or e['c'] in NATIVE: continue
            if tag and tag in classes and tag!=e['c']: continue      # Tag names another class
            if not has_loc and not e['c'].startswith(NOLOC): continue  # an actor always saves Location
            score=(tag==e['c'])*2+(stack and node_of.get(e['c'])==node)
            out.append((score,e))
    out.sort(key=lambda t:-t[0])
    return [e for _,e in out]
classes=set(e['c'] for e in exps)
TYPE_NAMES={'Vector','Rotator','Plane','Color','Coords','PointRegion','None','Box','Sphere','Matrix','Guid','Quat'}
def plausible(pr):
    """A real property list: no type names as property names, and a name
    repeats only as an array element."""
    seen=set()
    for t in pr:
        if t[0] in TYPE_NAMES: return False
        if t[1] in ('FixedArray','Map',7,'String'): return False     # never saved as tags
        if t[0] in ('Location','Rotation') and (t[1] not in ('Struct','Vector','Rotator') or len(t[3])!=12): return False
        if len(t)==4:
            if t[0] in seen: return False
            seen.add(t[0])
    return True
NOLOC=('Action','SubAction','Mat','Scene','LevelSummary','ReachSpec','LevelInfo')
def place(e,p,log):
    log.append((p,e)); del remaining[e['i']]; by_size[e['size']].discard(e['i'])
    if e['flags']&0x02000000 and e['c'] not in NATIVE:
        node_of.setdefault(e['c'],frame_node(p))
# object data runs from the end of the first table group to the end, with
# more package tables (script packages loaded later) in between: skip those
TAG=b'\xc1\x83\x2a\x9e'
def table_runs():
    runs=[]; o=d.find(TAG)
    while o>=0:
        t=tables(d,o); start=o
        while d[t['end']:t['end']+4]==TAG: t=tables(d,t['end'])
        runs.append((start,t['end'])); o=d.find(TAG,t['end'])
    return runs
RUNS=table_runs()
log=[]; p=RUNS[0][1]; gaps=[]; end_data=len(d)
import time; t0=time.time()
while p<end_data:
    skip=[b for a,b in RUNS if a<=p<b]
    if skip: p=skip[0]; continue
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
    while q<end_data and not exact_at(q) and not any(a==q for a,_ in RUNS): q+=1
    gaps.append((p,q-p)); p=q
    if time.time()-t0>2400: print('time'); break
placed=len(log); total=sum(1 for e in exps if e['size']>0)
print('placed',placed,'of',total,'bytes',sum(e['size'] for _,e in log),'gaps',len(gaps),'gap bytes',sum(g for _,g in gaps), 'stopped at',hex(p))
from collections import Counter
print('unplaced classes',Counter(e['c'] for e in remaining.values()).most_common(15))
import pickle; pickle.dump((log,gaps),open(sys.argv[2] if len(sys.argv)>2 else 'linwalk.pkl','wb'))
