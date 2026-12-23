#!/usr/bin/env python3
"""Per-operation cost model for s0's candidate and its rivals.
Run: nice -n 19 python3 -I cost.py            (single thread, about 1 s)
Everything is arithmetic. Inputs are tagged:
  M = measured by report 01 on the i5-10500T, S = published, J = judgment (not measured).
Totals are cluster-wide per operation, load spread evenly, then divided by N machines.
Not modelled: TLS, queueing, page-cache hits on GET, CPU frequency, background scrub/repair."""
from math import ceil
K=1024; MiB=K*K
# CPU, core-microseconds per byte = core-seconds per GB / 1000
RECV=.089e-3   # M  run2: 0.69 cores at 7.78 GB/s, loopback
SEND=.12e-3    # J  report 01
CRC=1e-3/3.25  # M  CRC32C, also used for the client's CRC32
MD5=1e-3/.748  # M
SHA=1e-3/.43   # M
EC=1e-3/5.0    # derived: 8+3 runs at 6.7 GB/s = 20 GB/s of parity rows, so 4 rows run at 5.0
WBUF=.36e-3    # M  buffered write; direct is .05e-3
RBUF=.10e-3    # J
LSMCPU=1.0e-3  # J  per byte rewritten by compaction
REQ=25.        # J  HTTP parse + SigV4 + policy, per client request
EV=5.          # J  send OR receive one small internal message, unbatched
COMMIT=10.     # J  one record through a group-commit writer (report 01 measured 41-88 with a thread per writer)
RDIO=3.5       # M  one 4 KB direct read
FSFILE=40.     # J  create + rename + dir entry for one small file
META=500; HDR=100; LSM=10          # report 03's record size and assumed LSM amplification
B_LOG=4; B_CONF=16; B_RPC=2        # J messages batched together at saturation

class Op:
    def __init__(s,N): s.N=N; s.f=(N-1)/N; s.wire=0; s.dev=0; s.wio=0; s.rio=0; s.rdev=0; s.cpu=0; s.sync=0; s.ssd=0
    def msg(s,b,n=1,remote=None,batch=B_RPC):     # n messages of b bytes in total
        r=s.f if remote is None else remote
        s.wire+=b*r; s.cpu+=2*EV*n/batch+b*(SEND+RECV)
    def write(s,b,n,sync=True):                    # n records, b bytes total
        s.dev+=b; s.wio+=n; s.cpu+=b*(WBUF+CRC)+COMMIT*n; s.sync+=n if sync else 0
    def bulk(s,b): s.dev+=b; s.cpu+=b*(WBUF+CRC)   # background, no per-record cost
    def read(s,b,n): s.rdev+=b; s.rio+=n; s.cpu+=b*(RBUF+CRC)+RDIO*n

def code(N,rows=None):                             # (k,n)
    return {1:(4,8),3:(4,8),4:(4,8),12:(8,12)}[N]
def mini(N): return {1:(2,4),3:(8,12),4:(12,16),12:(8,12)}[N]
def tol(N): return 1 if N<=5 else 2 if N<=11 else 3
def qw(N,one=False): return 1 if one else 3 if N==1 else tol(N)+2
def raft(N): return 3 if N==1 else 2*tol(N)+1
def client_put(o,S,sha):
    o.cpu+=REQ+S*(RECV+CRC+MD5+(SHA if sha else 0)); o.cin=S; o.cout=0
def client_get(o,S): o.cpu+=REQ+S*SEND; o.cin=0; o.cout=S

def log_append(o,b,copies,rem=1):                  # leader holds one copy itself
    if o.N==1: rem=0
    if o.N>1: o.msg(b*(copies-1),copies-1,rem,B_LOG); o.msg(0,copies-1,rem,B_LOG)
    o.write((b+HDR)*copies,0); o.cpu+=COMMIT*copies; o.wio+=copies; o.sync+=copies
def tables(o,e,copies=None):                       # LSM work for one metadata record
    b=META*LSM*(copies if copies else e)
    o.bulk(b); o.wire+=0 if copies else META*LSM*e*o.f; o.cpu+=META*LSM*LSMCPU
def shards(o,S,k,n,foreground=True):
    o.cpu+=S*EC; b=S*n/k
    if foreground: o.msg(b,n); o.msg(0,n); o.write(b+HDR*n,n)
    else: o.msg(b,0); o.bulk(b)

def candidate(N,S,op,limit=32*K,gc=1.,sha=False,one=False,filled=True):
    o=Op(N); k,n=(1,1) if one else code(N); e=n/k; small=S<limit
    if op=='PUT':
        client_put(o,S,sha); o.msg((S if small else 0)+META); o.msg(0)
        if small:
            log_append(o,S+META,qw(N,one)); shards(o,S*gc,k,n,False); o.rt,o.ser=2,1
        else: shards(o,S,k,n); log_append(o,META,qw(N,one)); o.rt,o.ser=3,2
        tables(o,e)
    else:
        client_get(o,S); o.msg(0,2); 
        if N>1: o.msg(0,2*(qw(N)-1),1,B_CONF)
        if small: o.msg(S,2); o.read(S,1)
        else: o.msg(S,2*k); o.read(S,k)
        o.rt,o.ser=2,0
    return o
def multiraft(N,S,op,gc=1.,sha=False,limit=32*K,**_):
    """hardened: bodies in the raft log below 32 KB, packed once by the leader; each full replica keeps its own LSM"""
    o=Op(N); k,n=code(N); small=S<limit; R=raft(N); full=min(R,4)
    if op=='PUT':
        client_put(o,S,sha); o.msg((S if small else 0)+META); o.msg(0)
        if small: log_append(o,S+META,R); shards(o,S*gc,k,n,False); o.rt,o.ser=2,1
        else: shards(o,S,k,n); log_append(o,META,R); o.rt,o.ser=3,2
        tables(o,0,full)
    else:
        o=candidate(N,S,'GET')
    return o
def minio(N,S,op,sha=False,**_):
    o=Op(N); k,n=mini(N); inline=S/k<=128*K; per=S/k+1000
    pad=ceil(per/4096)*4096
    if op=='PUT':
        client_put(o,S,sha); o.msg(0,4*N); o.cpu+=S*EC
        o.msg(S*n/k+1000*n,n); o.msg(0,n)
        o.write((pad+8192)*n if inline else S*n/k+(4096+12288)*n,n*(1 if inline else 2)); o.cpu+=FSFILE*n*(1 if inline else 2)
        o.sync=n*(1 if inline else 2)+n*3      # + d+2 directory syncs (RustFS strict), depth 1
        o.rt,o.ser=3,2
    else:
        client_get(o,S); o.msg(0,4*N); o.msg(1000*n,2*n); o.read(per*n if inline else 4096*n,n)
        if inline: o.wire+=S*o.f
        else: o.msg(S,2*k); o.read(S,k)
        o.rt,o.ser=2,0
    return o
def rows(N,S,op,gc=1.,sha=False,filled=True,**_):
    """gateway coded rows; sealed-log metadata. filled=False: one object per row (low load), repacked later"""
    o=Op(N); m=tol(N); k,n=code(N); p=n-k if N<=4 else 3
    r=max(1,min(8,int(S//(16*K)))) if S<128*K else 8
    if filled: r=8
    if N<=4: r=min(r,4)
    if op=='PUT':
        client_put(o,S,sha); per=(r+(m if r==1 else p))/r; o.cpu+=S*EC
        share=1 if (r==1 or S>=128*K) else 1/ max(1,r*16*K/S)      # objects sharing one row of 16 KB chunks
        shn=(r+(m if r==1 else p))*share
        o.msg(S*per,shn); o.msg(0,shn); o.write(S*per+HDR*shn,shn)
        if r==1: shards(o,S*gc,k,n,False)
        elif gc>1 and S<128*K: shards(o,S*(gc-1),k,n,False)   # single-object rows free space by hole punching
        o.msg(META); o.msg(0); log_append(o,META,qw(N)); tables(o,n/k); o.rt,o.ser=3,2
    else: o=candidate(N,S,'GET',limit=64*K)
    return o
def weed(N,S,op,gc=1.,sha=False,**_):
    """SeaweedFS-style volumes with sync on: m+1 copies in append-only volumes, 10+4 later, filer LSM on 1 node (weaker metadata promise)"""
    o=Op(N); c=1 if N==1 else tol(N)+1
    if op=='PUT':
        client_put(o,S,sha); o.msg(S); o.msg(0)
        if c>1: o.msg(S*(c-1),c-1,1); o.msg(0,c-1,1)
        o.write((S+40)*c,c); o.bulk(S*1.4*gc if N>1 else S*(gc-1)); o.msg(0,2); o.write(META,1); tables(o,0,1); o.rt,o.ser=3,2
    else:
        client_get(o,S); o.msg(0,2); o.msg(S,2); o.read(S,1); o.rt,o.ser=2,0
    return o

DES=[('candidate',candidate),('multi-Raft',multiraft),('MinIO-style',minio),('coded rows',rows),('volumes',weed)]
# profile: cores, NIC MB/s, drives, write MB/s, read MB/s, read IOPS, sync us   (4 or 8 drives)
def prof(net,media,N):
    cores,nic,d=(16,3125.,4) if net==25 else (32,12500.,8)
    w,r,i=(3000,6000,700e3) if media=='PLP' else (300,3000,312e3)   # PLP: S 3.7 GB/s P5520, used 3.0; consumer: M 84-337 MB/s sustained
    return cores,nic,d*w,d*r,d*i
def caps(o,net,media):
    cores,nic,dw,dr,di=prof(net,media,o.N); N=o.N
    i=(o.cin+o.wire)/N; u=(o.cout+o.wire)/N
    c={'NIC':nic*1e6/max(i,u),'CPU':cores*1e6/(o.cpu/N)}
    if o.dev: c['SSD-write']=dw*1e6/(o.dev/N)
    if o.rio: c['SSD-read']=min(dr*1e6/(o.rdev/N),di/(o.rio/N))
    w=min(c,key=c.get); return c[w]/N,w,c           # ops/s per machine
SZ=[4*K,32*K,128*K,MiB,64*MiB]; nm=lambda s:f"{s//K}K" if s<MiB else f"{s//MiB}M"
def fmt(x): return f"{x/1000:.1f}k" if x>=1000 else f"{x:.0f}"

if __name__=='__main__':
    print("## A. cost per operation (cluster total), PUT with MD5+CRC32, no SHA-256, before GC")
    print(f"{'N':>2} {'size':>5} {'design':12} | PUT rt sync(serial) wire/S  dev/S  cpu_us | GET rt wire/S reads cpu_us | life bytes/S at gc=2.2")
    for N in (1,3,4,12):
        for S in SZ:
            for n,f in DES:
                p=f(N,S,'PUT'); g=f(N,S,'GET'); l=f(N,S,'PUT',gc=2.2) if S<MiB else p
                print(f"{N:>2} {nm(S):>5} {n:12} |  {p.rt if N>1 else 0}  {p.sync:5.1f} ({p.ser})   {p.wire/S:6.2f} {p.dev/S:6.2f} {p.cpu:8.0f} |  {g.rt if N>1 else 0} {g.wire/S:6.2f} {g.rio:4.0f} {g.cpu:8.0f} | {l.dev/S:6.2f}")
    for net,media in ((25,'PLP'),(25,'consumer'),(100,'PLP')):
        print(f"\n## B. first limit and ops/s per machine (cluster GB/s), {net} GbE, {prof(net,media,1)[0]} cores, {media}")
        for op in ('PUT','GET'):
            for N in (1,3,4,12):
                for S in SZ:
                    row=[]
                    for n,f in DES:
                        x,w,_=caps(f(N,S,op),net,media); row.append(f"{fmt(x):>6}/s {w[:3]+w[-2:] if w.startswith('SSD') else w:5} {x*N*S/1e9:5.1f}")
                    print(f"{op} N={N:<2} {nm(S):>4} "+" | ".join(f"{d[0][:5]} {r}" for d,r in zip(DES,row)))
    print("\n## C. per-core rates, candidate: ops per core-second")
    for N in (1,3,4,12):
        for sha in (0,1):
            print(N,'SHA' if sha else 'no SHA',[f"{nm(S)} PUT {1e6/candidate(N,S,'PUT',sha=sha).cpu:.0f} GET {1e6/candidate(N,S,'GET').cpu:.0f}" for S in SZ])
    print("single machine, single disk (code 1+0, one log copy):",[f"{nm(S)} PUT {1e6/candidate(1,S,'PUT',one=True).cpu:.0f} dev/S {candidate(1,S,'PUT',one=True).dev/S:.2f}" for S in SZ])
    global_ev=EV
    for ev,cm in ((2,5),(5,10),(10,40)):
        globals()['EV']=ev; globals()['COMMIT']=cm
        print(f"sensitivity event={ev}us commit={cm}us, N=12: 4K PUT/core {1e6/candidate(12,4096,'PUT').cpu:.0f} GET/core {1e6/candidate(12,4096,'GET').cpu:.0f};  N=1: PUT {1e6/candidate(1,4096,'PUT').cpu:.0f} GET {1e6/candidate(1,4096,'GET').cpu:.0f}")
    globals()['EV']=5.; globals()['COMMIT']=10.
    for b in (1,):
        sv=(B_LOG,B_CONF,B_RPC); globals().update(B_LOG=1,B_CONF=1,B_RPC=1)
        print(f"no batching at all: N=12 4K GET/core {1e6/candidate(12,4096,'GET').cpu:.0f}, PUT/core {1e6/candidate(12,4096,'PUT').cpu:.0f}; N=3 GET {1e6/candidate(3,4096,'GET').cpu:.0f}")
        globals().update(B_LOG=sv[0],B_CONF=sv[1],B_RPC=sv[2])
    print("\n## D. one hot key prefix: everything lands on one owner (12 machines)")
    print("size | owner sends/byte | body through owner: NIC ops/s 25GbE,100GbE | owner log at 0.3 GB/s consumer, 3 GB/s PLP | direct 8+4: owner NIC 25GbE | cluster direct 25GbE")
    for S in (4*K,8*K,16*K,32*K,64*K,128*K):
        out=(qw(12)-1)*(S+META)+1.5*S*11/12+META*LSM*1.5; dout=(qw(12)-1)*META+META*LSM*1.5
        x=caps(candidate(12,S,'PUT',limit=0),25,'PLP')[0]*12
        cpu=(S*(RECV+(qw(12)-1)*SEND+WBUF+CRC+EC+1.5*SEND)+COMMIT+2*EV*2+EV*2*4/B_LOG+META*LSM*LSMCPU)
        print(f"{nm(S):>4} | {out/S:.1f} | {fmt(3125e6/out)} {fmt(12500e6/out)} | {fmt(.3e9/(S+META+HDR))} {fmt(3e9/(S+META+HDR))} | {fmt(3125e6/dout)} | {fmt(x)} | owner core-us {cpu:.0f}, MB/s at 25GbE {3125*S/out:.0f}")
    print("\n## E. inline limit: log route against direct coding, per PUT, N=3 and 12")
    for N in (3,12):
        for S in (2*K,4*K,8*K,16*K,32*K,64*K,128*K):
            a=candidate(N,S,'PUT',limit=1<<40); b=candidate(N,S,'PUT',limit=0); ga=candidate(N,S,'GET',limit=1<<40); gb=candidate(N,S,'GET',limit=0)
            pad=code(N)[1]*4096*ceil(S/code(N)[0]/4096)
            print(f"N={N:<2} {nm(S):>4} device KB log {a.dev/K:6.0f} direct {b.dev/K:6.0f} (4K-padded {(b.dev-S*code(N)[1]/code(N)[0]+pad)/K:5.0f}) | wire KB {a.wire/K:6.0f} {b.wire/K:6.0f} | cpu us PUT {a.cpu:5.0f} {b.cpu:5.0f} GET {ga.cpu:4.0f} {gb.cpu:4.0f} | reads {ga.rio} {gb.rio}")
    print("\n## F. endurance, small-object workload, uniform overwrite at 75% full (gc=2.2)")
    # 3 machines, 2 x 2 TB consumer (1200 TBW) or 2 x 3.84 TB 1 DWPD (7000 TBW)
    for N,rate in ((1,500),(3,1500),(12,12000)):
        for S in (4*K,16*K):
            r=[]
            for n,f in DES:
                b=f(N,S,'PUT',gc=2.2).dev*rate*86400*365
                r.append(f"{n} {2*N*1200e12/b:.1f}/{2*N*7000e12/b:.1f}y")
            print(f"N={N} {rate} PUT/s of {nm(S)}, 2 SSDs per machine, years to 1200 TBW / 7000 TBW: "+", ".join(r))
    print("\n## H. large PUT: cores per machine needed for 85% of the NIC limit (MD5 on; SHA-256 only on plain HTTP)")
    for net in (25,100):
        for N in (3,4,12):
            S=64*MiB; o=candidate(N,S,'PUT'); lim=net*125/(1+o.wire/S/N*1)/1000 if 0 else net*125/((S+o.wire)/S)/1000
            a=o.cpu/S*1000; b=candidate(N,S,'PUT',sha=True).cpu/S*1000
            print(f"{net} GbE N={N}: limit {lim:.2f} GB/s per machine; {a:.2f} core-s/GB -> {a*lim*.85:.1f} cores; with SHA-256 {b:.2f} -> {b*lim*.85:.1f}; MD5 in 8 lanes {a-1.337+.286:.2f} -> {(a-1.337+.286)*lim*.85:.1f}")
    S=32*MiB; o=candidate(1,S,'PUT',one=True).cpu/S*1000-.2     # no coding on one disk
    print(f"32 MiB PUT at 1.6 GiB/s on one machine, one disk: {o:.2f} core-s/GB = {o*1.718:.1f} cores; +SHA-256 {(o+2.326)*1.718:.1f}; MD5 lanes {(o-1.051)*1.718:.1f}; MD5 lanes, one process, direct writes {(o-1.051-.209-.31)*1.718:.1f}")
    print("\n## I. small bodies through one single leader (3 or 4 machines, 3 log copies, 4+4)")
    for N in (3,4):
        for S in (4*K,16*K,32*K):
            f=(N-1)/N; out=2*(S+META)+2*S*f+META*LSM*2*f; tot=caps(candidate(N,S,'PUT',limit=1<<40),25,'PLP')[0]*N
            print(f"N={N} {nm(S)}: leader NIC allows {3125e6/out/1000:.0f}k PUT/s at 25 GbE; all owners evenly loaded {tot/1000:.0f}k")
    print("\n## J. per-disk blob index: entries of 40 B (report 04's assumption)")
    for N,cap in ((4,160e12),(12,1e15)):
        for mean in (128*K,MiB): n=cap/mean; sh=code(N)[1]; print(f"N={N} {cap/1e12:.0f} TB user data, mean {nm(mean)}: {n/1e9:.2f}B objects, index {n*sh*40/N/1e9:.0f} GB per machine, object records {n*META*sh/code(N)[0]/N/1e9:.0f} GB")
    print("\n## G. HDD clusters: SSD staging below 8 MiB, 12 HDD + 2 SSD (3.84 TB) per machine, 25 GbE")
    for N in (4,12):
        e=code(N)[1]/code(N)[0]; ing=3125/(1+e*(N-1)/N)
        for frac in (1,.1): print(f"N={N} ingest {ing*frac:.0f} MB/s per machine: SSD writes {ing*frac*e*86400/1e6:.0f} TB/day per machine = {ing*frac*e*86400/1e6/7.68:.1f} DWPD")
    for S in (MiB,4*MiB,8*MiB,16*MiB,64*MiB):
        t=12*(12e-3+S/8/200e6); g=8*(12e-3+S/8/200e6)
        print(f"  direct to HDD {nm(S)}: {t*1e3:.0f} disk-ms; 12 HDDs per machine: PUT {12/t:.0f}/s = {12/t*S/1e6:.0f} MB/s, GET {12/g:.0f}/s = {12/g*S/1e6:.0f} MB/s per machine")
