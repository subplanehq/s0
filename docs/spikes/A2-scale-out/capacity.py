#!/usr/bin/env python3
"""Spike A2, part 1: where does each design stop scaling?  Run: python3 capacity.py

Arithmetic only. Unlike redteam-speed/cost.py, which spreads every cost evenly, this splits
each operation by ROLE, so a role that only a few machines play can become the limit.
CPU costs per byte and per message come from cost.py (M measured, J judgment there).

Design names
  one      one Raft group for everything (options page, starting point)
  few-G    G leader roles per machine, Raft logs, tables only in the blob store (options page, grown)
  range    README: one Raft group per 256 MB range, 7 full table copies
  sealed   sealed quorum log per machine, m+2 copies (report 03)
"""
import os, sys
from math import ceil
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../research/models/redteam-speed'))
import cost as C
K, MiB = C.K, C.MiB

LIMIT = 16*K        # small-object limit on clusters (options page, section 4)
WINDOW = 100e-6     # J: messages to one peer that arrive within 100 us share a packet
SERIAL = 10.        # J: us per record that one group must do in order (append + apply). 100k records/s
META, HDR, LSM = C.META, C.HDR, C.LSM
SIZES = [4*K, 16*K-1, MiB, 64*MiB]
NAMES = {4*K: '4 KB', 16*K-1: '16 KB', MiB: '1 MB', 64*MiB: '64 MB'}
NODES = [3, 6, 12, 16, 32, 64, 100, 250, 500, 1000]
NIC, CORES, SSDW, SSDR, IOPS = 3125e6, 16, 4*3000e6, 4*6000e6, 4*700e3   # 25 GbE, 4 PLP drives (cost.py profile)

class Knobs:
    """ev/commit: CPU multipliers for report 08's pessimistic case."""
    def __init__(s, ev=1., commit=1., serial=SERIAL, balance=1.):
        s.ev, s.commit, s.serial, s.balance = C.EV*ev, C.COMMIT*commit, serial*commit, balance

class Role:
    def __init__(s): s.i = s.o = s.cpu = s.w = s.r = s.rio = 0.
    def add(s, t, k=1.):
        for a in ('i', 'o', 'cpu', 'w', 'r', 'rio'): setattr(s, a, getattr(s, a)+k*getattr(t, a))
        return s
    def cap(s):          # operations per second one whole machine could do in this role
        c = {'network': NIC/max(s.i, s.o, 1e-9), 'CPU': CORES*1e6/max(s.cpu, 1e-9),
             'SSD writes': SSDW/max(s.w, 1e-9), 'SSD reads': min(SSDR/max(s.r, 1e-9), IOPS/max(s.rio, 1e-9))}
        w = min(c, key=c.get); return c[w], w

def code(N): return (4, 8) if N < 6 else (8, 12)
def tol(N): return 1 if N <= 5 else 2 if N <= 11 else 3
def voters(N): return 2*tol(N)+1

def roles(design, N, S, op, x, g, kn, P=0):
    """Per-operation cost of each role at x operations/s per machine."""
    k, n = code(N); f = (N-1)/N; small = S <= LIMIT
    copies = tol(N)+2 if design == 'sealed' else voters(N)
    L = 1 if design == 'one' else N                      # machines that lead
    X = x*N
    def batch(rate, cap): return min(cap, 1+rate*WINDOW) # messages per packet to one peer
    gw, ld, fo, st = Role(), Role(), Role(), Role()
    def send(role, b, cnt, bt): role.o += b*f; role.cpu += kn.ev*cnt/bt + b*C.SEND
    def recv(role, b, cnt, bt): role.i += b*f; role.cpu += kn.ev*cnt/bt + b*C.RECV
    b_rpc = batch(x/L, 2)                                # one gateway to one leader
    peers = peers_of(design, N, copies, g, P)
    lead = X/L                                           # operations/s led by one leading machine
    per_peer = lead*(copies-1)/peers
    b_log, b_conf = batch(per_peer, 4), batch(per_peer, 16)
    b_st = batch(x*n/max(1, N-1), 2)
    if op == 'PUT':
        gw.i += S; gw.cpu += C.REQ + S*(C.RECV+C.CRC+C.MD5)
        body = S if small else 0; rec = body+META
        send(gw, rec, 1, b_rpc); recv(gw, 0, 1, b_rpc); recv(ld, rec, 1, b_rpc); send(ld, 0, 1, b_rpc)
        send(ld, rec*(copies-1), copies-1, b_log); recv(ld, 0, copies-1, b_log)
        recv(fo, rec*(copies-1), copies-1, b_log); send(fo, 0, copies-1, b_log)
        for role, c in ((ld, 1), (fo, copies-1)):
            role.w += (rec+HDR)*c; role.cpu += c*(kn.commit+(rec+HDR)*(C.WBUF+C.CRC))
        def shards(src, b, cnt, bt):                     # code b bytes and store the shards
            src.cpu += b*C.EC; send(src, b*n/k, cnt, bt); recv(src, 0, cnt, bt)
            recv(st, b*n/k, cnt, bt); send(st, 0, cnt, bt)
            st.w += b*n/k+HDR*cnt; st.cpu += b*n/k*(C.WBUF+C.CRC)+kn.commit*cnt
        if small: shards(ld, S, 0, 1)                    # packs, in bulk
        else: shards(gw, S, n, b_st)
        tb = META*LSM                                    # table bytes rewritten per record
        if design == 'range':
            for role, c in ((ld, 1), (fo, copies-1)): role.w += tb*c; role.cpu += c*tb*(C.LSMCPU+C.WBUF+C.CRC)
        else:
            ld.cpu += tb*C.LSMCPU; send(ld, tb*n/k, 0, 1); recv(st, tb*n/k, 0, 1)
            st.w += tb*n/k; st.cpu += tb*n/k*(C.WBUF+C.CRC)
    else:
        gw.o += S; gw.cpu += C.REQ + S*C.SEND
        send(gw, 0, 1, b_rpc); recv(gw, 0, 1, b_rpc); recv(ld, 0, 1, b_rpc); send(ld, 0, 1, b_rpc)
        ld.cpu += C.RDIO; ld.rio += 1; ld.r += 4*K       # one index block from the leader's SSD cache
        send(ld, 0, copies-1, b_conf); recv(ld, 0, copies-1, b_conf)
        recv(fo, 0, copies-1, b_conf); send(fo, 0, copies-1, b_conf)
        c = 1 if small else k
        send(gw, 0, c, b_st); recv(gw, S, c, b_st); recv(st, 0, c, b_st); send(st, S, c, b_st)
        st.cpu += S*(C.RBUF+C.CRC)+C.RDIO*c; st.rio += c; st.r += S
    return gw, ld, fo, st, copies, L

def peers_of(design, N, copies, g, P):
    """Machines one leader machine sends log records and read checks to. P = shuffles: every machine
    belongs to P fixed voter sets, so it has at most P*(copies-1) peers. P=0 means random sets."""
    if design in ('one', 'sealed'): return copies-1
    if design == 'range': return N-1
    return min(N-1, (copies-1)*min(g, P or g))

def limit(design, N, S, op, g=1, kn=None, P=0):
    """Highest cluster operations/s, and what stops it. Generous: a machine that leads the only
    group is assumed to do nothing else."""
    kn = kn or Knobs(); lo, hi = 1., 5e6
    def ok(x):
        gw, ld, fo, st, copies, L = roles(design, N, S, op, x, g, kn, P); X = x*N
        c = []
        total = Role().add(gw).add(ld, 1/kn.balance).add(fo).add(st)   # busiest machine leads 1/balance of the mean
        cap, why = total.cap(); c.append((cap*N, 'every machine: '+why))
        if L < N:
            cap, why = ld.cap(); c.append((cap*L, 'leader: '+why))
            cap, why = fo.cap(); c.append((cap*(copies-1), 'followers: '+why))
        if design in ('one', 'few') and op == 'PUT':
            c.append((1e6/kn.serial*(1 if design == 'one' else g*N*kn.balance), 'leader: ordered log'))
        m = min(c); return X <= m[0], m[1]
    for _ in range(60):
        mid = (lo*hi)**.5
        if ok(mid)[0]: lo = mid
        else: hi = mid
    return lo*N, ok(hi)[1]

def fmt(x): return f'{x/1e6:.2f}M' if x >= 1e6 else f'{x/1e3:.1f}k' if x >= 1e3 else f'{x:.0f}'
# (design, leader roles per machine, shuffles). few-8r = random voter sets, few-8 = 2 shuffles
DES = [('one', 1, 0), ('few', 8, 2), ('few', 8, 0), ('range', 1, 0), ('sealed', 1, 0)]
def label(d, g, P): return f'few-{g}{"" if P else "r"}' if d == 'few' else d

if __name__ == '__main__':
    print('## 1. Highest operations/s for the whole cluster, and per machine')
    for op in ('PUT', 'GET'):
        for S in SIZES:
            print(f'\n{op} {NAMES[S]}')
            print(f'{"N":>5} ' + ''.join(f'{label(*d):>42}' for d in DES))
            for N in NODES:
                print(f'{N:>5} ' + ''.join(f'{fmt(x):>9} {fmt(x/N):>7}/m {w:>23}' for x, w in (limit(d, N, S, op, g, None, P) for d, g, P in DES)))
    print('\n## 2. One group as a share of what the same machines could do with few-8')
    print(f'{"":>10}' + ''.join(f'{N:>7}' for N in NODES))
    for op in ('PUT', 'GET'):
        for S in SIZES:
            print(f'{op+" "+NAMES[S]:>10}' + ''.join(f'{limit("one",N,S,op)[0]/limit("few",N,S,op,8,None,2)[0]*100:>6.0f}%' for N in NODES))
    print('\n## 3. Mark P1: per machine at 1,000 as a share of 16 machines')
    for title, kn in (('base', Knobs()), ('pessimistic: messages x2, commits x4', Knobs(2, 4)), ('busiest leader 1.25x the mean', Knobs(balance=.8))):
        print(title)
        for d, g, P in DES:
            print(f'  {label(d,g,P):>7} ' + '  '.join(f'{op} {NAMES[S]} {limit(d,1000,S,op,g,kn,P)[0]/1000/(limit(d,16,S,op,g,kn,P)[0]/16)*100:4.0f}%' for op in ('PUT', 'GET') for S in SIZES))
    print('\n## 3b. 4 KB GET per machine against the number of peers (few-8, 1,000 machines)')
    for P in (1, 2, 4, 8):
        a = limit('few', 1000, 4*K, 'GET', 8, None, P)[0]/1000; b = limit('few', 16, 4*K, 'GET', 8, None, P)[0]/16
        print(f'  {P} shuffles, {peers_of("few",1000,7,8,P):>2} peers: {fmt(a)}/s, {a/b*100:.0f}% of 16 machines, {a/(limit("few",12,4*K,"GET",8,None,P)[0]/12)*100:.0f}% of 12')
    print('\n## 3c. Same mark if messages share a packet over a different window (few-8, 4 KB GET per machine)')
    base = WINDOW
    for w in (0., 50e-6, 100e-6, 300e-6):
        globals()['WINDOW'] = w
        for t, kn in (('base', Knobs()), ('pessimistic', Knobs(2, 4))):
            a, b = (limit('few', N, 4*K, 'GET', 8, kn, 2)[0]/N for N in (1000, 16))
            print(f'  {w*1e6:3.0f} us, {t:>11}: {fmt(a)}/s at 1,000, {fmt(b)}/s at 16, {a/b*100:.0f}%. {a/CORES/1000:.1f}k per core at 1,000')
    globals()['WINDOW'] = base
    print('\n## 4. Raft groups needed to reach full speed, if one group commits this many records/s')
    for rate in (10e3, 50e3, 100e3):
        print(f'  {rate:>8,.0f}/s: ' + '  '.join(f'N={N}: {ceil(limit("few",N,4*K,"PUT",8)[0]/rate)}' for N in (3, 12, 16, 100, 1000)))
