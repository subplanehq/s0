#!/usr/bin/env python3
"""Spike A3, throughput: 2,000 clients read one hot object.   Run: python3 hot.py   (about a minute)

Every GET (8 MiB) goes to a random gateway. The gateway fetches 8 data shards and sends the bytes on.
Each machine's outgoing bytes are added up. The busiest machine sets the time, so
  delivered share = bytes to clients / (machines x busiest machine's outgoing bytes).
No queueing, protocol headers, CPU limit or client limit. Racks have full bandwidth between them. Seed 1.
Cache: least recently used, solved with the usual characteristic-time approximation."""
import numpy as np
CHUNK, EXT, CLIENTS = 8, 64, 2000                       # MiB, MiB, count
NIC = 3.125                                             # GB/s, 25 GbE
def code(N): return (4, 8) if N < 6 else (8, 12)
def groups(rng, N, n, count): return np.argsort(rng.random((count, N)), axis=1)[:, :n]
def run(N, size_gb, one_group, cache_gb, spread, dead=False, clients=CLIENTS, seed=1):
    """spread: client start times cover this many load times. 0 = together, within 1% of a load."""
    rng = np.random.default_rng(seed); k, n = code(N)
    chunks = int(size_gb*1e9/2**20/CHUNK); per = EXT//CHUNK
    alive = N-1 if dead else N                          # machine N-1 is the dead one
    n_ext = chunks//per+1
    pg = groups(rng, N, n, 1 if one_group else n_ext)
    if one_group: pg = np.repeat(pg, n_ext, 0)
    if dead: pg = np.take_along_axis(pg, np.argsort(pg == N-1, axis=1, kind='stable'), 1)   # dead shard last
    src = pg[:, :k]                                     # the k machines read from, per extent
    gw = rng.integers(0, alive, (clients, chunks))
    c = np.broadcast_to(np.arange(chunks), gw.shape)
    miss = np.ones(gw.shape, bool); tau = 0
    if cache_gb:
        t = rng.random((clients, 1))*max(spread, .01) + c/chunks
        key = (gw.astype(np.int64)*chunks+c).ravel(); order = np.lexsort((t.ravel(), key))
        ks, ts = key[order], t.ravel()[order]
        first = np.r_[True, ks[1:] != ks[:-1]]
        gap = np.where(first, np.inf, np.r_[0, np.diff(ts)])          # time since the chunk was last used here
        nxt = np.r_[gap[1:], np.inf]                                  # time until it is used again
        cap = cache_gb*1e9/2**20/CHUNK; span = 1+max(spread, .01)
        lo, hi = 0., span
        for _ in range(20):                             # tau = how long an unused chunk survives
            tau = (lo+hi)/2                             # chunks held = time-average over the run
            lo, hi = (tau, hi) if np.minimum(nxt, tau).sum()/alive/span < cap else (lo, tau)
        m = np.empty(ks.size, bool); m[order] = gap > lo; miss = m.reshape(gw.shape)
    out = np.bincount(gw.ravel(), minlength=N).astype(float)          # to clients, in chunks
    ext = np.broadcast_to(np.arange(chunks)//per, gw.shape)[miss]; g = gw[miss]
    fetch = np.bincount(ext, minlength=n_ext)                         # fetches per extent
    np.add.at(out, src, fetch[:, None]/k)
    own = src[ext] == g[:, None]                                      # own shard needs no network
    np.subtract.at(out, g, own.sum(1)/k)
    return clients*chunks/(N*out.max()), miss.mean()
if __name__ == '__main__':
    NS = (12, 16, 64, 100, 1000)
    print('Share of line rate that reaches clients. 16 GB model, 2,000 clients\n')
    print(f'{"design":58}' + ''.join(f'{N:>7}' for N in NS))
    rows = [('whole object in one placement group', dict(one_group=True, cache_gb=0, spread=0)),
            ('one group per 64 MiB', dict(one_group=False, cache_gb=0, spread=0)),
            ('same, 2 GB cache, clients start together', dict(one_group=False, cache_gb=2, spread=0)),
            ('same, 2 GB cache, starts spread over 1 load time', dict(one_group=False, cache_gb=2, spread=1)),
            ('same, 2 GB cache, starts spread over 10 load times', dict(one_group=False, cache_gb=2, spread=10)),
            ('what if: 1 load time, 8 GB cache', dict(one_group=False, cache_gb=8, spread=1)),
            ('what if: 1 load time, cache as large as the model', dict(one_group=False, cache_gb=17, spread=1))]
    for name, kw in rows:
        r = [run(N, 16, **kw) for N in NS]
        print(f'{name:58}' + ''.join(f'{x*100:6.0f}%' for x, _ in r) + ('   misses ' + ' '.join(f'{m*100:.0f}%' for _, m in r) if kw['cache_gb'] else ''))
    print('\nDelivered, GB/s for the cluster at 25 GbE (rows 1, 2, 3)')
    for i in (0, 1, 2): print(f'{rows[i][0]:58}' + ''.join(f'{run(N,16,**rows[i][1])[0]*N*NIC:7.0f}' for N in NS))
    print('\n160 GB model, one group per 64 MiB, no cache, 500 clients: ' + ', '.join(f'{N} machines {run(N,160,False,0,0,clients=500)[0]*100:.0f}%' for N in (16, 100, 1000)))
    print('\nWhat if blobs are smaller than 64 MiB? 16 GB model, no cache')
    for e in (64, 32, 16, 8):
        EXT = e; print(f'  {e:>2} MiB: ' + ', '.join(f'{N} machines {run(N,16,False,0,0,clients=1000)[0]*100:.0f}%' for N in (16, 64, 1000)))
    EXT = 64
    print('\nOne of 16 machines dead, share of healthy throughput')
    for i in (1, 2):
        a, b = run(16, 16, **rows[i][1])[0], run(16, 16, dead=True, **rows[i][1])[0]; print(f'  {rows[i][0]:56} {b/a*100:.0f}%')
    print('\nSeeds 1-5, 16 machines, rows 2 and 3: ' + '; '.join(' '.join(f'{run(16,16,seed=s,**rows[i][1])[0]*100:.0f}%' for s in range(1, 6)) for i in (1, 2)))
    # H3: checks for one hot key. One check in flight per gateway, 200 us per round trip (guess)
    print('\nFreshness checks per second for the hot key, one leader allows 1.3M (spike A2)')
    RTT = 200e-6
    for S, nm in ((8*2**20, '8 MiB ranges'), (27e3, '27 KB ranges')):
        for N in (16, 64):
            gets = N*NIC*1e9*.53/S
            print(f'  {nm}, {N} machines: {gets:>11,.0f} GET/s; unshared {gets/1.3e6*100:6.1f}% of the leader; shared at most {min(gets, N/RTT):>9,.0f}/s = {min(gets,N/RTT)/1.3e6*100:4.1f}%')
