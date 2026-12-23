#!/usr/bin/env python3
"""CPU per byte and range cost for s0's AI paths.   Run: python3 budget.py
Arithmetic. M = measured (report 01, spike 2), J = guess (report 01 or 08), X = published by somebody else.
Speeds come from different machines, so read totals to about 30%."""
s = dict(recv=.089,      # M report 01, loopback
         send=.12,       # J report 01
         sendfile=.06,   # J storage to gateway; AIStore reports 0.09 s/GiB for a whole plain HTTP GET (X)
         rbuf=.10,       # J page cache read
         wdir=.05,       # M direct write
         crc32=1/7.12, crc32c=1/3.25, crc64=1/2.552, crc64c=1/10.1,   # M spike 2; crc32c report 01; crc64c is C
         md5=1/.624, md5x8=1/3.5, ec=1/6.622, sha=1/.43,              # M spike 2; md5x8, sha report 01
         tls=1/2.9, copy=.10)                                         # M report 01 AES-GCM; J copy
def show(t, parts):
    c = sum(k*s[n] for n, k in parts); print(f'  {t:52} {c:5.2f} core-s/GB  {1/c:5.2f} GB/s per core'); return c
print('GET, large objects, whole cluster, cores per GB')
g = [('sendfile', 1), ('recv', 1), ('send', 1)]
a = show('CRC32 checked once, at the gateway', g+[('crc32', 1)])
b = show('checked at storage and again at the gateway', g+[('crc32', 2), ('rbuf', 1)])
show('CRC32C instead', g+[('crc32c', 1)]); show('CRC64NVME instead', g+[('crc64', 1)])
c = show('CRC32 once, plus a TLS proxy on the machine', g+[('crc32', 1), ('recv', 1), ('send', 1), ('tls', 1)])
print(f'  One B200 on 3D-UNet, 6.3 GB/s: {6.3*a:.1f} cores plain, {6.3*c:.1f} with the TLS proxy. RustFS at 0.72 GB/s: {6.3/.721:.1f} (M, spike A1)')
print('\nPUT, large objects, 8+4')
p = [('recv', 1), ('crc32', 1), ('ec', 1), ('send', 1.5), ('recv', 1.5), ('wdir', 1.5)]
d = show('CRC32 + MD5 one stream', p+[('md5', 1)])
e = show('CRC32 + MD5 of 8 parts together in SIMD lanes', p+[('md5x8', 1)])
show('CRC32, no MD5', p); show('CRC32 + MD5 + SHA-256 (plain HTTP client)', p+[('md5', 1), ('sha', 1)])
print(f'  105 GiB checkpoint: {112.7*d:.0f} core-s with plain MD5, {112.7*e:.0f} with lanes, RustFS {112.7/.247:.0f} (M, spike A1)')
print('\nRanges of 6 to 49 KB (uniform) at random offsets, 128 KiB chunks')
import random; r = random.Random(1); N = 200000
for blk in (4, 16):
    B = blk*1024; asked = read = one = 0
    for _ in range(N):
        n = r.randrange(6*1024, 49*1024); o = r.randrange(1 << 26)
        x, y = o//B*B, -(-(o+n)//B)*B; asked += n; read += y-x; one += o//131072 == (o+n-1)//131072
    amp = read/asked
    print(f'  {blk:>2} KiB checksum blocks: {amp:.2f}x bytes read, {one/N*100:.0f}% touch one shard, '
          f'outgoing network {1+amp:.2f}x of client bytes, checksum space {4/B*100:.2f}%')
print('\nMedium objects, 115 KB, 8+4')
for t, sh, st in (('one 128 KiB chunk per shard (one data shard)', 1, 5), ('split into 8 equal shards', 8, 1.5)):
    cpu = 25 + sh*(10+3.5) + 115e3*a/1e3                # REQ 25 us, message 10 us, read 3.5 us (J, J, M)
    print(f'  {t:46} {st}x storage, {sh} disk reads per GET, {cpu:.0f} us CPU, {1e6/cpu:,.0f} GET/s per core')
print('\nHedged reads: a disk stalls a share p of the time, independently (guess)')
from math import comb
for p_ in (.01, .03, .05):
    late = p_*sum(comb(11, i)*p_**i*(1-p_)**(11-i) for i in range(4, 12))
    print(f'  p = {p_:.0%}: {p_:.0%} of chunk reads are late alone, {late:.1e} when the chunk can be rebuilt from any 8 of the other 11')
