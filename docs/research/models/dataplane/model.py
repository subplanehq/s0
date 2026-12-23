import random, math
from math import comb
def ge(n,p,k): return sum(comb(n,i)*p**i*(1-p)**(n-i) for i in range(k,n+1))
print("P(op slow) when each node independently slow with p=1%")
for name,n,tol in [("4-copy wait all",4,0),("8+3 wait 11/11",11,0),("8+3+1 spare, any 11 of 12",12,1),("GET 8 of 8",8,0),("GET any 8 of 9",9,1),("GET any 8 of 11",11,3)]:
    print(f"  {name:28s} {100*ge(n,.01,tol+1):.4f}%")
KiB=1024;MiB=KiB*KiB
RTT=50; NV=40; CONS=2783+25; SEEK=12000; HBW=250; NICB=3125; NVW=3600; NVR=3000; RD=80   # us, MB/s==B/us
print("\nPUT floors (us), storage+network only")
def commit(s): return 2*RTT+s
for S in [4*KiB,128*KiB,MiB,64*MiB,1024*MiB]:
    row=[]
    for med,s in (("PLP",NV),("consumer",CONS)):
        if S<128*KiB:  # 4-copy fanout
            data4=RTT+4*S/NICB+s; dataB=data4
        else:
            data4=RTT+1.375*S/NICB+s+ (S/8)/NVW*0; dataB=data4
        par=max(dataB,commit(s))
        row.append((med,"README soft-res",RTT+data4+commit(s),"README raft-res",commit(s)+data4+commit(s),"owner",dataB+commit(s),"parallel",par,"inline",2*RTT+6*S/NICB+s))
    for r in row: print(S//KiB,"KiB",r[0],*[f"{x:.0f}" if not isinstance(x,str) else x for x in r[1:]])
    h=RTT+max(1.375*S/NICB,(S/8)/HBW)+SEEK
    print("   HDD-direct data phase",round(h),"MD5",round(S/780),"SHA256",round(S/450),"client ingest",round(S/NICB), "egress 1.375x",round(1.375*S/NICB),"4x",round(4*S/NICB))
print("\nGET floors us")
for S in [4*KiB,128*KiB,MiB,64*MiB,1024*MiB]:
    meta=2*RTT
    nv=RTT+RD+max(S/NICB, (S if S<=MiB else S/8)/NVR)
    hd1=RTT+SEEK+S/HBW; hd8=RTT+SEEK+max(S/8/HBW,S/NICB)
    print(S//KiB,"KiB meta-then-data",round(meta+nv),"speculative",round(max(meta,nv)),"HDD 1 shard",round(meta+hd1),"HDD 8 shards",round(meta+hd8),"diskms 1 vs 8",round((SEEK+S/HBW)/1000,1),round((8*SEEK+S/HBW)/1000,1))
print("\n8+3 self-striped, 4 KiB page padded, physical bytes / logical")
for S in [1000,4*KiB,5000,8*KiB,16*KiB,32*KiB,64*KiB,128*KiB]:
    sh=math.ceil(S/8); phys=11*math.ceil(sh/4096)*4096
    print(S,phys,round(phys/S,2),"x; 4 copies padded", round(4*math.ceil(S/4096)*4096/S,2))
print("\nHDD disk-time for direct 8+3 PUT, disk-ms")
for S in [128*KiB,MiB,4*MiB,8*MiB,16*MiB,64*MiB]:
    t=11*(SEEK+S/8/HBW)/1000; print(S//KiB,"KiB",round(t,1),"disk-ms, efficiency",round(100*(S/8/HBW)/(SEEK+S/8/HBW),1),"%")
