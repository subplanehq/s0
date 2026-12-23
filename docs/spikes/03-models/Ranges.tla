------------------------------- MODULE Ranges -------------------------------
(* Part (b), key ranges: split, merge, and moving a range between two Raft
   groups, with unflushed writes, retry records and tables shared by ranges.

   Each group's log is taken as correct (Tables.tla), so its state changes in
   single steps. Control is a separate Raft group: map says which group owns a
   range and at which epoch, and holders[b] says which ranges may name blob b.
   Anything that touches both a group and control takes two steps, and an order
   sent by control (msgs) may arrive late and any number of times.

   Rules checked here:
   1. A range becomes a holder of a blob in control before any log lets it name it.
   2. A split or merge applies only if every table it shares was registered.
   3. A blob is deleted when its holder set is empty.
   4. To move: freeze in the old group, flush, then control alone decides who owns
      the next epoch. Cancelling is the same decision, for the old group.
   5. An owner takes each epoch at most once.                                     *)
EXTENDS Naturals, Integers, Sequences, FiniteSets
CONSTANTS Reqs, KeyOf, KindOf, MaxIds, MaxBlobs, MaxMoves, MaxCompact, Bug
VARIABLES grp, map, holders, blobs, prep, msgs, drops, seen, truth, applied, moves, comps, err
vars == <<grp, map, holders, blobs, prep, msgs, drops, seen, truth, applied, moves, comps, err>>
K == {1, 2}
G == {1, 2}
Ids == 1..MaxIds
None == -1
No == [on |-> FALSE, keys |-> {}, ep |-> 0, st |-> "none", refs |-> <<>>, mem |-> [k \in K |-> None], ses |-> {}]
NoPrep == [kind |-> "none", g |-> 0, src |-> {}, dst |-> <<>>, refs |-> {}]
Named(r) == {r.refs[i][1] : i \in 1..Len(r.refs)}
RECURSIVE Scan(_, _)
Scan(q, k) ==
   IF q = <<>> THEN 0
   ELSE LET b == blobs[Head(q)[1]] IN
        IF k \notin Head(q)[2] THEN Scan(Tail(q), k)
        ELSE IF ~b.alive THEN 99
        ELSE IF b.cont[k] = None THEN Scan(Tail(q), k) ELSE b.cont[k]
Get(r, k) == IF r.mem[k] # None THEN r.mem[k] ELSE Scan(r.refs, k)
Clip(q, ks) == SelectSeq([i \in 1..Len(q) |-> <<q[i][1], IF Bug = "bounds_not_kept" THEN q[i][2] ELSE q[i][2] \cap ks>>], LAMBDA x : x[2] # {})
RECURSIVE Newest(_)
Newest(s) == IF s = {} THEN <<>> ELSE LET m == CHOOSE m \in s : \A n \in s : m[1] >= n[1] IN <<m>> \o Newest(s \ {m})
Used == Cardinality({i \in Ids : map[i].g # 0})
Init ==
   /\ grp = [g \in G |-> [i \in Ids |-> IF g = 1 /\ i = 1
              THEN [on |-> TRUE, keys |-> K, ep |-> 1, st |-> "active", refs |-> <<>>, mem |-> [k \in K |-> None], ses |-> {}] ELSE No]]
   /\ map = [i \in Ids |-> IF i = 1 THEN [g |-> 1, ep |-> 1] ELSE [g |-> 0, ep |-> 0]]
   /\ holders = <<>> /\ blobs = <<>> /\ prep = NoPrep /\ msgs = {} /\ drops = {}
   /\ seen = [g \in G |-> [i \in Ids |-> IF g = 1 /\ i = 1 THEN 1 ELSE 0]]
   /\ truth = [k \in K |-> 0] /\ applied = {} /\ moves = 0 /\ comps = 0 /\ err = "ok"

(* A request, or a late copy of it, reaches any group that thinks it owns the key *)
Deliver(q, g, i) ==
   LET r == grp[g][i]  k == KeyOf[q]  v == IF KindOf[q] = "del" THEN 0 ELSE q IN
   /\ r.on /\ r.st = "active" /\ k \in r.keys /\ q \notin r.ses
   /\ grp' = [grp EXCEPT ![g][i].mem[k] = v, ![g][i].ses = @ \cup {q}]
   /\ truth' = [truth EXCEPT ![k] = v] /\ applied' = applied \cup {q}
   /\ err' = IF q \in applied THEN "applied twice" ELSE err
   /\ UNCHANGED <<map, holders, blobs, prep, msgs, drops, seen, moves, comps>>
Flush(g, i) ==
   LET r == grp[g][i] IN
   /\ r.on /\ Len(blobs) < MaxBlobs /\ \E k \in K : r.mem[k] # None
   /\ blobs' = Append(blobs, [alive |-> TRUE, cont |-> r.mem]) /\ holders' = Append(holders, {i})
   /\ grp' = [grp EXCEPT ![g][i].refs = <<<<Len(blobs) + 1, r.keys>>>> \o @, ![g][i].mem = [k \in K |-> None]]
   /\ UNCHANGED <<map, prep, msgs, drops, seen, truth, applied, moves, comps, err>>
Compact(g, i) ==
   LET r == grp[g][i]
       c == [k \in K |-> IF k \in r.keys /\ Scan(r.refs, k) # 0 THEN Scan(r.refs, k) ELSE None]
       empty == \A k \in K : c[k] = None IN
   /\ r.on /\ r.st = "active" /\ r.refs # <<>> /\ comps < MaxCompact /\ comps' = comps + 1 /\ Len(blobs) < MaxBlobs
   /\ \A k \in K : c[k] # 99
   /\ blobs' = LET bs == IF Bug = "owner_deletes_inputs" THEN [b \in 1..Len(blobs) |-> IF b \in Named(r) THEN [blobs[b] EXCEPT !.alive = FALSE] ELSE blobs[b]] ELSE blobs
               IN IF empty THEN bs ELSE Append(bs, [alive |-> TRUE, cont |-> c])
   /\ holders' = IF empty THEN holders ELSE Append(holders, {i})
   /\ grp' = [grp EXCEPT ![g][i].refs = IF empty THEN <<>> ELSE <<<<Len(blobs) + 1, r.keys>>>>]
   /\ drops' = drops \cup {<<b, i>> : b \in Named(r)}
   /\ UNCHANGED <<map, prep, msgs, seen, truth, applied, moves, err>>
Unhold(d) ==                            \* told to control only after the log entry that dropped the table
   /\ d \in drops /\ drops' = drops \ {d} /\ holders' = [holders EXCEPT ![d[1]] = @ \ {d[2]}]
   /\ UNCHANGED <<grp, map, blobs, prep, msgs, seen, truth, applied, moves, comps, err>>
Delete(b) ==
   /\ blobs[b].alive /\ holders[b] = {} /\ blobs' = [blobs EXCEPT ![b].alive = FALSE]
   /\ UNCHANGED <<grp, map, holders, prep, msgs, drops, seen, truth, applied, moves, comps, err>>

(* ---- split and merge: control registers the new ranges as holders, then the log applies ---- *)
Prepare(g) ==
   /\ prep = NoPrep
   /\ \E src \in SUBSET {i \in Ids : grp[g][i].on /\ grp[g][i].st = "active"} :
        LET n == IF Cardinality(src) = 1 THEN 2 ELSE 1
            rs == UNION {Named(grp[g][i]) : i \in src}
            dst == IF n = 2 THEN <<Used + 1, Used + 2>> ELSE <<Used + 1>> IN
        /\ (Cardinality(src) = 1 /\ \A i \in src : grp[g][i].keys = K) \/ Cardinality(src) = 2
        /\ Used + n <= MaxIds
        /\ prep' = [kind |-> IF n = 2 THEN "split" ELSE "merge", g |-> g, src |-> src, dst |-> dst, refs |-> rs]
        /\ map' = [i \in Ids |-> IF \E x \in 1..n : dst[x] = i THEN [g |-> g, ep |-> 1] ELSE map[i]]
        /\ holders' = IF Bug = "holders_added_late" THEN holders
                      ELSE [b \in 1..Len(holders) |-> IF b \in rs THEN holders[b] \cup {dst[x] : x \in 1..n} ELSE holders[b]]
   /\ UNCHANGED <<grp, blobs, msgs, drops, seen, truth, applied, moves, comps, err>>
Reprepare ==                            \* a flush came in between: register the new table too
   /\ prep.kind # "none" /\ LET rs == UNION {Named(grp[prep.g][i]) : i \in prep.src} IN
      /\ \A i \in prep.src : grp[prep.g][i].on
      /\ ~(rs \subseteq prep.refs) /\ prep' = [prep EXCEPT !.refs = @ \cup rs]
      /\ holders' = [b \in 1..Len(holders) |-> IF b \in rs \ prep.refs THEN holders[b] \cup {prep.dst[x] : x \in 1..Len(prep.dst)} ELSE holders[b]]
   /\ UNCHANGED <<grp, map, blobs, msgs, drops, seen, truth, applied, moves, comps, err>>
Reshape ==
   /\ prep.kind # "none" /\ LET g == prep.g  src == prep.src  rs == UNION {Named(grp[g][i]) : i \in src} IN
      /\ \A i \in src : grp[g][i].on /\ grp[g][i].st = "active"
      /\ rs \subseteq prep.refs \/ Bug \in {"new_table_not_registered", "holders_added_late"}
      /\ LET one == CHOOSE i \in src : TRUE  p == grp[g][one]
             part(ks) == [on |-> TRUE, keys |-> ks, ep |-> 1, st |-> "active", refs |-> Clip(p.refs, ks),
                          mem |-> [k \in K |-> IF k \in ks THEN p.mem[k] ELSE None], ses |-> IF Bug = "split_forgets_sessions" THEN {} ELSE p.ses]
             all == [on |-> TRUE, keys |-> K, ep |-> 1, st |-> "active",
                     refs |-> Newest(UNION {{grp[g][i].refs[x] : x \in 1..Len(grp[g][i].refs)} : i \in src}),
                     mem |-> [k \in K |-> LET o == CHOOSE i \in src : k \in grp[g][i].keys IN grp[g][o].mem[k]],
                     ses |-> UNION {grp[g][i].ses : i \in src}] IN
         grp' = [grp EXCEPT ![g] = [i \in Ids |-> IF i \in src THEN No
                    ELSE IF i = prep.dst[1] THEN (IF prep.kind = "split" THEN part({1}) ELSE all)
                    ELSE IF prep.kind = "split" /\ i = prep.dst[2] THEN part({2}) ELSE @[i]]]
      /\ seen' = [seen EXCEPT ![g] = [i \in Ids |-> IF \E x \in 1..Len(prep.dst) : prep.dst[x] = i THEN 1 ELSE @[i]]]
      /\ drops' = drops \cup {<<b, i>> : b \in rs, i \in src}
   /\ prep' = NoPrep /\ UNCHANGED <<map, holders, blobs, msgs, truth, applied, moves, comps, err>>

(* ---- move ---- *)
Freeze(g, i) ==
   /\ moves < MaxMoves /\ moves' = moves + 1 /\ grp[g][i].on /\ grp[g][i].st = "active" /\ i \notin prep.src
   /\ grp' = [grp EXCEPT ![g][i].st = IF Bug = "move_without_freeze" THEN "active" ELSE "frozen"]
   /\ UNCHANGED <<map, holders, blobs, prep, msgs, drops, seen, truth, applied, comps, err>>
Decide(g, i, to) ==                     \* one compare-and-swap in control: to = g means "cancelled"
   LET r == grp[g][i] IN
   /\ r.on /\ map[i] = [g |-> g, ep |-> r.ep] /\ moves > 0
   /\ r.st = "frozen" \/ (Bug = "move_without_freeze" /\ to # g)
   /\ (\A k \in K : r.mem[k] = None) \/ Bug = "move_forgets_unflushed" \/ to = g
   /\ map' = [map EXCEPT ![i] = [g |-> to, ep |-> r.ep + 1]]
   /\ msgs' = msgs \cup {[i |-> i, g |-> to, r |-> [r EXCEPT !.st = "active", !.ep = @ + 1,
                 !.mem = IF Bug = "move_forgets_unflushed" /\ to # g THEN [k \in K |-> None] ELSE @,
                 !.ses = IF Bug = "move_forgets_sessions" /\ to # g THEN {} ELSE @]]}
   /\ UNCHANGED <<grp, holders, blobs, prep, drops, seen, truth, applied, moves, comps, err>>
Install(m) ==                           \* the order may be late, or a repeat
   /\ m.r.ep > seen[m.g][m.i] \/ (Bug = "install_repeats" /\ ~grp[m.g][m.i].on) \/ (Bug = "install_repeats" /\ grp[m.g][m.i] # m.r)
   /\ grp' = [grp EXCEPT ![m.g][m.i] = m.r] /\ seen' = [seen EXCEPT ![m.g][m.i] = m.r.ep]
   /\ UNCHANGED <<map, holders, blobs, prep, msgs, drops, truth, applied, moves, comps, err>>
Leave(g, i) ==                          \* the old group hears it lost the range; its tables live on
   /\ grp[g][i].on /\ map[i].g # g /\ map[i].ep > grp[g][i].ep
   /\ grp' = [grp EXCEPT ![g][i] = No]
   /\ drops' = IF Bug = "old_group_frees_tables" THEN drops \cup {<<b, i>> : b \in Named(grp[g][i])} ELSE drops
   /\ UNCHANGED <<map, holders, blobs, prep, msgs, seen, truth, applied, moves, comps, err>>
Unfreeze(g, i) ==                       \* only in the bug: the old group gives up waiting by itself
   /\ Bug = "old_group_unfreezes_itself" /\ grp[g][i].on /\ grp[g][i].st = "frozen"
   /\ grp' = [grp EXCEPT ![g][i].st = "active"]
   /\ UNCHANGED <<map, holders, blobs, prep, msgs, drops, seen, truth, applied, moves, comps, err>>

Next == \/ Reprepare \/ Reshape \/ (\E d \in drops : Unhold(d)) \/ (\E b \in 1..Len(blobs) : Delete(b)) \/ (\E m \in msgs : Install(m))
        \/ \E g \in G : Prepare(g) \/ \E i \in Ids :
             \/ Flush(g, i) \/ Compact(g, i) \/ Freeze(g, i) \/ Leave(g, i) \/ Unfreeze(g, i)
             \/ (\E q \in Reqs : Deliver(q, g, i)) \/ (\E to \in G : Decide(g, i, to))
Spec == Init /\ [][Next]_vars

Owners(k) == {<<g, i>> \in G \X Ids : grp[g][i].on /\ grp[g][i].st = "active" /\ k \in grp[g][i].keys}
NoLostData == \A k \in K : \A o \in Owners(k) : Get(grp[o[1]][o[2]], k) # 99
Reads == \A k \in K : \A o \in Owners(k) : Get(grp[o[1]][o[2]], k) = truth[k]
OneOwner == \A k \in K : Cardinality(Owners(k)) <= 1
Once == err = "ok"
Never_MovedWithShared == ~(\E i \in Ids : i > 1 /\ grp[2][i].on /\ \E b \in Named(grp[2][i]) : \E j \in Ids : j # i /\ grp[1][j].on /\ b \in Named(grp[1][j]))
Never_MovedBack == ~(\E i \in Ids : grp[1][i].on /\ grp[1][i].ep = 3 /\ [i |-> i, g |-> 2, r |-> grp[2][i]] \notin msgs /\ \E m \in msgs : m.g = 2 /\ m.i = i)
Never_Merged == ~(\E i \in Ids : grp[1][i].on /\ i >= 4 /\ Cardinality(Named(grp[1][i])) >= 1)
=============================================================================
