------------------------------ MODULE Restore ------------------------------
(* Losing the metadata log and restoring it from the blob store.
   Three voters. Each has a log disk, which can be lost, and data disks, which survive.
   prop is the log the old cluster proposed; conf is how much clients were told is durable;
   ship is how much of it has been copied to the blob store.
   Two operators may each start a restore. A restore gets a generation number, seals the
   machines it reaches, picks a starting point and asks a majority to accept it.
   Raft itself is taken as correct (see spike 3).                                        *)
EXTENDS Naturals, FiniteSets, Sequences, TLC
CONSTANTS ShipFirst,                                 \* the owner's choice: nothing is confirmed before it is shipped
          N, MaxLog, MaxLoss, Bug                      \* N: the three machines, interchangeable
VARIABLES prop, nid, log, lost, losses, conf, ship, running, mark, note, blobs, seal, rep, val, acc, open, atOpen, ok, clash, posted
old == <<prop, nid, log, lost, losses, conf, ship, running, mark, note>>
rec == <<seal, rep, val, acc, open, atOpen, ok, clash, posted>>
vars == <<old, blobs, rec>>
Alike == Permutations(N)
Gens == {2, 3}
None == [base |-> 99, full |-> FALSE]
Quorum(s) == Cardinality(s) >= 2
Up(n) == ~lost[n] /\ (seal[n] = 0 \/ Bug = "no_seal")             \* takes part in the old cluster
Max(S) == CHOOSE x \in S : \A y \in S : y <= x
Held(i) == Quorum({n \in N : Up(n) /\ log[n] >= i})
Obj(i) == LET P == {j \in 1..i : prop[j].t \in {"put", "del"}} IN      \* blob the key names after i entries, 0 if none
          IF P = {} THEN 0 ELSE prop[Max(P)].b
Init == /\ prop = <<>> /\ nid = 0 /\ log = [n \in N |-> 0] /\ lost = [n \in N |-> FALSE] /\ losses = 0 /\ conf = 0 /\ ship = 0
        /\ running = TRUE /\ mark = FALSE /\ note = [n \in N |-> 0] /\ blobs = {}
        /\ seal = [n \in N |-> 0] /\ rep = [g \in Gens |-> [n \in N |-> [len |-> 99, ag |-> 0, av |-> None]]]
        /\ val = [g \in Gens |-> None] /\ acc = [n \in N |-> [g |-> 0, v |-> None]] /\ open = {} /\ atOpen = 0
        /\ ok = FALSE /\ clash = FALSE /\ posted = FALSE

\* ---- the old cluster
Propose(t) == /\ running /\ Len(prop) < MaxLog /\ (\E n \in N : Up(n) /\ log[n] = Len(prop))
              /\ LET b == IF t = "put" THEN nid + 1 ELSE 0 IN
                 /\ prop' = Append(prop, [t |-> t, b |-> b])
                 /\ nid' = nid + (IF t = "put" THEN 1 ELSE 0) /\ blobs' = blobs \cup (IF t = "put" THEN {b} ELSE {})
              /\ \E n \in N : Up(n) /\ log[n] = Len(prop) /\ log' = [log EXCEPT ![n] = @ + 1]
              /\ UNCHANGED <<lost, losses, conf, ship, running, mark, note, rec>>
Replicate(n) == /\ Up(n) /\ (\E m \in N : Up(m) /\ log[m] > log[n]) /\ log' = [log EXCEPT ![n] = @ + 1]
                /\ UNCHANGED <<prop, nid, lost, losses, conf, ship, running, mark, note, blobs, rec>>
Confirm == /\ conf < Len(prop) /\ Held(conf + 1)
           /\ ((ShipFirst \/ prop[conf + 1].t = "lock") => (ship > conf \/ Bug \in {"lock_not_shipped", "confirm_before_shipped"}))
           /\ conf' = conf + 1 /\ UNCHANGED <<prop, nid, log, lost, losses, ship, running, mark, note, blobs, rec>>
ShipOne == /\ ship < Len(prop) /\ Held(ship + 1) /\ ship' = ship + 1
           /\ UNCHANGED <<prop, nid, log, lost, losses, conf, running, mark, note, blobs, rec>>
Hear(n) == /\ Bug = "notes_prove_complete"                         \* nothing else reads the notes, so other runs skip them
           /\ Up(n) /\ note[n] < conf /\ note' = [note EXCEPT ![n] = conf]
           /\ UNCHANGED <<prop, nid, log, lost, losses, conf, ship, running, mark, blobs, rec>>
Stop == /\ running /\ conf = Len(prop) /\ ship = conf /\ Held(conf) /\ running' = FALSE /\ mark' = TRUE   \* planned stop
        /\ UNCHANGED <<prop, nid, log, lost, losses, conf, ship, note, blobs, rec>>
Start == /\ ~running /\ Quorum({n \in N : Up(n)}) /\ running' = TRUE /\ mark' = (Bug = "stale_stop_mark")   \* clears the mark first
         /\ UNCHANGED <<prop, nid, log, lost, losses, conf, ship, note, blobs, rec>>
Free(b) == /\ b \in blobs /\ open = {} /\ Quorum({n \in N : Up(n)})
           /\ (\E i \in 1..conf : prop[i].b = b) /\ \A i \in conf..Len(prop) : Obj(i) # b
           /\ (Bug = "free_before_shipped" \/ \A i \in ship..conf : Obj(i) # b)
           /\ blobs' = blobs \ {b} /\ UNCHANGED <<old, rec>>
LoseLog(n) == /\ ~lost[n] /\ losses < MaxLoss /\ lost' = [lost EXCEPT ![n] = TRUE] /\ losses' = losses + 1
              /\ UNCHANGED <<prop, nid, log, conf, ship, running, mark, note, blobs, rec>>

\* ---- the restore
Need == IF Bug = "one_machine_restores" THEN 1 ELSE 2
Seal(g, n) == /\ val[g] = None /\ g > seal[n] /\ seal' = [seal EXCEPT ![n] = g]
              /\ rep' = [rep EXCEPT ![g][n] = [len |-> IF lost[n] THEN 98 ELSE log[n], ag |-> acc[n].g, av |-> acc[n].v]]
              /\ UNCHANGED <<old, blobs, val, acc, open, atOpen, ok, clash, posted>>
Blank == [n \in N |-> [len |-> 99, ag |-> 0, av |-> None]]
Pick(g) == LET Q == {n \in N : rep[g][n].len # 99} IN
              /\ val[g] = None /\ Cardinality(Q) >= Need
              /\ LET have == {n \in Q : rep[g][n].len < 98}
                     prior == {n \in Q : rep[g][n].ag > 0}
                     base == Max({ship} \cup {rep[g][n].len : n \in have})
                     full == \/ mark \/ ShipFirst
                             \/ Cardinality(have) >= 2                 \* too few logs missing to hide a confirmed entry
                             \/ Bug = "assume_complete"
                             \/ (Bug = "one_log_is_enough" /\ have # {})
                             \/ (Bug = "notes_prove_complete" /\ \A n \in Q : note[n] <= base)
                     top == CHOOSE n \in prior : \A m \in prior : rep[g][m].ag <= rep[g][n].ag
                 IN val' = [val EXCEPT ![g] = IF prior # {} /\ Bug # "ignore_earlier_restore" THEN rep[g][top].av
                                              ELSE [base |-> base, full |-> full]]
              /\ rep' = [rep EXCEPT ![g] = Blank]                      \* no longer needed
              /\ UNCHANGED <<old, blobs, seal, acc, open, atOpen, ok, clash, posted>>
Accept(g, n) == /\ val[g] # None /\ seal[n] <= g /\ acc[n].g < g /\ seal' = [seal EXCEPT ![n] = g]
                /\ acc' = [acc EXCEPT ![n] = [g |-> g, v |-> val[g]]]
                /\ UNCHANGED <<old, blobs, rep, val, open, atOpen, ok, clash, posted>>
Open(g) == /\ val[g] # None /\ val[g] \notin open /\ Cardinality({n \in N : acc[n].g = g}) >= Need
           /\ open' = open \cup {val[g]} /\ atOpen' = (IF open = {} THEN conf ELSE atOpen)
           /\ UNCHANGED <<old, blobs, seal, rep, val, acc, ok, clash, posted>>
OperatorAccepts == /\ open # {} /\ ~ok /\ ok' = TRUE /\ UNCHANGED <<old, blobs, seal, rep, val, acc, open, atOpen, clash, posted>>
Live(o) == o \in open /\ (o.full \/ ok)
LastId(i) == Max({0} \cup {prop[j].b : j \in 1..i})
PutAfter == /\ ~posted /\ posted' = TRUE
            /\ \E o \in open : /\ Live(o)
                 /\ clash' = (Bug = "ids_restart" /\ (LastId(o.base) + 1) \in blobs)     \* else the ID holds the generation
            /\ UNCHANGED <<old, blobs, seal, rep, val, acc, open, atOpen, ok>>
CleanAfter(b) == /\ b \in blobs /\ (\E o \in open : (Live(o) \/ Bug = "clean_before_accept") /\ Obj(o.base) # b)
                 /\ blobs' = blobs \ {b} /\ UNCHANGED <<old, rec>>
Next == \/ (\E t \in {"put", "del", "lock"} : Propose(t)) \/ Confirm \/ ShipOne \/ Stop \/ Start \/ OperatorAccepts \/ PutAfter
        \/ (\E n \in N : Replicate(n) \/ Hear(n) \/ LoseLog(n)) \/ (\E b \in blobs : Free(b) \/ CleanAfter(b))
        \/ (\E g \in Gens : Open(g) \/ (\E n \in N : Seal(g, n) \/ Accept(g, n)) \/ Pick(g))
Spec == Init /\ [][Next]_vars

Honest == \A o \in open : o.full => o.base >= conf                         \* marks 1 and 2
LocksKept == \A o \in open : \A i \in 1..conf : prop[i].t = "lock" => i <= o.base
Bytes == /\ (open = {} => Obj(conf) = 0 \/ Obj(conf) \in blobs)
         /\ \A o \in open : Obj(o.base) = 0 \/ Obj(o.base) \in blobs
Salvage == (open # {} /\ ~ok /\ \A o \in open : ~o.full) => Obj(conf) = 0 \/ Obj(conf) \in blobs
OneCluster == Cardinality(open) <= 1
OldIsDead == open # {} => conf = atOpen
IdsOnce == ~clash
Never_Incomplete == ~(\E o \in open : ~o.full /\ o.base < conf)
Never_CompleteAfterAllLost == ~(losses = 3 /\ \E o \in open : o.full /\ o.base > 0)
Never_AllLostNoStop == ~(losses = 3 /\ ~mark /\ conf > 0 /\ \E o \in open : o.full)
Never_CompleteFromTwoLogs == ~(losses = 1 /\ ~mark /\ \E o \in open : o.full /\ ship < o.base)
Never_SecondRestoreAdopts == ~(open # {} /\ \E n \in N : acc[n].g = 3 /\ acc[n].v \in open /\ \E m \in N : acc[m].g = 2)
Never_DeletedReturns == ~(\E o \in open : Obj(conf) = 0 /\ Obj(o.base) # 0)
=============================================================================
