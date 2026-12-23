#!/usr/bin/env python3
"""Spike A2, part 3: control group, idle cost, growth and the price of building for it early.
Run: python3 control.py"""
import capacity as A
C, K, MiB = A.C, A.K, A.MiB
OBJ = 100e6          # objects per machine: README's 100 billion on 1,000 machines
DISKS, PG_DISK, SPREAD = 12, 100, 12     # report 05: about 100 placement groups per disk, 12 shards each
YEAR = 365*86400
PGREC, RANGEREC, GROUPREC, MACHREC = 128, 300, 120, 2048  # J: bytes. A PG holds old and new members. A range holds two 90-byte bounds
HB = 1.              # J: machine heartbeats per second to control
CACHE = 512e6        # report 03: unflushed log cap per machine

def control(N, manifests_in_control, kn, rpm=30, S=4*K):
    """Commits/s and load on the control leader while the whole cluster ingests 4 KB PUTs at full speed."""
    x = A.limit('few', N, S, 'PUT', 8, A.Knobs(), 2)[0]/N
    ingest = x*(S+C.META)
    ev = {
        'flushes': N*ingest/(CACHE/100) if manifests_in_control else 0.,     # report 08, break 9: 100 ranges share 512 MB
        'splits and moves': N*rpm*.01/3600*3,                                # J: 1% of ranges an hour, 3 commits each
        'disk and machine loss': N*(DISKS*.013*PG_DISK+.01*DISKS*PG_DISK)/YEAR*2,
        'restarts, sessions': N*12*4/YEAR,                                   # J: monthly restart, 4 commits
    }
    commits = sum(ev.values()); v = A.voters(N)-1
    cpu = commits*(kn.commit+2*kn.ev*v/4+2*kn.ev) + N*HB*2*kn.ev + N/10*(kn.ev+rpm*64*C.RECV)   # load reports every 10 s
    out = commits*600*v + N*HB*100 + commits*300*16         # changes go to 16 machines, which pass them on
    return commits, cpu/(A.CORES*1e6), commits*kn.serial/1e6, out/A.NIC, commits*600/A.SSDW, ev

def state(N, rpm): return N*DISKS*PG_DISK/SPREAD*PGREC + N*rpm*RANGEREC + 8*N*GROUPREC + N*MACHREC

if __name__ == '__main__':
    print('## 1. Mark P2: load on the control leader (share of one machine)')
    for title, kn in (('base', A.Knobs()), ('pessimistic', A.Knobs(2, 4))):
        for where in (False, True):
            print(f'{title}, table lists kept in {"control" if where else "each range own log"}')
            for N in (16, 100, 1000):
                c, cpu, ser, net, ssd, ev = control(N, where, kn)
                print(f'  N={N:<5} {c:>10.2f} commits/s  CPU {cpu*100:6.2f}%  ordered log {ser*100:6.1f}%  network {net*100:5.2f}%  SSD {ssd*100:5.2f}%')
    print('\n## 2. Control state in memory, and a restart of every machine at once')
    for N in (16, 100, 1000):
        for rpm in (12, 50):
            s = state(N, rpm); print(f'  N={N:<5} {rpm} ranges/machine: {s/1e6:6.1f} MB. Everyone fetching all of it: {s*N/1e9:6.1f} GB, {s*N/A.NIC:5.1f} s from the leader, {s*N/A.NIC/A.voters(N):4.1f} s from all voters')
    print('\n## 3. Mark P6: idle cost per machine, share of one core')
    for N in (16, 1000):
        v = A.voters(N)
        per_group = 8*(v-1)*2*2*2*C.EV/1e6                 # led groups x followers x (beat+reply) x (lead+follow) x 2 per second
        reps = N*OBJ*400/256e6*v/N
        led = reps/v; naive = led*(v-1)*2*2*2*C.EV/1e6
        print(f'  N={N:<5} few-8: {8*v} replicas, {per_group*100:.2f}% with a beat per group, {min(N-1,2*(v-1)*2)*2*2*C.EV/1e6*100:.3f}% with a beat per machine')
        print(f'          README: {reps:.0f} replicas, {naive*100:.1f}% by this arithmetic, {reps/1000*.4*100:.0f}% and {reps*.8:.0f} MiB by YugabyteDB sizing (0.4 vCPU, 800 MiB per 1,000)')
    print('\n## 4. One group: metadata its leader must hold, and time to refill a cold cache at 1 GB/s')
    for N in (3, 16, 100, 1000):
        b = N*OBJ*C.META; print(f'  N={N:<5} one group: {b/1e12:5.2f} TB, {b/1e9/60:6.1f} min. few-8: {b/N/8/1e9:.2f} GB per group, {b/N/8/1e9:.0f} s')
    print('\n## 5. Bytes moved to grow, metadata only (100M objects per machine before growth)')
    for a, b in ((16, 17), (100, 101), (999, 1000)):
        v = A.voters(b); per = a*OBJ*400*v/b
        print(f'  {a}->{b}: README copies {per/1e9:.0f} GB of tables. Few logs: at most {CACHE*v/1e9:.1f} GB of recent log, no tables')
    print('\n## 6. Price of the reserved fields: 32 bytes a log record, 24 bytes a table entry')
    for S in (4*K, 16*K):
        for N in (3, 12):
            v = A.voters(N); k, n = A.code(N)
            base = (S+C.META+C.HDR)*v + S*n/k + C.META*C.LSM*n/k
            print(f'  {S//K} KB, N={N}: {(32*v+24*C.LSM*n/k)/base*100:.2f}% more SSD bytes')
