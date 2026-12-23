"""Candidate section 2: a commit carries "a request nonce", and a dead session is "fenced in the
key's range log". Where do both live, and do they survive a delete and a split?
One key, one large-object PUT whose commit message the network or a retry may deliver twice,
one DELETE, one cleaner, one split.
nonce='record'  : the nonce is a field of the object record (report 03, fix 7)
nonce='session' : the range keeps applied commit numbers per session until that session is closed
split='tables'  : the child inherits tables only
split='all'     : the child also inherits fences and applied numbers"""
from common import explore, report
def run(nonce, split):
    # live record?, applied set, fenced, blob alive, copies in flight, ever applied, deleted(confirmed), deletes, splits, cleaner cleared, err
    init = (False, False, False, True, 2, False, False, 1, 1, False, None)
    def steps(s):
        rec, app, fen, blob, net, ever, dele, d, sp, clr, _ = s
        if net:
            dup = (rec if nonce == "record" else app)
            if fen or dup: yield ("commit copy arrives, refused or recognised", (rec, app, fen, blob, net-1, ever, dele, d, sp, clr, None))
            else:
                err = "DELETED OBJECT RETURNED" if ever and dele else "COMMIT POINTS AT DELETED BYTES" if not blob else None
                yield ("commit copy arrives and is applied", (True, True, fen, blob, net-1, True, dele, d, sp, clr, err))
        if d and rec: yield ("DELETE confirmed", (False, app, fen, blob, net, ever, True, d-1, sp, clr, None))
        if not fen: yield ("cleaner fences the session in the range", (rec, app, True, blob, net, ever, dele, d, sp, clr, None))
        if fen and not rec and not clr: yield ("cleaner finds no reference", (rec, app, fen, blob, net, ever, dele, d, sp, True, None))
        if clr and blob: yield ("cleaner deletes the blob", (rec, app, fen, False, net, ever, dele, d, sp, clr, None))
        if sp: yield ("range splits", (rec, app and split == "all", fen and split == "all", blob, net, ever, dele, d, sp-1, clr, None))
    return explore(init, steps, lambda s: s[-1])
if __name__ == "__main__":
    report("nonce kept in the object record", run("record", "all"))
    report("per-session numbers, split copies tables only", run("session", "tables"))
    report("per-session numbers, split copies fences and numbers", run("session", "all"))
