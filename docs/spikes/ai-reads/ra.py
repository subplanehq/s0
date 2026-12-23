#!/usr/bin/env python3
"""Does Linux read-ahead explain A1's 4.7x disk reads?  Run as root: python3 ra.py FILE   (a file of 4 GB)
8,000 random ranges of 6 to 49 KB, page cache emptied before each mode, bytes counted by the kernel for this process."""
import os, random, sys
f = sys.argv[1]; size = os.path.getsize(f)
def go(name, advice, align):
    os.system('sync; echo 3 > /proc/sys/vm/drop_caches')
    fd = os.open(f, os.O_RDONLY)
    if advice is not None: os.posix_fadvise(fd, 0, 0, advice)
    r = random.Random(1); asked = 0
    def disk(): return int(next(l for l in open('/proc/self/io') if l.startswith('read_bytes')).split()[1])
    d0 = disk()
    for _ in range(8000):
        n = r.randrange(6*1024, 49*1024); o = r.randrange(0, size-65536); asked += n
        a = o//align*align; b = -(-(o+n)//align)*align
        if len(os.pread(fd, b-a, a)) != b-a: raise SystemExit('short read')
    print(f'{name:44} disk bytes / bytes asked = {(disk()-d0)/asked:.2f}'); os.close(fd)
go('Linux default', None, 1)
go('read-ahead off (POSIX_FADV_RANDOM)', os.POSIX_FADV_RANDOM, 1)
go('read-ahead off, whole 16 KiB checksum blocks', os.POSIX_FADV_RANDOM, 16384)
go('read-ahead off, whole 4 KiB checksum blocks', os.POSIX_FADV_RANDOM, 4096)
