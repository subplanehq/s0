"""Candidate section 5: the first byte is released after "the owner confirms it is still owner with
Qa replies (batched per machine pair)". Two ways to read that sentence that break promise 3.
Qw=3, Qa=2. O is the old owner, P the new one, which fences 2 replicas before it confirms v1."""
from common import explore, report
def fresh(rule):
    # fenced mask, replies in this round, round began after the read, read arrived, version at arrival, version now, err
    pc = lambda x: bin(x).count("1")
    def steps(s):
        f, rp, after, arr, va, vn, _ = s
        yield ("O starts a confirmation round (or sends an append)", (f, 0, arr, arr, va, vn, None))
        for i in range(3):
            if not f >> i & 1:
                yield (f"P fences replica {i}", (f | 1 << i, rp, after, arr, va, vn, None))
                if not rp >> i & 1: yield (f"replica {i} replies to O: not fenced", (f, rp | 1 << i, after, arr, va, vn, None))
        if pc(f) >= 2 and not vn: yield ("P takes over and confirms v1", (f, rp, after, arr, va, 1, None))
        if not arr: yield ("a GET reaches O, which reads v0", (f, rp, after, True, vn, vn, None))
        if arr and pc(rp) >= 2 and (rule == "any" or after):
            yield ("O has 2 replies and releases v0", (f, rp, after, arr, va, vn, "STALE READ" if va else None))
    return explore((0, 0, False, False, 0, 0, None), steps, lambda s: s[-1])
def dirty(rule):
    # replicas holding O's new entry v1 (O itself is replica 0), fenced mask, O alive, value O returned, err
    def steps(s):
        h, f, up, got, _ = s
        for i in range(3):
            if up and not f >> i & 1 and not h >> i & 1: yield (f"v1 is synced on replica {i}", (h | 1 << i, f, up, got, None))
            if (i or up) and not f >> i & 1: yield (f"P fences replica {i}", (h, f | 1 << i, up, got, None))
        if up and bin(7 & ~f).count("1") >= 2 and h & 1 and (rule == "owner" or bin(h).count("1") >= 2) and got is None:
            yield ("O has v1 in memory, confirms ownership with 2 replies, returns v1", (h, f, up, 1, None))
        if up: yield ("O's machine is lost", (h, f, False, got, None))
        if bin(f).count("1") >= 2 and not (h & f):
            yield ("P finds no v1 on its 2 fenced replicas, closes the log, serves v0", (h, f, up, got, "VALUE SEEN BY A READER VANISHED" if got else None))
    return explore((0, 0, True, None, None), steps, lambda s: s[-1])
def corrupt(Qw, rule):
    """One confirmed entry on Qa replicas, one machine dead, one copy with a flipped bit."""
    from itertools import combinations
    Qa = Qw - 1; worst = None
    for hold in combinations(range(Qw), Qa):
        for dead in range(Qw):
            for bad in hold:
                good = [i for i in hold if i not in (dead, bad)]
                no = [i for i in range(Qw) if i != dead and (i not in hold or (i == bad and rule == "absent"))]
                if len(no) >= 2 and good: worst = (hold, dead, bad, good)
    return worst
if __name__ == "__main__":
    report("any Qa replies count, even to a round begun before the read", fresh("any"))
    report("only a round begun after the read arrived counts", fresh("after"))
    report("release checks ownership only", dirty("owner"))
    report("release also waits until the record read is confirmed", dirty("record"))
    for Qw in (3, 4, 5):
        for rule in ("absent", "unknown"):
            w = corrupt(Qw, rule)
            print(f"log {Qw}/{Qw-1}, a corrupt copy counts as {rule}: " + (f"TRUNCATES A CONFIRMED ENTRY (held by {w[0]}, {w[1]} dead, {w[2]} corrupt, good copies left on {w[3]})" if w else "never truncates while a good copy is left"))
