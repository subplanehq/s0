# greedy cleaning of a log, uniform random overwrite, equal-size objects. WA = total writes / user writes
import random,sys,heapq
def run(U,segs=1500,sz=128,hot=None,seed=1,rounds=8,sep=False):
    rnd=random.Random(seed)
    n=int(segs*sz*U); loc=[-1]*n; live=[0]*segs; content=[[] for _ in range(segs)]
    free=list(range(segs)); 
    cur=[None,None]; W=[0,0]
    from collections import defaultdict
    def newseg(k):
        s=free.pop(); content[s]=[]; live[s]=0; cur[k]=s
    def app(o,k):
        if cur[k] is None or len(content[cur[k]])==sz: newseg(k)
        s=cur[k]; content[s].append(o); live[s]+=1; loc[o]=s
    def clean():
        while len(free)<4:
            v=min((s for s in range(segs) if s not in cur and len(content[s])==sz and True),key=lambda s:live[s])
            objs=[o for o in content[v] if loc[o]==v]
            seen=set()
            objs=[o for o in objs if not (o in seen or seen.add(o))]
            for o in objs: 
                live[v]-=1; app(o,1); W[1]+=1
            content[v]=[]; live[v]=0; free.insert(0,v)
    for o in range(n): app(o,0)
    tot=n*rounds; start=n*(rounds-3)
    for i in range(tot):
        if i==start: W=[0,0]
        o=rnd.randrange(n) if not hot else (rnd.randrange(int(n*.1)) if rnd.random()<.9 else rnd.randrange(int(n*.1),n))
        live[loc[o]]-=1
        # mark stale: loc changes on append
        app(o,0); W[0]+=1
        if len(free)<4: clean()
    return (W[0]+W[1])/W[0]
for U in (.5,.7,.8,.9,.95):
    a=run(U); print(f"U={U:.2f} log WA uniform {a:.2f}  90/10-skew {run(U,hot=1):.2f} | bytes/protected: rows {a:.2f}, replicated-log-then-EC {(4+1.375*a)/1.375:.2f} | per logical byte rows {1.375*a:.2f}, README {4+1.375*a:.2f}",flush=True)
