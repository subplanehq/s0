#!/usr/bin/env python3
"""Latency Monte Carlo, early-confirm enumeration, stacked GC, failover and control load.
Run: nice -n 19 python3 -I tail.py     (single thread, about 1 minute)
Slow node: each machine is independently slow for 1% of operations and then adds 10 ms (J).
The gateway's own slowness, HTTP and hashing are left out: they are the same for every design.
Sync: consumer = measured group commit at 64 writers (p50 4.65, p99 8.1 ms, report 01).
      PLP = median 40 us (published P5520 figure quoted in report 02), spread is J; a commit waits for the running sync first."""
import random,math
from itertools import combinations
R=random.Random(7); T=120_000
def ln(med,s): return med*math.exp(R.gauss(0,s))
def leg(b=0): return ln(25,.3)+b/3125
def sync(m): return ln(4650,.2386) if m=='consumer' else (R.random()+1)*ln(40,.4)
def pct(v,cut=5000):
    v.sort(); return f"p50 {v[len(v)//2]:7.0f}  p98 {v[int(len(v)*.98)]:7.0f}  p99 {v[int(len(v)*.99)]:7.0f}  p99.9 {v[int(len(v)*.999)]:7.0f}  over {cut//1000} ms: {100*sum(x>cut for x in v)/len(v):5.2f}%"
# p99 sits on a knife edge when 1% of nodes are slow, so read the "over" column first
class Net:
    def __init__(s,p): s.p=p; s.d={}
    def slow(s,n):
        if n not in s.d: s.d[n]=10_000 if R.random()<s.p else 0
        return s.d[n]
def kth(v,k): return sorted(v)[k-1]
def quorum(net,own,reps,need,m,b=0):          # owner is one of the copies
    c=[sync(m)+net.slow(own)]+[leg(b)+sync(m)+net.slow(r)+leg() for r in reps]
    return kth(c,need)
def put(p,N,m,S,mode):
    n=Net(p); own=0; t=1 if N<=5 else 2 if N<=11 else 3
    if N==1:
        if mode=='log': return 20+sync(m)                       # 20 us local hop, J
        return 20+max(sync(m) for _ in range(4))+(0 if mode=='joint' else 20+sync(m))
    inl=mode in('log','raft')
    qw,qa=(t+2,t+1) if mode!='raft' else (2*t+1,t+1)
    com=leg(S if inl else 500)+n.slow(own)+quorum(n,own,range(1,qw),qa,m,S if inl else 500)+leg()
    if inl: return com
    ms=range(N) if N<=12 else range(12); sh=S*(1.5 if N>5 else 2)/N
    d=[leg(S*1.5 if N>5 else S*2)+sync(m)+n.slow(x)+leg() for x in ms]
    if mode=='all': dd=max(d)
    if mode=='early': dd=kth(d,len(d)-1)
    if mode=='rows': dd=max(d[1:t+2])                            # one chunk + m parity
    if mode=='minio':
        lock=kth([leg()+leg()+n.slow(x) for x in ms],N//2+1); return lock+max(d)+max(leg()+sync(m)+n.slow(x)+leg() for x in ms)
    return dd+com
def get(p,N,m,mode,qw,qa,hot=False):
    n=Net(p); a=leg()+n.slow(0); loc=a+leg()
    conf=a+kth([0]+[leg()+leg()+n.slow(x) for x in range(1,qw)],qa)+leg()
    data=loc+(leg()+ln(80,.3)+n.slow(qw+1)+leg(4096)) if not hot else loc
    return data if mode=='noconf' else max(data,conf)
if __name__=='__main__':
    for m in ('PLP','consumer'):
        print(f"\n## PUT latency us, {m}, 1% slow machines")
        for N in (1,3,4,12):
            for S,modes in ((4096,('log','raft','rows','minio')),(131072,('all','early','joint','minio'))):
                for md in modes:
                    if N==1 and md not in('log','all','joint'): continue
                    if N>1 and md=='joint': continue
                    if md=='early' and N not in(4,12): continue
                    print(f"N={N:<2} {S//1024:>3}K {md:6} {pct([put(.01,N,m,S,md) for _ in range(T)],5000 if m=='PLP' else 15000)} | no slow nodes: {pct([put(0,N,m,S,md) for _ in range(T//4)],8000)}")
    print("\n## GET 4 KB latency us (PLP), owner confirmation shown or not")
    for N,qw,qa in ((3,3,2),(12,5,4)):
        for p in (0,.01):
            for hot in (0,1):
                for md in('noconf','conf'):
                    print(f"N={N:<2} slow={p} {'owner-memory hit' if hot else 'read from NVMe  '} {md:6} {pct([get(p,N,'PLP',md,qw,qa,hot) for _ in range(T)])}")
    print("\n## early confirm: may a PUT be confirmed with one whole machine missing? (survive m more machine losses, any of them)")
    def spread(n,h): return sorted([n//h+(1 if i<n%h else 0) for i in range(h)],reverse=True)
    for k,nn in ((4,8),(8,12)):
        o=[]
        for N in range(3,17):
            m=1 if N<=5 else 2 if N<=11 else 3; s=spread(nn,min(N,nn))
            ok=[all(sum(s)-s[x]-sum(s[y] for y in L)>=k for L in combinations([y for y in range(len(s)) if y!=x],m)) for x in range(len(s))] if len(s)>m else [False]
            full=all(sum(s)-sum(s[y] for y in L)>=k for L in combinations(range(len(s)),m))
            o.append(f"{N}:{'any' if all(ok) else 'some' if any(ok) else 'no'}{'' if full else '(code itself fails)'}")
        print(f"{k}+{nn-k}:"," ".join(o))
    print("P(any of N slow at 1%):"," ".join(f"{N}:{100*(1-.99**N):.1f}%" for N in(3,4,6,8,11,12)),"| P(2+ slow): 4:",f"{100*(1-.99**4-4*.01*.99**3):.2f}%")
    print("\n## cleaning one log on top of another, uniform overwrite, greedy")
    def wa(U,segs=600,sz=128,rounds=8):
        n=int(segs*sz*U); loc=[-1]*n; live=[0]*segs; cont=[[] for _ in range(segs)]; free=list(range(segs)); cur=[None,None]; w=[0,0]
        def app(o,k):
            if cur[k] is None or len(cont[cur[k]])==sz: s=free.pop(); cont[s]=[]; live[s]=0; cur[k]=s
            s=cur[k]; cont[s].append(o); live[s]+=1; loc[o]=s
        for o in range(n): app(o,0)
        for i in range(n*rounds):
            if i==n*(rounds-3): w=[0,0]
            o=R.randrange(n); live[loc[o]]-=1; loc[o]=-1; app(o,0); w[0]+=1
            while len(free)<4:
                v=min((s for s in range(segs) if s not in cur and len(cont[s])==sz),key=lambda s:live[s])
                for x in set(cont[v]):
                    if loc[x]==v: live[v]-=1; app(x,1); w[1]+=1
                cont[v]=[]; free.insert(0,v)
        return (w[0]+w[1])/w[0]
    g={u:wa(u) for u in (.6,.7,.75,.8,.85,.866,.894,.9,.95)}
    print({u:round(v,2) for u,v in g.items()})
    print(f"75% full overall: one level {g[.75]:.1f}x; pack GC over shard-store GC, split evenly {g[.866]**2:.1f}x")
    print(f"80% full overall: one level {g[.8]:.1f}x; stacked {g[.894]**2:.1f}x")
    print("\n## failover of one owner with a 512 MB unflushed log, survivors all replay the shared log")
    for N in (3,4,12,16,100):
        t=1 if N<=5 else 2 if N<=11 else 3; src=t+1; tot=512*(N-1)
        print(f"N={N}: read {tot/1000:.1f} GB in total, {tot/src/3125:.2f} s of each source's 25 GbE NIC; {100/N:.0f}% of keys paused")
    print("\n## control commits caused by flushes if each flush updates a manifest pointer in control (512 MB cap, R active ranges per owner)")
    for N,mb,Rn in ((3,100,30),(12,100,30),(12,400,100),(100,200,100),(1000,100,100)):
        fl=512/Rn; print(f"N={N} {mb} MB/s of small bodies per owner, {Rn} ranges: {fl:.0f} MB per flush = {fl*1e6/4596:.0f} keys of 4 KB, table {fl*1e6/4596*500/1e3:.0f} KB; {N*mb/fl:.0f} control commits/s")
    for S in (500,4596,33268): print(f"control outage a busy owner can ride out at 20k PUT/s, {S} B records: {512e6/(20000*S):.1f} s")
