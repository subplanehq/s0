# Exhaustive check of fence/seal recovery for a quorum log. Bookies = Qw.
# w1 = old owner. recoverers race to close through a CAS register (the control group).
import sys
from collections import deque
def run(Qw,Qa,E,R,fence_reads,F=None,K=None):
    F=F or Qw-Qa+1
    full=(1<<Qw)-1
    pc=[bin(x).count('1') for x in range(1<<Qw)]
    # state: fenced mask, stored masks per entry (any origin), w1ack masks per entry, closed(-1 or len), recoverers
    # recoverer: (phase, idx, mask) phase 0 fencing,1 reading,2 writeback,3 done
    init=(0,(0,)*E,(0,)*E,-1,((0,0,0),)*R)
    seen={init}; q=deque([init]); bad=set(); stale=False
    def conf(ack):
        n=0
        for a in ack:
            if pc[a]>=Qa: n+=1
            else: break
        return n
    while q:
        s=q.popleft(); fen,st,ack,cl,rec=s
        c=conf(ack)
        if cl>=0 and c>cl: bad.add('LOST-ACKED')
        if cl>=0 and any(pc[st[i]]<Qa for i in range(cl)): bad.add('UNDER-REPLICATED-AT-CLOSE')
        if K is not None and cl>=0 and Qw-pc[fen]>=K: stale=True
        out=[]
        for e in range(E):
            for b in range(Qw):
                m=1<<b
                if not fen&m and not ack[e]&m:
                    st2=list(st);st2[e]|=m;a2=list(ack);a2[e]|=m
                    out.append((fen,tuple(st2),tuple(a2),cl,rec))
        for r in range(R):
            ph,i,mk=rec[r]
            def put(nr,fen=fen,st=st,cl=cl):
                l=list(rec);l[r]=nr;out.append((fen,st,ack,cl,tuple(l)))
            if ph==0:
                for b in range(Qw):
                    m=1<<b
                    if not mk&m:
                        put((0,0,mk|m),fen=fen|m)
                if pc[mk]>=F: put((1,0,0))
            elif ph==1:
                if i==E or pc[mk]>=F:
                    put((3,i,0),cl=i if cl<0 else cl)
                else:
                    for b in range(Qw):
                        m=1<<b
                        if not mk&m:
                            f2=fen|m if fence_reads else fen
                            if st[i]&m: put((2,i,0),fen=f2)
                            else: put((1,i,mk|m),fen=f2)
            elif ph==2:
                for b in range(Qw):
                    m=1<<b
                    if not mk&m:
                        st2=list(st);st2[i]|=m
                        put((2,i,mk|m),st=tuple(st2))
                if pc[mk]>=Qa: put((1,i+1,0))
        for n in out:
            if n not in seen: seen.add(n); q.append(n)
    return len(seen),sorted(bad),stale
for a in [(3,2,2,1),(3,2,1,2),(4,3,1,1),(4,3,2,1),(5,4,1,1)]:
    Qw,Qa,E,R=a
    for fr in (False,True):
        n,b,_=run(Qw,Qa,E,R,fr)
        print(f"Qw={Qw} Qa={Qa} entries={E} recoverers={R} fencing_reads={fr}: states={n} violations={b or 'none'}",flush=True)
    for K in (Qa,Qa-1):
        print(f"   old owner read-confirm needs {K} unfenced replies: stale read possible={run(Qw,Qa,E,R,True,K=K)[2]}",flush=True)
print("fence too small, Qw=5 Qa=4 F=1:",run(5,4,1,1,True,F=1)[1])
