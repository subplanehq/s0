------------------------------- MODULE Locks -------------------------------
(* Object lock against wrong clocks and restores. One locked version of an object
   and one plain object that is overwritten. hist is the confirmed log, shipped
   to the blob store with snapshots; the last entries may not have been shipped.
   Clock 1 may be wrong by any amount, the other two run at or behind real time. *)
EXTENDS Naturals, Sequences, FiniteSets
CONSTANTS MaxTime, MaxLog, Bug
VARIABLES now, clk, floor, until, alive, obj, blobs, hist, shipped, snap, ask, mode, broke, ro
vars == <<now, clk, floor, until, alive, obj, blobs, hist, shipped, snap, ask, mode, broke, ro>>
N == 1..3
Least(s) == CHOOSE x \in s : \A y \in s : x <= y
Greatest(a, b) == IF a > b THEN a ELSE b
Replay(s, h) ==                         \* state after the log h, starting from s
   LET RECURSIVE F(_, _)
       F(x, i) == IF i > Len(h) THEN x
                  ELSE F(CASE h[i].t = "extend" -> [x EXCEPT !.until = h[i].v]
                           [] h[i].t = "put" -> [x EXCEPT !.obj = h[i].v]
                           [] h[i].t = "del" -> [x EXCEPT !.obj = 0]
                           [] h[i].t = "unlock" -> [x EXCEPT !.alive = FALSE], i + 1)
   IN F(s, 1)
State == [until |-> until, alive |-> alive, obj |-> obj]
Init == /\ now = 0 /\ clk = [n \in N |-> 0] /\ floor = 0 /\ until = 1 /\ alive = TRUE /\ obj = 1 /\ blobs = {1}
        /\ hist = <<>> /\ shipped = 0 /\ snap = [at |-> 0, s |-> [until |-> 1, alive |-> TRUE, obj |-> 1]] /\ ask = FALSE
        /\ mode = "live" /\ broke = "no" /\ ro = "none"
Same == UNCHANGED <<shipped, snap, ask, mode, broke, ro>>
Tick == /\ now < MaxTime /\ now' = now + 1 /\ UNCHANGED <<clk, floor, until, alive, obj, blobs, hist>> /\ Same
ClockMoves(n) == /\ \E v \in 0..(IF n = 1 THEN MaxTime + 1 ELSE now) : v # clk[n] /\ (n = 1 \/ v > clk[n]) /\ clk' = [clk EXCEPT ![n] = v]
                 /\ UNCHANGED <<now, floor, until, alive, obj, blobs, hist>> /\ Same
Log(e) == Len(hist) < MaxLog /\ hist' = Append(hist, e)
Extend == /\ mode = "live" /\ alive /\ until < MaxTime /\ until' = until + 1 /\ Log([t |-> "extend", v |-> until + 1])
          /\ UNCHANGED <<now, clk, floor, alive, obj, blobs>> /\ Same
Ask == /\ mode = "live" /\ ~ask /\ alive /\ ask' = (IF Bug = "lock_checked_at_gateway" THEN floor >= until ELSE TRUE)
       /\ UNCHANGED <<now, clk, floor, until, alive, obj, blobs, hist, shipped, snap, mode, broke, ro>>
Stamp(q) == IF Bug = "one_clock" THEN clk[1] ELSE Least({clk[n] : n \in q})
See(q) == /\ mode = "live" /\ Greatest(floor, Stamp(q)) # floor /\ floor' = Stamp(q)      \* lowest clock of a quorum, never backwards
          /\ UNCHANGED <<now, clk, until, alive, obj, blobs, hist>> /\ Same
DeleteLocked == /\ mode = "live" /\ ask /\ alive /\ (floor >= until \/ Bug = "lock_checked_at_gateway")
                /\ alive' = FALSE /\ Log([t |-> "unlock", v |-> 0]) /\ broke' = IF now < until THEN "lock" ELSE broke
                /\ UNCHANGED <<now, clk, floor, until, obj, blobs, shipped, snap, ask, mode, ro>>
Put == /\ mode = "live" /\ obj' = Len(hist) + 2 /\ blobs' = blobs \cup {Len(hist) + 2} /\ Log([t |-> "put", v |-> Len(hist) + 2])
       /\ UNCHANGED <<now, clk, floor, until, alive>> /\ Same
Del == /\ mode = "live" /\ obj # 0 /\ obj' = 0 /\ Log([t |-> "del", v |-> 0]) /\ UNCHANGED <<now, clk, floor, until, alive, blobs>> /\ Same
Free(b) == /\ mode = "live" \/ (Bug = "cleanup_during_restore" /\ mode = "restoring")
           /\ b \in blobs /\ b # obj /\ (b # snap.s.obj \/ Bug = "snapshot_holds_nothing") /\ blobs' = blobs \ {b}
           /\ UNCHANGED <<now, clk, floor, until, alive, obj, hist>> /\ Same
Ship == /\ mode = "live" /\ shipped < Len(hist) /\ shipped' = shipped + 1
        /\ UNCHANGED <<now, clk, floor, until, alive, obj, blobs, hist, snap, ask, mode, broke, ro>>
Snapshot == /\ mode = "live" /\ snap.at < shipped /\ shipped = Len(hist) /\ snap' = [at |-> shipped, s |-> State]
            /\ UNCHANGED <<now, clk, floor, until, alive, obj, blobs, hist, shipped, ask, mode, broke, ro>>
(* All metadata is lost. Restoring in place needs the whole log; otherwise the
   snapshot goes to a separate read-only bucket and the live one stays down.     *)
Lose == /\ mode = "live" /\ mode' = "restoring" /\ until' = snap.s.until /\ alive' = snap.s.alive /\ obj' = snap.s.obj
        /\ UNCHANGED <<now, clk, floor, blobs, hist, shipped, snap, ask, broke, ro>>
RestoreAll == /\ mode = "restoring" /\ (shipped = Len(hist) \/ Bug \in {"restore_snapshot_only", "restore_with_missing_tail"})
              /\ LET s == Replay(snap.s, SubSeq(hist, snap.at + 1, IF Bug = "restore_snapshot_only" THEN snap.at ELSE shipped)) IN
                 until' = s.until /\ alive' = s.alive /\ obj' = s.obj
              /\ mode' = "restored" /\ UNCHANGED <<now, clk, floor, blobs, hist, shipped, snap, ask, broke, ro>>
Salvage == /\ mode = "restoring" /\ mode' = "salvaged" /\ ro' = (IF snap.s.obj = 0 \/ snap.s.obj \in blobs THEN "good" ELSE "missing")
           /\ UNCHANGED <<now, clk, floor, until, alive, obj, blobs, hist, shipped, snap, ask, broke>>
Next == \/ Tick \/ Extend \/ Ask \/ DeleteLocked \/ Put \/ Del \/ Ship \/ Snapshot \/ Lose \/ RestoreAll \/ Salvage
        \/ (\E n \in N : ClockMoves(n)) \/ (\E q \in SUBSET N : Cardinality(q) = 2 /\ See(q)) \/ \E b \in blobs : Free(b)
Spec == Init /\ [][Next]_vars
LocksHold == broke = "no"
Truth == Replay([until |-> 1, alive |-> TRUE, obj |-> 1], hist)
RestoredExactly == mode = "restored" => State = Truth
RestoredBytes == mode = "restored" => obj = 0 \/ obj \in blobs
SnapshotWhole == ro # "missing"
LiveBytes == mode = "live" => obj = 0 \/ obj \in blobs
Never_UnlockedInTime == ~(~alive /\ now >= until /\ clk[1] > now)
Never_RestoredAfterDelete == ~(mode = "restored" /\ obj = 0 /\ snap.at > 0 /\ snap.at < Len(hist))
=============================================================================
