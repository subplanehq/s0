------------------------------- MODULE Commit -------------------------------
(* Part (a). One key: PUT, If-None-Match PUT, DELETE and one multipart upload,
   with lost replies, duplicated commit messages, client retries through a second
   gateway, stalled gateways, power cuts, leader changes and orphan cleanup.

   The key's Raft log is an ordered state machine. S is the state after the last
   quorum-confirmed entry. tail holds entries that only the leader has: a leader
   change may drop any suffix of it. Raft itself is assumed (see Raft.tla).

   Attempt <<o,i>> is try i of client request o. Try i goes through gateway
   session i and writes its own blob, so an attempt also names its blob.
   A gateway that crashes is a gateway that takes no more steps.                *)
EXTENDS Naturals, Sequences, FiniteSets
CONSTANTS Ops, KindOf, ReqId, MaxTail, MaxPower, Reads, Bug
VARIABLES S, tail, blob, pc, cst, arg, seen, doomed, power, rd, cnt, err
vars == <<S, tail, blob, pc, cst, arg, seen, doomed, power, rd, cnt, err>>

Nil == <<0, 0>>
Tries == {1, 2}
Sess == Tries
Att == Ops \X Tries
K(a) == KindOf[a[1]]
HasBlob(a) == K(a) \in {"put", "inm", "part1", "part2"}

(* ---- the key range's state machine ---- *)
Refs(s) == {s.obj, s.part[1], s.part[2]} \ {Nil}
RefsKeyOnly(s) == {s.obj} \ {Nil}
Known(s, a) == s.done[a] # "none"
Finish(s, a, res) ==
   [s EXCEPT !.done[a] = IF Bug = "refusal_not_remembered" /\ res # "ok" THEN "none"
                          ELSE IF Bug = "nonce_in_record" THEN "none" ELSE res,
             !.req[a[1]] = IF ReqId THEN <<res, a>> ELSE @]
Refuse(s, a, res) ==                    \* a definite no: the attempt's blob is garbage
   LET t == Finish(s, a, res) IN IF HasBlob(a) THEN [t EXCEPT !.garb = @ \cup {a}] ELSE t
Free(s, bs) == [s EXCEPT !.garb = @ \cup (bs \ {Nil})]
SetObj(s, v) == [Free(s, {s.obj}) EXCEPT !.obj = v]

Effect(s, a, g) ==                      \* first arrival of this request; g = blob named by Complete
   CASE K(a) = "put" -> Finish(SetObj(s, a), a, "ok")
     [] K(a) = "inm" -> IF s.obj = Nil THEN Finish(SetObj(s, a), a, "ok") ELSE Refuse(s, a, "cond")
     [] K(a) = "del" -> Finish(SetObj(s, Nil), a, "ok")
     [] K(a) \in {"part1", "part2"} ->
          LET n == IF K(a) = "part1" THEN 1 ELSE 2 IN
          IF s.up = "open" \/ (Bug = "late_part_accepted" /\ s.up = "done")
          THEN Finish([Free(s, {s.part[n]}) EXCEPT !.part[n] = a], a, "ok")
          ELSE Refuse(s, a, "nosuch")
     [] K(a) = "complete" ->
          IF s.up # "open" THEN Finish(s, a, "nosuch")
          ELSE IF s.part[1] # g /\ Bug # "complete_trusts_gateway" THEN Finish(s, a, "badpart")
          ELSE LET t == [Free(SetObj(s, g), {s.part[2]}) EXCEPT !.up = "done",
                          !.part = IF Bug = "late_part_accepted" THEN [@ EXCEPT ![2] = Nil] ELSE <<Nil, Nil>>]
               IN Finish(t, a, "ok")
     [] K(a) = "abort" ->
          IF s.up = "open" THEN Finish([Free(s, {s.part[1], s.part[2]}) EXCEPT !.up = "aborted", !.part = <<Nil, Nil>>], a, "ok")
          ELSE IF Bug = "losing_abort_frees_parts" /\ s.up = "done" /\ s.obj # Nil /\ K(s.obj) = "part1"
          THEN Finish(Free(s, {s.obj}), a, "nosuch") ELSE Finish(s, a, "nosuch")

IsDup(s, a) == IF Bug = "nonce_in_record" THEN s.obj = a ELSE Known(s, a)
Apply(s, c) ==
   IF c.t = "fence"                     \* refuse the session for good, then forget its results
   THEN [s EXCEPT !.fenced = @ \cup {c.s}, !.done = [a \in Att |-> IF a[2] = c.s THEN "none" ELSE @[a]]]
   ELSE LET a == c.a IN
        IF IsDup(s, a) THEN (IF Bug = "duplicate_frees_blob" /\ HasBlob(a) THEN Free(s, {a}) ELSE s)
        ELSE IF a[2] \in s.fenced
        THEN (IF Bug = "fenced_reply_frees_blob" /\ HasBlob(a) THEN Free(s, {a}) ELSE s)
        ELSE IF ReqId /\ s.req[a[1]][1] # "none"
        THEN LET t == [s EXCEPT !.done[a] = s.req[a[1]][1]]
             IN IF HasBlob(a) THEN [t EXCEPT !.garb = @ \cup {a}] ELSE t
        ELSE Effect(s, a, c.g)
Took(s, c) == \* did this entry change what clients see, on behalf of request a?
   c.t = "commit" /\ ~IsDup(s, c.a) /\ c.a[2] \notin s.fenced /\ (ReqId => s.req[c.a[1]][1] = "none")
   /\ LET t == Effect(s, c.a, c.g) IN
      \/ K(c.a) \in {"put", "del"}
      \/ K(c.a) \in {"part1", "part2"} /\ c.a \in Refs(t)
      \/ K(c.a) = "inm" /\ t.obj = c.a
      \/ K(c.a) \in {"complete", "abort"} /\ t.up # s.up
RECURSIVE Fold(_, _)
Fold(s, q) == IF q = <<>> THEN s ELSE Fold(Apply(s, Head(q)), Tail(q))
Tentative == Fold(S, tail)

Init ==
   /\ S = [obj |-> Nil, up |-> "open", part |-> <<Nil, Nil>>, done |-> [a \in Att |-> "none"],
           req |-> [o \in Ops |-> <<"none", Nil>>], fenced |-> {}, garb |-> {}]
   /\ tail = <<>> /\ blob = [a \in Att |-> "none"] /\ pc = [a \in Att |-> "idle"]
   /\ cst = [o \in Ops |-> "idle"] /\ arg = [o \in Ops |-> Nil] /\ seen = [o \in Ops |-> Nil]
   /\ doomed = {} /\ power = 0 /\ rd = [st |-> "idle", loc |-> Nil, vals |-> {}]
   /\ cnt = [a \in Att |-> 0] /\ err = "ok"

(* ---- client and gateway ---- *)
Start(o) ==
   /\ cst[o] = "idle" /\ cst' = [cst EXCEPT ![o] = "wait1"]
   /\ IF KindOf[o] = "complete"         \* names the ETag of a part it knows was stored
      THEN \E p \in Ops : KindOf[p] = "part1" /\ cst[p] = "ok" /\ arg' = [arg EXCEPT ![o] = seen[p]]
      ELSE arg' = arg
   /\ pc' = [pc EXCEPT ![<<o, 1>>] = IF HasBlob(<<o, 1>>) THEN "writing" ELSE "synced"]
   /\ blob' = [blob EXCEPT ![<<o, 1>>] = IF HasBlob(<<o, 1>>) THEN "written" ELSE @]
   /\ UNCHANGED <<S, tail, seen, doomed, power, rd, cnt, err>>
Retry(o) ==                             \* the reply is late or lost: the client tries another gateway
   /\ cst[o] = "wait1" /\ cst' = [cst EXCEPT ![o] = "wait2"]
   /\ pc' = [pc EXCEPT ![<<o, 2>>] = IF HasBlob(<<o, 2>>) THEN "writing" ELSE "synced"]
   /\ blob' = [blob EXCEPT ![<<o, 2>>] = IF HasBlob(<<o, 2>>) THEN "written" ELSE @]
   /\ UNCHANGED <<S, tail, arg, seen, doomed, power, rd, cnt, err>>
Sync(a) ==
   /\ pc[a] = "writing" /\ pc' = [pc EXCEPT ![a] = "synced"]
   /\ IF Bug = "ack_before_sync" THEN blob' = blob
      ELSE blob[a] = "written" /\ blob' = [blob EXCEPT ![a] = "synced"]
   /\ UNCHANGED <<S, tail, cst, arg, seen, doomed, power, rd, cnt, err>>
LateSync(a) == /\ Bug = "ack_before_sync" /\ blob[a] = "written" /\ blob' = [blob EXCEPT ![a] = "synced"]
               /\ UNCHANGED <<S, tail, pc, cst, arg, seen, doomed, power, rd, cnt, err>>
Send(a) == /\ pc[a] = "synced" /\ pc' = [pc EXCEPT ![a] = "sent"]    \* from now on it may arrive any number of times
           /\ UNCHANGED <<S, tail, blob, cst, arg, seen, doomed, power, rd, cnt, err>>
Cmd(a) == [t |-> "commit", a |-> a, g |-> arg[a[1]], s |-> 0]
Arrive(a) == /\ pc[a] = "sent" /\ Len(tail) < MaxTail /\ Apply(Tentative, Cmd(a)) # Tentative
             /\ tail' = Append(tail, Cmd(a))
             /\ UNCHANGED <<S, blob, pc, cst, arg, seen, doomed, power, rd, cnt, err>>
Reply(a) ==
   LET o == a[1]  st == IF Bug = "reply_before_quorum" THEN Tentative ELSE S
       r == IF Bug = "nonce_in_record" THEN (IF cnt[a] > 0 THEN "ok" ELSE "none") ELSE st.done[a] IN
   /\ cst[o] = (IF a[2] = 1 THEN "wait1" ELSE "wait2") /\ pc[a] = "sent" /\ r # "none"
   /\ cst' = [cst EXCEPT ![o] = IF r = "ok" THEN "ok" ELSE "no"]
   /\ seen' = [seen EXCEPT ![o] = IF ReqId THEN st.req[o][2] ELSE a]
   /\ UNCHANGED <<S, tail, blob, pc, arg, doomed, power, rd, cnt, err>>
TimeoutSaysNo(o) ==                     \* only in the bug: "unknown" reported as "it did not happen"
   /\ Bug = "timeout_means_no" /\ cst[o] = "wait2" /\ cst' = [cst EXCEPT ![o] = "no"]
   /\ UNCHANGED <<S, tail, blob, pc, arg, seen, doomed, power, rd, cnt, err>>

(* ---- the log ---- *)
Commit ==
   /\ tail # <<>> /\ LET c == Head(tail) t == Apply(S, c) IN
      /\ S' = t /\ tail' = Tail(tail)
      /\ cnt' = IF Took(S, c) THEN [cnt EXCEPT ![c.a] = @ + 1] ELSE cnt
      /\ rd' = IF rd.st \in {"look", "fetch"} THEN [rd EXCEPT !.vals = @ \cup {t.obj}] ELSE rd
   /\ UNCHANGED <<blob, pc, cst, arg, seen, doomed, power, err>>
LeaderChange == /\ tail # <<>> /\ tail' = SubSeq(tail, 1, Len(tail) - 1)
                /\ UNCHANGED <<S, blob, pc, cst, arg, seen, doomed, power, rd, cnt, err>>
PowerCut == /\ power < MaxPower /\ power' = power + 1
            /\ \E n \in 0..Len(tail) : tail' = SubSeq(tail, 1, n)
            /\ blob' = [a \in Att |-> IF blob[a] = "written" THEN "gone" ELSE blob[a]]
            /\ UNCHANGED <<S, pc, cst, arg, seen, doomed, rd, cnt, err>>

(* ---- cleanup. Clocks only choose when, so it may start at any moment ---- *)
View == IF Bug \in {"fence_in_memory", "delete_before_quorum"} THEN Tentative ELSE S
Fence(s) == /\ s \notin Tentative.fenced /\ Len(tail) < MaxTail
            /\ tail' = Append(tail, [t |-> "fence", s |-> s, a |-> Nil, g |-> Nil])
            /\ UNCHANGED <<S, blob, pc, cst, arg, seen, doomed, power, rd, cnt, err>>
Judge(a) ==                             \* fence first, then look for references
   /\ HasBlob(a) /\ a \notin doomed /\ blob[a] \in {"written", "synced"}
   /\ a[2] \in (IF Bug = "fence_in_memory" THEN Tentative.fenced ELSE S.fenced) \/ Bug = "check_without_fence"
   /\ a \notin (IF Bug = "parts_not_references" THEN RefsKeyOnly(S) ELSE Refs(S))
   /\ doomed' = doomed \cup {a}
   /\ UNCHANGED <<S, tail, blob, pc, cst, arg, seen, power, rd, cnt, err>>
Reclaim(a) == /\ a \in doomed \cup (IF Bug = "delete_before_quorum" THEN Tentative.garb ELSE S.garb)
              /\ blob[a] \in {"written", "synced"} /\ blob' = [blob EXCEPT ![a] = "gone"]
              /\ UNCHANGED <<S, tail, pc, cst, arg, seen, doomed, power, rd, cnt, err>>

(* ---- one reader, which may stall between lookup and fetch ---- *)
ReadStart == /\ Reads /\ rd.st = "idle" /\ rd' = [st |-> "look", loc |-> Nil, vals |-> {S.obj}]
             /\ UNCHANGED <<S, tail, blob, pc, cst, arg, seen, doomed, power, cnt, err>>
ReadLook == /\ rd.st = "look"
            /\ LET v == IF Bug = "read_unconfirmed" THEN Tentative.obj ELSE S.obj IN
               rd' = [rd EXCEPT !.st = IF v = Nil THEN "404" ELSE "fetch", !.loc = v]
            /\ UNCHANGED <<S, tail, blob, pc, cst, arg, seen, doomed, power, cnt, err>>
ReadFetch == /\ rd.st = "fetch"
             /\ rd' = IF blob[rd.loc] = "synced" THEN [rd EXCEPT !.st = "200"]
                      ELSE IF Bug = "missing_blob_is_404" THEN [rd EXCEPT !.st = "404", !.loc = Nil]
                      ELSE [rd EXCEPT !.st = "look", !.loc = Nil]
             /\ UNCHANGED <<S, tail, blob, pc, cst, arg, seen, doomed, power, cnt, err>>

System == Commit \/ (\E s \in Sess : Fence(s)) \/ (\E a \in Att : Judge(a) \/ Reclaim(a))
Next == \/ System \/ LeaderChange \/ PowerCut \/ ReadStart \/ ReadLook \/ ReadFetch
        \/ \E o \in Ops : Start(o) \/ Retry(o) \/ TimeoutSaysNo(o)
        \/ \E a \in Att : Sync(a) \/ LateSync(a) \/ Send(a) \/ Arrive(a) \/ Reply(a)
Spec == Init /\ [][Next]_vars
(* cleanup keeps running and leaders last long enough now and then; clients and
   gateways may stop for ever *)
Fair == Spec /\ SF_vars(Commit) /\ \A s \in Sess : SF_vars(Fence(s))
             /\ \A a \in Att : WF_vars(Judge(a)) /\ WF_vars(Reclaim(a))

(* ---- promises ---- *)
Applied(o) == cnt[<<o, 1>>] + cnt[<<o, 2>>]
NoLostData == \A b \in Refs(S) : blob[b] = "synced"                        \* promises 1 and 6
HonestYes  == \A o \in Ops : cst[o] = "ok" => Applied(o) >= 1              \* promise 9: no false success
HonestNo   == \A o \in Ops : (cst[o] = "no" /\ (ReqId \/ pc[<<o, 2>>] = "idle")) => Applied(o) = 0  \* no false failure
OncePerTry == \A a \in Att : cnt[a] <= 1                                   \* nothing comes back from the dead
OncePerReq == ReqId => \A o \in Ops : Applied(o) <= 1
ReadRight  == rd.st \in {"200", "404"} => rd.loc \in rd.vals               \* promises 2 and 3
Garbage == {a \in Att : blob[a] \in {"written", "synced"} /\ a \notin Refs(S)}
NoLeak == <>[](Garbage = {})
(* rare events that must be reachable, or a pass means nothing *)
Never_FenceBeatsCommit == ~(\E a \in Att : pc[a] = "sent" /\ a[2] \in S.fenced /\ cnt[a] = 0 /\ blob[a] = "gone")
Never_CommitBeatsFence == ~(\E a \in Att : a[2] \in S.fenced /\ S.obj = a)
Never_RetryDeduped == ~(\E o \in Ops : cst[o] = "ok" /\ pc[<<o, 2>>] = "sent" /\ cnt[<<o, 1>>] = 1 /\ S.done[<<o, 2>>] = "ok" /\ cnt[<<o, 2>>] = 0)
Never_ReaderLooksAgain == ~(rd.st = "200" /\ Cardinality(rd.vals) = 3)
Never_MultipartDone == ~(S.up = "done" /\ S.obj # Nil /\ blob[S.obj] = "synced" /\ \E b \in S.garb : K(b) = "part1")
=============================================================================
