"""Candidate section 3: "split/merge copies manifests, tables/packs are shared by reference until
rewritten" and "pack GC is part of the owner's own compaction".
Keys a, z. A blob stands for a table plus its pack. Each manifest update is one atomic control CAS,
and every log append is durable at once, so nothing here depends on the seal protocol.
Left out: levels (compaction is always full), owner crashes, partial compaction, unflushed tails.
delete='own'  : after its manifest swap, the owner deletes the inputs of its compaction
delete='refs' : a blob is deleted only when no manifest names it
clip          : a split narrows each table reference to the child's bounds, and a merge keeps that"""
from common import explore, report
K = "az"
def scan(refs, blobs, k):
    for b, lo, hi in refs:
        if lo <= k <= hi:
            alive, recs = blobs[b]
            if not alive: return "MISSING"
            d = dict(recs)
            if k in d: return d[k]
    return None                                  # tombstone is stored as None too
def run(delete, clip, writes=2, splits=1, merges=1, compactions=2):
    # ranges: ((lo,hi,refs),...); blobs: ((alive,records),...); pend: blobs waiting for deletion
    init = ((("a", "z", ((0, "a", "z"),)),), ((True, (("a", 1), ("z", 1))),), frozenset(),
            (1, 1), writes, splits, merges, compactions)
    def check(s):
        rs, bl, _, truth = s[:4]
        for i, k in enumerate(K):
            for lo, hi, refs in rs:
                if lo <= k <= hi:
                    v = scan(refs, bl, k)
                    if v == "MISSING": return f"CONFIRMED OBJECT LOST ({k})"
                    if v != truth[i]:
                        return f"DELETED OBJECT RETURNED ({k})" if truth[i] is None else f"WRONG VERSION ({k}: {v} not {truth[i]})"
    def steps(s):
        rs, bl, pend, truth, w, sp, mg, cp = s
        for ri, (lo, hi, refs) in enumerate(rs):
            def swap(new): return rs[:ri] + (new,) + rs[ri+1:]
            for i, k in enumerate(K):
                if w and lo <= k <= hi:
                    for v in ((len(bl) + 1), None):
                        if v is None and truth[i] is None: continue
                        t = list(truth); t[i] = v
                        yield (f"{'DELETE' if v is None else 'PUT'} {k} confirmed and flushed to blob {len(bl)}",
                            (swap((lo, hi, ((len(bl), lo, hi),) + refs)), bl + ((True, ((k, v),)),), pend, tuple(t), w-1, sp, mg, cp))
            if sp and lo != hi:
                f = lambda l, h: tuple((b, max(l, x), min(h, y)) for b, x, y in refs if max(l, x) <= min(h, y)) if clip else refs
                yield (f"split into [a] and [z]", (rs[:ri] + (("a", "a", f("a", "a")), ("z", "z", f("z", "z"))) + rs[ri+1:], bl, pend, truth, w, sp-1, mg, cp))
            if cp and refs:
                live = tuple((k, scan(refs, bl, k)) for k in K if lo <= k <= hi and scan(refs, bl, k) is not None)
                nr = ((len(bl), lo, hi),) if live else ()
                nb = bl + ((True, live),) if live else bl
                yield (f"range [{lo}-{hi}] compacts blobs {[r[0] for r in refs]}, drops tombstones, swaps manifest",
                    (swap((lo, hi, nr)), nb, pend | {r[0] for r in refs}, truth, w, sp, mg, cp-1))
        if mg and len(rs) == 2:
            allr = sorted(set(rs[0][2]) | set(rs[1][2]), key=lambda r: (-r[0], r[1]))   # newest first
            yield ("merge both ranges", ((("a", "z", tuple(allr)),), bl, pend, truth, w, sp, mg-1, cp))
        named = {r[0] for _, _, refs in rs for r in refs}
        for b in pend:
            if bl[b][0] and (delete == "own" or b not in named):
                yield (f"delete blob {b}", (rs, bl[:b] + ((False, bl[b][1]),) + bl[b+1:], pend, truth, w, sp, mg, cp))
    return explore(init, steps, check)
if __name__ == "__main__":
    report("owner deletes its inputs, references clipped", run("own", True))
    report("delete when unreferenced, references NOT clipped", run("refs", False))
    report("delete when unreferenced, references clipped", run("refs", True))
    report("same, deeper (2 writes, 2 splits, 2 merges, 2 compactions)", run("refs", True, 2, 2, 2, 2))
    report("same, deeper (3 writes, 1 split, 1 merge, 2 compactions)", run("refs", True, 3, 1, 1, 2))
