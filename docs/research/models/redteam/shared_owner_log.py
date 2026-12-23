"""Candidate section 1.3: one quorum log per MACHINE, shared by all ranges it owns, with ownership
kept per RANGE in control. The seal protocol itself is assumed perfect: an append to an unfenced
segment is atomically confirmed, and a takeover fences and closes atomically.
Machines O and P, ranges A and B.
reopen='blind'   : a fenced or full log segment is replaced without control rechecking ownership
reopen='name'    : at open, the machine drops ranges whose recorded owner is another machine
reopen='epoch'   : at open, it drops ranges whose recorded (owner, epoch) is not the one it took over
trim='local'     : the log's writer trims a segment once the ranges IT owns are flushed
trim='control'   : a segment is trimmed only when every range with records in it is flushed"""
from common import explore, report
N = "OP"; R = "AB"
def run(reopen, trim, writes=2, moves=2, segs=4, crashes=1, flushes=2, crashers=(0, 1)):
    # seg = (writer, open, trimmed, records); mach = (up, epoch believed per range or 0, mem(A,B), current segment)
    # own = ((owner, epoch) per range)
    init = (((0, 1), (0, 1)), (0, 0), ((0, True, False, ()), (1, True, False, ())),
            ((True, (1, 1), (0, 0), 0), (True, (0, 0), (0, 0), 1)), (0, 0), (0, 0), writes, moves, crashes, flushes, None)
    def rep(t, i, v): return t[:i] + (v,) + t[i+1:]
    def check(s): return s[-1]
    def steps(s):
        own, man, sg, mc, truth, src, w, mv, cr, fl, _ = s
        for m in (0, 1):
            up, bel, mem, cur = mc[m]
            if not up: continue
            live = sg[cur][1]
            for r in (0, 1):
                if bel[r] and live:
                    if mem[r] != truth[r]:
                        bad = "CONFIRMED WRITE LOST" if own[r] == (m, bel[r]) else "STALE READ"
                        yield (f"{N[m]} serves a read of {R[r]}: returns v{mem[r]}, last confirmed is v{truth[r]}", (own, man, sg, mc, truth, src, w, mv, cr, fl, bad))
                    elif w:
                        v = truth[r] + 1
                        yield (f"{N[m]} appends {R[r]}=v{v} to segment {cur}, quorum synced, client told 200",
                            (own, man, rep(sg, cur, (sg[cur][0], True, sg[cur][2], sg[cur][3] + ((r, v),))), rep(mc, m, (up, bel, rep(mem, r, v), cur)), rep(truth, r, v), src, w-1, mv, cr, fl, None))
                # manifest update: control accepts it only from the recorded owner
                if fl and bel[r] and own[r] == (m, bel[r]) and mem[r] > man[r]:
                    yield (f"{N[m]} flushes {R[r]}, manifest now at v{mem[r]}", (own, rep(man, r, mem[r]), sg, mc, truth, src, w, mv, cr, fl-1, None))
                # takeover by the recorded owner: fence the previous owner's segments, replay
                if own[r][0] == m and bel[r] != own[r][1] and (not bel[r] or reopen == 'epoch'):
                    p = src[r]
                    s2 = tuple((a, False if a == p and p != m else o, t, e) for a, o, t, e in sg)
                    v = max([man[r]] + [x for a, o, t, e in s2 if not t for q, x in e if q == r])
                    yield (f"{N[m]} takes over {R[r]}: fences and closes {N[p]}'s log, replays, sees v{v}",
                        (own, man, s2, rep(mc, m, (up, rep(bel, r, own[r][1]), rep(mem, r, v), cur)), truth, rep(src, r, m), w, mv, cr, fl, None))
            name = tuple(bel[r] if own[r][0] == m else 0 for r in (0, 1))
            epoch = tuple(bel[r] if own[r] == (m, bel[r]) else 0 for r in (0, 1))
            if len(sg) < segs:
                nb = {"blind": bel, "name": name, "epoch": epoch}[reopen]
                yield (f"{N[m]} opens segment {len(sg)} through control", (own, man, rep(sg, cur, (sg[cur][0], False) + sg[cur][2:]) + ((m, True, False, ()),),
                    rep(mc, m, (up, nb, mem, len(sg))), truth, src, w, mv, cr, fl, None))
            nb = epoch if reopen == 'epoch' else name
            if nb != bel: yield (f"{N[m]} learns it no longer owns a range and drops it", (own, man, sg, rep(mc, m, (up, nb, mem, cur)), truth, src, w, mv, cr, fl, None))
            for i, (a, o, t, e) in enumerate(sg):
                if a == m and not o and not t and e:
                    rel = [q for q in (0, 1) if trim == "control" or bel[q]]
                    if all(x <= man[q] for q, x in e if q in rel):
                        yield (f"{N[m]} trims segment {i}", (own, man, rep(sg, i, (a, o, True, e)), mc, truth, src, w, mv, cr, fl, None))
            if cr and m in crashers: yield (f"{N[m]} crashes and restarts with empty memory", (own, man, sg, rep(mc, m, (True, (0, 0), (0, 0), cur)), truth, src, w, mv, cr-1, fl, None))
        if mv:
            for r in (0, 1):
                if src[r] == own[r][0] or moves > 2:
                    yield (f"control moves {R[r]} to {N[1-own[r][0]]} at epoch {own[r][1]+1}", (rep(own, r, (1-own[r][0], own[r][1]+1)), man, sg, mc, truth, src, w, mv-1, cr, fl, None))
    return explore(init, steps, check)
if __name__ == "__main__":
    report("segment reopened without an ownership check", run("blind", "control"))
    report("ownership checked by machine name only", run("name", "control"))
    report("writer trims by its own ranges (only P may crash)", run("epoch", "local", crashers=(1,)))
    report("epoch checked at open, trim decided over all ranges", run("epoch", "control"))
    report("same, 3 writes, 5 segments", run("epoch", "control", 3, 2, 5))
