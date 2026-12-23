------------------------------- MODULE Bucket -------------------------------
(* Deleting a bucket whose keys live in two ranges, with other deleters that
   give up, and the bucket created again under the same name. Buckets have IDs;
   control maps the name to an ID. Each PUT carries the ID its gateway looked up. *)
EXTENDS Naturals, FiniteSets
CONSTANTS Puts, Deleters, MaxTry, Bug
VARIABLES name, state, try, rng, put, del, lost
vars == <<name, state, try, rng, put, del, lost>>
R == {1, 2}
B == {1, 2}                             \* bucket IDs; the name first means 1
D == Deleters
Init == /\ name = 1 /\ state = [b \in B |-> IF b = 1 THEN "open" ELSE "none"] /\ try = 0
        /\ rng = [r \in R |-> [b \in B |-> [closed |-> 0, open |-> 0, objs |-> {}]]]
        /\ put = [p \in Puts |-> [st |-> "idle", b |-> 0, gen |-> 0]]
        /\ del = [d \in D |-> [st |-> "idle", t |-> 0, seen |-> {}]] /\ lost = FALSE
IsClosed(r, b) == rng[r][b].closed > rng[r][b].open
Look(p) == /\ put[p].st = "idle" /\ name # 0 /\ put' = [put EXCEPT ![p] = [st |-> "sent", b |-> name, gen |-> IF state[2] = "none" THEN 1 ELSE 2]]
           /\ UNCHANGED <<name, state, try, rng, del, lost>>
Land(p, r) ==                           \* judged by the range alone; the gateway's view may be old
   /\ put[p].st = "sent"
   /\ IF IsClosed(r, put[p].b) THEN put' = [put EXCEPT ![p].st = "refused"] /\ rng' = rng
      ELSE put' = [put EXCEPT ![p].st = "ok"] /\ rng' = [rng EXCEPT ![r][put[p].b].objs = @ \cup {p}]
   /\ lost' = (lost \/ (~IsClosed(r, put[p].b) /\ state[2] = "used" /\ put[p].gen = 1))
   /\ UNCHANGED <<name, state, try, del>>
Begin(d) == /\ del[d].st = "idle" /\ try < MaxTry /\ state[1] \in {"open", "closing"} /\ try' = try + 1
            /\ state' = [state EXCEPT ![1] = "closing"]
            /\ del' = [del EXCEPT ![d] = [st |-> "marking", t |-> try + 1, seen |-> {}]] /\ UNCHANGED <<name, rng, put, lost>>
Mark(d, r) == /\ del[d].st = "marking" /\ (r = 1 \/ rng[1][1].closed >= del[d].t)
              /\ rng' = IF Bug = "check_without_closing" THEN rng ELSE [rng EXCEPT ![r][1].closed = IF del[d].t > @ THEN del[d].t ELSE @]
              /\ del' = [del EXCEPT ![d].st = IF r = 2 THEN "checking" ELSE @] /\ UNCHANGED <<name, state, try, put, lost>>
SkipMark(d) == /\ Bug = "check_without_closing" /\ del[d].st = "marking" /\ del' = [del EXCEPT ![d].st = "checking"]
               /\ UNCHANGED <<name, state, try, rng, put, lost>>
Check(d, r) == /\ del[d].st = "checking" /\ r \notin del[d].seen
               /\ del' = [del EXCEPT ![d] = IF rng[r][1].objs = {} THEN [@ EXCEPT !.seen = @ \cup {r}] ELSE [@ EXCEPT !.st = "giveup"]]
               /\ UNCHANGED <<name, state, try, rng, put, lost>>
Finish(d) ==                            \* control accepts only the newest attempt
   /\ del[d].st = "checking" /\ del[d].seen = R /\ del' = [del EXCEPT ![d].st = "end"]
   /\ IF state[1] = "closing" /\ (try = del[d].t \/ Bug = "old_attempt_finishes")
      THEN state' = [state EXCEPT ![1] = "gone"] /\ name' = 0 ELSE UNCHANGED <<state, name>>
   /\ UNCHANGED <<try, rng, put, lost>>
GiveUp(d) ==                            \* the bucket is not empty: control reopens it with a newer number
   /\ del[d].st = "giveup" /\ del' = [del EXCEPT ![d] = [st |-> "reopen", t |-> try + 1, seen |-> {}]]
   /\ IF state[1] = "closing" /\ try = del[d].t THEN state' = [state EXCEPT ![1] = "open"] /\ try' = try + 1
      ELSE UNCHANGED <<state, try>>
   /\ UNCHANGED <<name, rng, put, lost>>
Reopen(d, r) == /\ del[d].st = "reopen" /\ state[1] = "open" /\ rng[r][1].open < try
                /\ rng' = [rng EXCEPT ![r][1].open = try] /\ UNCHANGED <<name, state, try, put, del, lost>>
Remove(p, r) == /\ p \in rng[r][1].objs /\ put[p].st = "ok" /\ rng' = [rng EXCEPT ![r][1].objs = @ \ {p}]
                /\ put' = [put EXCEPT ![p].st = "removed"] /\ UNCHANGED <<name, state, try, del, lost>>
Create == /\ name = 0 /\ state[2] = "none"
          /\ IF Bug = "bucket_id_reused"
             THEN name' = 1 /\ state' = [state EXCEPT ![1] = "open", ![2] = "used"] /\ try' = try + 1
                  /\ rng' = [r \in R |-> [rng[r] EXCEPT ![1].open = try + 1]]
             ELSE name' = 2 /\ state' = [state EXCEPT ![2] = "open"] /\ UNCHANGED <<try, rng>>
          /\ UNCHANGED <<put, del, lost>>
Next == Create \/ \E p \in Puts : Look(p) \/ (\E r \in R : Land(p, r) \/ Remove(p, r))
        \/ \E d \in D : Begin(d) \/ SkipMark(d) \/ Finish(d) \/ GiveUp(d) \/ \E r \in R : Mark(d, r) \/ Check(d, r) \/ Reopen(d, r)
Spec == Init /\ [][Next]_vars
NoLostObject == state[1] = "gone" => \A r \in R : rng[r][1].objs = {}
NoStrayObject == ~lost                 \* a PUT meant for the deleted bucket never lands in its successor
Never_SecondBucketUsed == ~(\E r \in R : rng[r][2].objs # {})
Never_ReopenedPut == ~(state[1] = "open" /\ try >= 2 /\ \E r \in R : Cardinality(rng[r][1].objs) = 2)
=============================================================================
