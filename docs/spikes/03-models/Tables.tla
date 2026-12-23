------------------------------- MODULE Tables -------------------------------
(* Part (b), one Raft group. The leader flushes and compacts tables into the
   blob store. Followers keep only recent writes in memory and never copy tables.

   clog is the quorum-confirmed log. Each replica r has applied clog[1..pos[r]],
   keeps log entries after base[r] on disk, and can restart from its checkpoint
   ck[r]. tail[r] is the part of r's log that is not confirmed. A deposed leader
   doesn't know it and goes on working. Raft is assumed to keep confirmed
   entries (see Raft.tla); a new leader may inherit any prefix of the old
   leader's tail.

   A blob is a table plus what it names in packs: cont is a set of
   <<key, value, pack>>. Value 0 is a tombstone. Packs are blobs too.           *)
EXTENDS Naturals, Sequences, FiniteSets
CONSTANTS Rep, Reqs, KeyOf, KindOf, MaxTerm, MaxBlobs, MaxFlush, MaxCompact, MaxRestart, MaxPower, Resend, Packs, Bug
VARIABLES clog, term, lt, rdy, tail, pos, base, ck, st, job, blobs, restarts, power, comps
vars == <<clog, term, lt, rdy, tail, pos, base, ck, st, job, blobs, restarts, power, comps>>
Keys == {KeyOf[q] : q \in Reqs}
Max(a, b) == IF a > b THEN a ELSE b
Range(q) == {q[i] : i \in 1..Len(q)}

(* ---- replica state: man = table ids, newest first; mem = <<key, value, index>> ---- *)
Empty == [man |-> <<>>, ver |-> 0, fl |-> 0, mem |-> {}, ses |-> {}, sesf |-> {}]
MemOf(s, k) == {m \in s.mem : m[1] = k}
Newest(ms) == CHOOSE m \in ms : \A n \in ms : m[3] >= n[3]
RECURSIVE Scan(_, _, _)
Scan(bs, q, k) ==                       \* newest table that has the key
   IF q = <<>> THEN 0
   ELSE LET b == bs[Head(q)] hit == {c \in b.cont : c[1] = k} IN
        IF b.st # "synced" THEN 99      \* 99 = the bytes are gone
        ELSE IF hit = {} THEN Scan(bs, Tail(q), k)
        ELSE LET c == CHOOSE c \in hit : TRUE IN IF c[3] # 0 /\ bs[c[3]].st # "synced" THEN 99 ELSE c[2]
Get(bs, s, k) == IF MemOf(s, k) # {} THEN Newest(MemOf(s, k))[2] ELSE Scan(bs, s.man, k)
MemOnly(s, k) == IF MemOf(s, k) # {} THEN Newest(MemOf(s, k))[2] ELSE 0
Refs(s) == Range(s.man) \cup UNION {{c[3] : c \in blobs[t].cont} \ {0} : t \in Range(s.man)}

(* ---- log entries. A write carries the leader's decision (ok), because a
        follower has no tables to judge a condition with ---- *)
Put(q) == KindOf[q] # "del"
ApplyE(s, e, i) ==
   CASE e.t = "noop" -> s
     [] e.t = "w" ->
          IF e.q \in s.ses THEN s
          ELSE LET ok == IF Bug = "follower_judges_condition" /\ KindOf[e.q] = "inm" THEN MemOnly(s, KeyOf[e.q]) = 0 ELSE e.ok
                   t == [s EXCEPT !.ses = @ \cup {e.q}] IN
               IF ok THEN [t EXCEPT !.mem = @ \cup {<<KeyOf[e.q], IF Put(e.q) THEN e.q ELSE 0, i>>}] ELSE t
     [] e.t = "edit" ->
          IF e.ver # s.ver /\ Bug # "no_version_check" THEN s
          ELSE LET keep == SelectSeq(s.man, LAMBDA x : x \notin e.rm)
                   at == Cardinality({j \in 1..Len(s.man) : s.man[j] \notin e.rm /\ \A x \in e.rm : \E n \in 1..Len(s.man) : s.man[n] = x /\ j < n})
                   new == IF e.add = 0 THEN <<>> ELSE <<e.add>>
                   man == SubSeq(keep, 1, at) \o new \o SubSeq(keep, at + 1, Len(keep)) IN
               IF e.fl > 0              \* flush: the table goes on top, and memory up to fl is dropped
               THEN [s EXCEPT !.man = new \o s.man, !.ver = @ + 1, !.fl = e.fl,
                       !.mem = IF Bug = "follower_drops_all_memory" THEN {} ELSE {m \in @ : m[3] > e.fl},
                       !.sesf = IF Bug = "sessions_as_of_edit" THEN s.ses ELSE IF Bug = "sessions_not_saved" THEN {} ELSE e.ses]
               ELSE [s EXCEPT !.man = man, !.ver = @ + 1]
RECURSIVE Fold(_, _, _, _)
Fold(s, q, i, n) == IF i > n THEN s ELSE Fold(ApplyE(s, q[i], i), q, i + 1, n)
Ckpt(s) == [man |-> s.man, ver |-> s.ver, fl |-> s.fl, mem |-> {}, ses |-> s.sesf, sesf |-> s.sesf]
Load(r, n) == Fold(ck[r], clog, Max(ck[r].fl, base[r]) + 1, n)
FullLog(r) == clog \o tail[r]           \* only used while r leads the newest term
Ahead(r) == Fold(st[r], FullLog(r), pos[r] + 1, Len(FullLog(r)))
IsCur(r) == lt[r] = term /\ lt[r] > 0

(* what clients were promised, straight from the confirmed log *)
RECURSIVE Truth(_, _)
Truth(k, n) == IF n = 0 THEN 0
   ELSE LET e == clog[n] IN
        IF e.t = "w" /\ KeyOf[e.q] = k /\ e.ok /\ ~\E j \in 1..(n-1) : clog[j].t = "w" /\ clog[j].q = e.q
        THEN (IF Put(e.q) THEN e.q ELSE 0) ELSE Truth(k, n - 1)

NoJob == [k |-> "none", b |-> 0, rm |-> {}, fl |-> 0, ver |-> 0, ses |-> {}, sent |-> FALSE]
Init ==
   /\ clog = <<>> /\ term = 1
   /\ lt = [r \in Rep |-> IF r = 1 THEN 1 ELSE 0] /\ rdy = [r \in Rep |-> r = 1]
   /\ tail = [r \in Rep |-> <<>>] /\ pos = [r \in Rep |-> 0] /\ base = [r \in Rep |-> 0]
   /\ ck = [r \in Rep |-> Empty] /\ st = [r \in Rep |-> Empty] /\ job = [r \in Rep |-> NoJob]
   /\ blobs = <<>> /\ restarts = 0 /\ power = 0 /\ comps = 0

(* ---- log ---- *)
InLog(q) == Cardinality({i \in 1..Len(FullLog(CHOOSE r \in Rep : IsCur(r))) : LET e == FullLog(CHOOSE r \in Rep : IsCur(r))[i] IN e.t = "w" /\ e.q = q})
Propose(r, q) ==
   /\ IsCur(r) /\ rdy[r] /\ Len(tail[r]) < 2 /\ InLog(q) < (IF Resend THEN 2 ELSE 1)
   /\ LET s == IF Bug = "condition_ignores_tail" THEN st[r] ELSE Ahead(r)
          v == Get(blobs, s, KeyOf[q]) IN
      /\ v # 99 \/ KindOf[q] # "inm"
      /\ q \in s.ses => \E i \in 1..Len(clog) : clog[i].t = "w" /\ clog[i].q = q    \* a resend, seen before
      /\ tail' = [tail EXCEPT ![r] = Append(@, [t |-> "w", q |-> q, ok |-> KindOf[q] # "inm" \/ v = 0])]
   /\ UNCHANGED <<clog, term, lt, rdy, pos, base, ck, st, job, blobs, restarts, power, comps>>
Commit(r) ==
   /\ IsCur(r) /\ tail[r] # <<>> /\ pos[r] = Len(clog)
   /\ LET e == Head(tail[r]) i == Len(clog) + 1 IN
      /\ clog' = Append(clog, e) /\ pos' = [pos EXCEPT ![r] = i] /\ st' = [st EXCEPT ![r] = ApplyE(@, e, i)]
      /\ rdy' = [rdy EXCEPT ![r] = @ \/ e.t = "noop"]
      /\ job' = IF e.t = "edit" /\ job[r].sent /\ e.add = job[r].b THEN [job EXCEPT ![r] = NoJob] ELSE job
   /\ tail' = [tail EXCEPT ![r] = Tail(@)]
   /\ UNCHANGED <<term, lt, base, ck, blobs, restarts, power, comps>>
Leader == CHOOSE r \in Rep : IsCur(r)
HasLeader == \E r \in Rep : IsCur(r)
Learn(r) ==                             \* a follower, or a deposed leader that hears of the new one
   /\ ~IsCur(r) /\ HasLeader /\ (pos[r] < Len(clog) \/ lt[r] > 0)
   /\ pos[r] >= base[Leader]
   /\ IF pos[r] < Len(clog) THEN pos' = [pos EXCEPT ![r] = @ + 1] /\ st' = [st EXCEPT ![r] = ApplyE(@, clog[pos[r] + 1], pos[r] + 1)]
      ELSE UNCHANGED <<pos, st>>
   /\ lt' = [lt EXCEPT ![r] = 0] /\ rdy' = [rdy EXCEPT ![r] = FALSE] /\ tail' = [tail EXCEPT ![r] = <<>>]
   /\ job' = IF Bug = "no_version_check" THEN job ELSE [job EXCEPT ![r] = NoJob]
   /\ UNCHANGED <<clog, term, base, ck, blobs, restarts, power, comps>>
Snapshot(r) ==                          \* the leader no longer has the entries r needs
   /\ ~IsCur(r) /\ HasLeader /\ pos[r] < base[Leader]
   /\ ck' = [ck EXCEPT ![r] = ck[Leader]] /\ base' = [base EXCEPT ![r] = ck[Leader].fl]
   /\ pos' = [pos EXCEPT ![r] = ck[Leader].fl] /\ st' = [st EXCEPT ![r] = ck[Leader]]
   /\ lt' = [lt EXCEPT ![r] = 0] /\ rdy' = [rdy EXCEPT ![r] = FALSE] /\ tail' = [tail EXCEPT ![r] = <<>>]
   /\ job' = [job EXCEPT ![r] = NoJob]
   /\ UNCHANGED <<clog, term, blobs, restarts, power, comps>>
Elect(r) ==
   /\ term < MaxTerm /\ term' = term + 1 /\ pos[r] >= base[r]
   /\ HasLeader => pos[r] >= base[Leader] \/ r = Leader
   /\ \E keep \in {<<>>} \cup UNION {{SubSeq(tail[x], 1, n) : n \in 1..Len(tail[x])} : x \in {y \in Rep : pos[y] = Len(clog)}} :
        tail' = [tail EXCEPT ![r] = keep \o <<[t |-> "noop"]>>]
   /\ lt' = [lt EXCEPT ![r] = term + 1] /\ rdy' = [rdy EXCEPT ![r] = Bug = "ready_before_noop"]
   /\ pos' = [pos EXCEPT ![r] = Len(clog)] /\ st' = [st EXCEPT ![r] = Fold(@, clog, pos[r] + 1, Len(clog))]
   /\ job' = IF Bug = "no_version_check" THEN job ELSE [job EXCEPT ![r] = NoJob]
   /\ UNCHANGED <<clog, base, ck, blobs, restarts, power, comps>>

(* ---- flush and compaction, in three steps: write the blob, propose, confirm ---- *)
NewBlob(r, c, k) == [st |-> IF Bug = "edit_before_sync" THEN "written" ELSE "synced", tm |-> lt[r], cont |-> c, pack |-> k]
StartFlush(r) ==
   /\ lt[r] > 0 /\ rdy[r] /\ job[r].k = "none" /\ Len(blobs) + (IF Packs THEN 2 ELSE 1) <= MaxBlobs
   /\ Cardinality({b \in 1..Len(blobs) : blobs[b].pack = "flush"}) < MaxFlush
   /\ LET s == IF Bug = "flush_unconfirmed" THEN Ahead(r) ELSE st[r]
          upto == IF Bug = "flush_unconfirmed" THEN Len(FullLog(r)) ELSE pos[r]
          p == IF Packs THEN Len(blobs) + 1 ELSE 0  b == Len(blobs) + (IF Packs THEN 2 ELSE 1)
          live == {Newest(MemOf(s, k)) : k \in {k \in Keys : MemOf(s, k) # {}}}
          c == {<<m[1], m[2], IF m[2] = 0 THEN 0 ELSE p>> : m \in live} IN
      /\ s.mem # {}
      /\ blobs' = blobs \o (IF Packs THEN <<NewBlob(r, {}, "pack")>> ELSE <<>>) \o <<NewBlob(r, c, "flush")>>
      /\ job' = [job EXCEPT ![r] = [k |-> "flush", b |-> b, rm |-> {}, fl |-> upto, ver |-> s.ver, ses |-> s.ses, sent |-> FALSE]]
   /\ UNCHANGED <<clog, term, lt, rdy, tail, pos, base, ck, st, restarts, power, comps>>
StartCompact(r) ==                      \* any run of neighbouring tables; a kept pack is not rewritten
   /\ lt[r] > 0 /\ rdy[r] /\ job[r].k = "none" /\ Len(blobs) < MaxBlobs /\ comps < MaxCompact /\ comps' = comps + 1
   /\ \E i, j \in 1..Len(st[r].man) :
        /\ i <= j
        /\ LET in == SubSeq(st[r].man, i, j)  oldest == j = Len(st[r].man)
               has(k) == \E t \in Range(in) : \E c \in blobs[t].cont : c[1] = k
               first(k) == in[CHOOSE n \in 1..Len(in) : (\E c \in blobs[in[n]].cont : c[1] = k) /\ \A m \in 1..(n-1) : ~\E c \in blobs[in[m]].cont : c[1] = k]
               ent(k) == CHOOSE c \in blobs[first(k)].cont : c[1] = k
               all == {ent(k) : k \in {k \in Keys : has(k)}}
               c == IF oldest \/ Bug = "partial_compaction_drops_tombstones" THEN {x \in all : x[2] # 0} ELSE all IN
           /\ \A t \in Range(in) : blobs[t].st = "synced"
           /\ i < j \/ c # blobs[in[1]].cont
           /\ blobs' = IF c = {} THEN blobs ELSE Append(blobs, NewBlob(r, c, "compact"))
           /\ job' = [job EXCEPT ![r] = [k |-> "compact", b |-> IF c = {} THEN 0 ELSE Len(blobs) + 1, rm |-> Range(in), fl |-> 0, ver |-> st[r].ver, ses |-> {}, sent |-> FALSE]]
   /\ UNCHANGED <<clog, term, lt, rdy, tail, pos, base, ck, st, restarts, power>>
SendEdit(r) ==
   /\ IsCur(r) /\ job[r].k # "none" /\ ~job[r].sent /\ Len(tail[r]) < 2 /\ (rdy[r] \/ Bug = "no_version_check")
   /\ tail' = [tail EXCEPT ![r] = Append(@, [t |-> "edit", add |-> job[r].b, rm |-> job[r].rm, fl |-> job[r].fl, ver |-> job[r].ver, ses |-> job[r].ses])]
   /\ job' = [job EXCEPT ![r].sent = TRUE]
   /\ UNCHANGED <<clog, term, lt, rdy, pos, base, ck, st, blobs, restarts, power, comps>>
Trim(r) ==                              \* save a checkpoint, then drop the log up to the last flush
   /\ LET to == IF Bug = "trim_by_applied" THEN pos[r] ELSE st[r].fl IN
      /\ to > base[r] /\ base' = [base EXCEPT ![r] = to]
      /\ ck' = [ck EXCEPT ![r] = Ckpt(st[r])]
   /\ UNCHANGED <<clog, term, lt, rdy, tail, pos, st, job, blobs, restarts, power, comps>>

(* ---- blob deletion. A leader whose own first entry is confirmed has seen every
        edit any earlier leader can still land, so its manifest is the judge ---- *)
Delete(r, b) ==
   /\ lt[r] > 0 /\ rdy[r] /\ blobs[b].st # "gone"
   /\ LET s == IF Bug = "delete_before_edit_confirmed" THEN (IF IsCur(r) THEN Ahead(r) ELSE st[r]) ELSE st[r]
          mine == IF job[r].k = "none" THEN {} ELSE {job[r].b, job[r].b - 1} IN
      /\ b \notin (IF Bug = "pack_dies_with_table" THEN Range(s.man) ELSE Refs(s))
      /\ IF Bug = "pack_dies_with_table" /\ blobs[b].pack = "pack" THEN blobs[b + 1].st = "gone" ELSE TRUE
      /\ blobs[b].tm < lt[r] \/ (blobs[b].tm = lt[r] /\ (b \notin mine \/ Bug = "deletes_own_work"))
   /\ blobs' = [blobs EXCEPT ![b].st = "gone"]
   /\ UNCHANGED <<clog, term, lt, rdy, tail, pos, base, ck, st, job, restarts, power, comps>>
WrongJudge(r, b) ==                     \* B7: asks "does any key name this blob?", which is never so for a table
   /\ Bug = "orphan_check_asks_keys" /\ lt[r] > blobs[b].tm /\ rdy[r] /\ blobs[b].st # "gone"
   /\ blobs' = [blobs EXCEPT ![b].st = "gone"]
   /\ UNCHANGED <<clog, term, lt, rdy, tail, pos, base, ck, st, job, restarts, power, comps>>
SyncBlob(b) == /\ blobs[b].st = "written" /\ blobs' = [blobs EXCEPT ![b].st = "synced"]
               /\ UNCHANGED <<clog, term, lt, rdy, tail, pos, base, ck, st, job, restarts, power, comps>>

(* ---- faults ---- *)
Restart(r) ==
   /\ restarts < MaxRestart /\ restarts' = restarts + 1
   /\ lt' = [lt EXCEPT ![r] = 0] /\ rdy' = [rdy EXCEPT ![r] = FALSE] /\ job' = [job EXCEPT ![r] = NoJob]
   /\ st' = [st EXCEPT ![r] = Load(r, pos[r])]
   /\ UNCHANGED <<clog, term, tail, pos, base, ck, blobs, power, comps>>
PowerCut ==
   /\ power < MaxPower /\ power' = power + 1
   /\ lt' = [r \in Rep |-> 0] /\ rdy' = [r \in Rep |-> FALSE] /\ job' = [r \in Rep |-> NoJob]
   /\ st' = [r \in Rep |-> Load(r, pos[r])]
   /\ blobs' = [b \in 1..Len(blobs) |-> IF blobs[b].st = "written" THEN [blobs[b] EXCEPT !.st = "gone"] ELSE blobs[b]]
   /\ UNCHANGED <<clog, term, tail, pos, base, ck, restarts, comps>>

Next == \/ PowerCut
        \/ \E r \in Rep : \/ Commit(r) \/ Learn(r) \/ Snapshot(r) \/ Elect(r) \/ StartFlush(r) \/ StartCompact(r)
                          \/ SendEdit(r) \/ Trim(r) \/ Restart(r) \/ \E q \in Reqs : HasLeader /\ Propose(r, q)
                          \/ \E b \in 1..Len(blobs) : Delete(r, b) \/ WrongJudge(r, b)
        \/ \E b \in 1..Len(blobs) : SyncBlob(b)
Spec == Init /\ [][Next]_vars

(* ---- promises ---- *)
Serving(r) == IsCur(r) /\ rdy[r] /\ pos[r] = Len(clog)
Reads == \A r \in Rep : Serving(r) => \A k \in Keys : Get(blobs, st[r], k) = Truth(k, Len(clog))
NoLostData == \A r \in Rep : Serving(r) => \A k \in Keys : Get(blobs, st[r], k) # 99     \* nothing named is gone
Conditions ==                           \* promise 4: each decision was right when its turn came
   \A i \in 1..Len(clog) : LET e == clog[i] IN
      (e.t = "w" /\ KindOf[e.q] = "inm" /\ ~\E j \in 1..(i-1) : clog[j].t = "w" /\ clog[j].q = e.q)
      => (e.ok <=> Truth(KeyOf[e.q], i - 1) = 0)
(* rare events *)
Never_InheritedEdit == ~(\E r \in Rep : Serving(r) /\ lt[r] > 1 /\ \E i \in 1..Len(clog) : clog[i].t = "edit" /\ i < Len(clog) /\ clog[i+1].t = "noop")
Never_OrphanDeleted == ~(\E b \in 1..Len(blobs) : blobs[b].st = "gone" /\ blobs[b].tm < term /\ ~\E i \in 1..Len(clog) : clog[i].t = "edit" /\ clog[i].add = b)
Never_SnapshotLeader == ~(\E r \in Rep : Serving(r) /\ r # 1 /\ ck[r].fl > 0 /\ st[r].mem # {} /\ Len(st[r].man) > 0 /\ restarts > 0)
Never_DeposedDeletes == ~(\E r \in Rep : lt[r] > 0 /\ lt[r] < term /\ rdy[r] /\ \E b \in 1..Len(blobs) : blobs[b].st = "gone" /\ \E x \in Rep : Serving(x) /\ lt[x] > lt[r])
=============================================================================
