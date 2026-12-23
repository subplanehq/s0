# Which code keeps the promised machine-loss tolerance when only h machines are healthy?
# Shards spread as evenly as possible (cap = ceil(n/h)), needs enough disks per machine.
# Survives M machine losses iff the M fullest machines hold <= parity shards.
def spread(n,h): return sorted([n//h+(1 if i<n%h else 0) for i in range(h)],reverse=True)
def tol(k,p,h):
    s=spread(k+p,h); m=0
    while m<h and sum(s[:m+1])<=p: m+=1
    return m
codes=[("8+4",8,4),("4+4",4,4),("2+4",2,4),("1+3",1,3)]
print("healthy "+" ".join(f"{c[0]:>12}" for c in codes)+"   (machine losses survived / max shards on one machine)")
for h in range(2,21):
    print(f"{h:7} "+" ".join(f"{tol(k,p,h):>8}/{spread(k+p,h)[0]:<3}" for _,k,p in codes))
def promise(N): return 1 if N<=5 else 2 if N<=11 else 3
print("\ncluster size, promise m, down -> cheapest code that still survives m more losses")
for N in (3,4,5,6,7,8,11,12,13,16):
    m=promise(N); out=[]
    for d in range(0,N-1):
        h=N-d; ok=[c[0] for c in codes if tol(c[1],c[2],h)>=m and h>=2]
        out.append(f"{d}:{ok[0] if ok else 'refuse'}")
        if not ok: break
    print(N,m,"  ".join(out))

# Two codes only (8+4 and 4+4, every shard confirmed): with up to m machines down,
# does one of them still survive m more machine losses?
def full(N): return 1 if N<=5 else 2 if N<=11 else 3
bad=[(N,d) for N in range(3,65) for d in range(full(N)+1)
     if max(tol(8,4,N-d),tol(4,4,N-d))<full(N)]
print("\n8+4 and 4+4 only, N=3..64, up to m down, cases that miss the promise:",bad or "none")
