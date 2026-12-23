import os,sys,re
def cnt(root,exts,skip=('test','bench','vendor','generated','.pb.','_gen.go','_string.go','example')):
    n=t=0
    for d,ds,fs in os.walk(root):
        ds[:]=[x for x in ds if x not in('.git','node_modules','target')]
        for f in fs:
            if not f.endswith(exts): continue
            p=os.path.join(d,f); rel=os.path.relpath(p,root).lower()
            k=0; blk=False
            for l in open(p,errors='ignore'):
                s=l.strip()
                if blk:
                    if '*/' in s: blk=False
                    continue
                if s.startswith('/*'):
                    blk='*/' not in s; continue
                if s and not s.startswith('//'): k+=1
            if any(x in rel for x in skip): t+=k
            else: n+=k
    return n,t
for a in sys.argv[1:]:
    r,e=a.split(':'); print(r,cnt(r,tuple(e.split(','))))
