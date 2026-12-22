import struct
from upkg import R
SIZES={0:1,1:2,2:4,3:12,4:16}
TYPES={1:'Byte',2:'Int',3:'Bool',4:'Float',5:'Object',6:'Name',7:'String',8:'Class',9:'Array',10:'Struct',11:'Vector',12:'Rotator',13:'Str',14:'Map',15:'FixedArray'}
def props(d,o,names,limit=400):
  try:
    return _props(d,o,names,limit)
  except (IndexError,KeyError,struct.error):
    return None,o
def _props(d,o,names,limit):
    r=R(d,o); out=[]
    for _ in range(limit):
        n=r.ci()
        if n<0 or n>=len(names): return None,r.o
        nm=names[n]
        if nm=='None': return out,r.o
        info=d[r.o]; r.o+=1
        t=info&15; sc=(info>>4)&7; arr=info&0x80
        st=None
        if t==10: st=names[r.ci()]
        if sc<5: sz=SIZES[sc]
        elif sc==5: sz=d[r.o]; r.o+=1
        elif sc==6: sz=struct.unpack_from('<H',d,r.o)[0]; r.o+=2
        else: sz=struct.unpack_from('<I',d,r.o)[0]; r.o+=4
        if sz>0x40000 or r.o+sz>len(d): return None,r.o     # junk: no real tag is this big
        idx=0
        if arr and t!=3:
            b=d[r.o]; r.o+=1
            if b&0x80: r.o+=1 if not b&0x40 else 3
        val=d[r.o:r.o+sz] if t!=3 else bool(arr); r.o+=(sz if t!=3 else 0)
        out.append((nm,TYPES.get(t,t),st,val) if not arr or t==3 else (nm,TYPES.get(t,t),st,val,'arr'))
    return None,r.o

def tag_starts(d,o,names,limit=200):
    """Offsets of each tag, and the end after None (None if not a clean list)."""
    starts=[]; p=o
    for _ in range(limit):
        starts.append(p)
        try:
            out,_=_props(d,p,names,1)
        except (IndexError,KeyError,struct.error):
            return starts,None
        r=R(d,p); n=r.ci()
        if n<0 or n>=len(names): return starts,None
        if names[n]=='None': return starts,r.o
        # one tag consumed: re-run to get its end
        try:
            _,e=_props_one(d,p,names)
        except (IndexError,KeyError,struct.error):
            return starts,None
        if e is None: return starts,None
        p=e
    return starts,None

def _props_one(d,o,names):
    r=R(d,o); n=r.ci()
    if n<0 or n>=len(names): return None,None
    info=d[r.o]; r.o+=1
    t=info&15; sc=(info>>4)&7; arr=info&0x80
    if t==0: return None,None
    if t==10:
        s=r.ci()
        if s<0 or s>=len(names): return None,None
    if sc<5: sz=SIZES[sc]
    elif sc==5: sz=d[r.o]; r.o+=1
    elif sc==6: sz=struct.unpack_from('<H',d,r.o)[0]; r.o+=2
    else: sz=struct.unpack_from('<I',d,r.o)[0]; r.o+=4
    if arr and t!=3:
        b=d[r.o]; r.o+=1
        if b&0x80: r.o+=1 if not b&0x40 else 3
    if t!=3: r.o+=sz
    return names[n],r.o
