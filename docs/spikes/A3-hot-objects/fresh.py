#!/usr/bin/env python3
"""Spike A3, freshness: can many reads of one key share a check with the leader and never be stale?
Explores every reachable state, breadth first.   Run: python3 fresh.py

One key, one gateway, one leader change. Versions are 0, 1, 2...; a delete is just another version.
  arrive   a GET arrives. Its floor is the newest version confirmed by then. It joins the waiting batch
  send     if no check is in flight, the whole waiting batch goes out as ONE check
  judge    the leader answers with its current version. A deposed leader can't confirm itself, so it refuses
  deliver  each GET of the batch learns the version and may now release bytes
  bytes    taken from the gateway cache (looked up by blob ID) or from storage
A read is wrong if it returns bytes older than its floor, or bytes that don't match the version it was told."""
from collections import deque
import sys
BUGS = {
 'none': 'the real rule',
 'join_inflight': 'a GET joins a check that was sent before it arrived',
 'reuse_answer': 'a GET trusts the last answer without a new check',
 'cache_by_key': 'cached bytes are looked up by key, not blob ID',
 'old_leader': 'a deposed leader answers without a quorum',
 'reuse_blob_id': 'a new version reuses a freed blob ID',
 'release_early': 'bytes from the cached location go out before the check returns',
}
def explore(bug, G, W):
    blob = (lambda v: v % 2) if bug == 'reuse_blob_id' else (lambda v: v)
    # cur, old leader's view (-1 = no change yet), gets, check, last answer, cached location, cache
    # get: None | ('wait',floor) | ('sent',floor) | ('told',floor,v) | 'done';  check: None | ('out',to_old) | ('ans',v)
    s0 = (0, -1, (None,)*G, None, -1, -1, frozenset())
    seen = {s0: None}; q = deque([s0]); n = 0
    def path(s):
        p = []
        while seen[s]: s, a = seen[s]; p.append(a)
        return p[::-1]
    while q:
        s = q.popleft(); cur, old, gets, chk, last, loc, cache = s; out = []; bad = None
        def setg(i, x, g=gets): return g[:i]+(x,)+g[i+1:]
        def ret(i, floor, v, name):                  # hand out bytes for version v
            nonlocal bad
            c = dict(cache); k = 'key' if bug == 'cache_by_key' else blob(v)
            if k in c: got = c[k]
            else:
                live = {blob(cur): cur}              # overwritten blobs are freed at once, the hardest case
                if blob(v) not in live:              # visible failure: the GET starts again
                    out.append((f'{name}: blob gone, retry', (cur, old, setg(i, ('wait', floor)), chk, last, loc, cache))); return
                got = live[blob(v)]; c[k] = got
            if got < floor or (got != v and got < cur): bad = f'{name}: GET {i} returned version {got}, floor {floor}, told {v}'
            out.append((f'{name}: GET {i} returns {got}', (cur, old, setg(i, 'done'), chk, last, v, frozenset(c.items()))))
        if cur < W: out.append((f'write {cur+1} confirmed', (cur+1, old, gets, chk, last, loc, cache)))
        if old < 0: out.append(('leader change', (cur, cur, gets, chk, last, loc, cache)))
        for i, g in enumerate(gets):
            if g is None:
                if bug == 'reuse_answer' and last >= 0: new = ('told', cur, last)
                elif bug == 'join_inflight' and chk: new = ('sent', cur)
                else: new = ('wait', cur)
                out.append((f'GET {i} arrives', (cur, old, setg(i, new), chk, last, loc, cache)))
            elif g[0] == 'told': ret(i, g[1], g[2], 'bytes')
            elif g[0] in ('wait', 'sent') and bug == 'release_early' and loc >= 0: ret(i, g[1], loc, 'early')
            if bad: break
        if not bad:
            if chk is None and any(g and g[0] == 'wait' for g in gets):
                sent = tuple(('sent', g[1]) if g and g[0] == 'wait' else g for g in gets)
                out.append(('check sent', (cur, old, sent, ('out', 0), last, loc, cache)))
                if old >= 0: out.append(('check sent to old leader', (cur, old, sent, ('out', 1), last, loc, cache)))
            if chk and chk[0] == 'out':
                if not chk[1]: out.append(('leader answers', (cur, old, gets, ('ans', cur), last, loc, cache)))
                elif bug == 'old_leader': out.append(('old leader answers', (cur, old, gets, ('ans', old), last, loc, cache)))
                else: out.append(('old leader refuses', (cur, old, tuple(('wait', g[1]) if g and g[0] == 'sent' else g for g in gets), None, last, loc, cache)))
            if chk and chk[0] == 'ans':
                out.append(('answer arrives', (cur, old, tuple(('told', g[1], chk[1]) if g and g[0] == 'sent' else g for g in gets), None, chk[1], loc, cache)))
        for a, t in out:
            t = t[:2]+(tuple(sorted(t[2], key=repr)),)+t[3:]   # GETs are interchangeable
            if t not in seen: seen[t] = (s, a); q.append(t)
        if bad: return len(seen), path(s)+[bad]
    return len(seen), None
if __name__ == '__main__':
    fail = 0
    for b, what in BUGS.items():
        G, W = (4, 3) if b == 'none' else (3, 3)
        n, p = explore(b, G, W)
        print(f'{b:14} {what}\n    {G} GETs, {W} writes, {n:,} states: ' + ('no wrong read' if p is None else f'CAUGHT in {len(p)} steps: ' + ' > '.join(p)))
        fail |= (p is None) != (b == 'none')
    sys.exit(fail)
