------------------------------ MODULE Reclaim -------------------------------
(* Freeing the blob of a large object that was overwritten or deleted.
   A follower has no tables, and a plain PUT doesn't look up what it replaces, so
   the log entry can't name the old blob. Two things find it later:
     sweep   : a background job on the leader, soon after the write. Its list is
               only in memory and is lost with the leader.
     compact : when old and new records of a key meet in a compaction. Always happens in the end.
   Both put the blob on the "dead" list with a log entry. A dead blob is deleted only
   once no kept checkpoint names it. Checkpoints are what a restore starts from.

   One key. Entry i of the log writes blob i, or deletes the key (kind "del").
   Records are kept in tables until compacted. log[1..conf] is confirmed. *)
EXTENDS Naturals, Sequences, FiniteSets
CONSTANTS MaxLog, MaxLeads, MaxCkpt, MaxRestore, Bug
VARIABLES log, conf, recs, dead, gone, list, ckpts, leads, restores, lost
vars == <<log, conf, recs, dead, gone, list, ckpts, leads, restores, lost>>
(* recs: positions whose records are still in tables or memory. dead: blobs a confirmed entry gave up. gone: bytes deleted *)
Init == /\ log = <<>> /\ conf = 0 /\ recs = {} /\ dead = {} /\ gone = {} /\ list = {} /\ ckpts = {} /\ leads = 0 /\ restores = 0 /\ lost = FALSE
Blob(i) == log[i] = "put"
Newest(S) == CHOOSE i \in S : \A j \in S : i >= j
Live(S) == IF S = {} \/ log[Newest(S)] = "del" THEN {} ELSE {Newest(S)}
Append1(k) == /\ Len(log) < MaxLog /\ log' = Append(log, k)
              /\ list' = IF Bug = "sweep_before_confirmed" THEN list \cup {i \in recs : Blob(i)} ELSE list
              /\ UNCHANGED <<conf, recs, dead, gone, ckpts, leads, restores, lost>>
Confirm == /\ conf < Len(log) /\ conf' = conf + 1 /\ recs' = recs \cup {conf + 1}
           /\ list' = list \cup {i \in recs : Blob(i)}          \* everything older than the entry just confirmed
           /\ UNCHANGED <<log, dead, gone, ckpts, leads, restores, lost>>
Lead == /\ leads < MaxLeads /\ leads' = leads + 1             \* a new leader: unconfirmed entries may vanish, and the list does
        /\ log' = SubSeq(log, 1, conf) /\ list' = {}
        /\ UNCHANGED <<conf, recs, dead, gone, ckpts, restores, lost>>
Sweep == /\ \E b \in list : dead' = dead \cup {b} /\ list' = list \ {b}
         /\ UNCHANGED <<log, conf, recs, gone, ckpts, leads, restores, lost>>
Compact == /\ Cardinality(recs) > 1
           /\ LET old == recs \ {Newest(recs)} IN
              /\ recs' = {Newest(recs)}
              /\ dead' = IF Bug = "compaction_forgets" THEN dead ELSE dead \cup {i \in old : Blob(i)}
           /\ UNCHANGED <<log, conf, gone, list, ckpts, leads, restores, lost>>
(* a checkpoint is the tables, the dead list, and the log position they stand for *)
Checkpoint == /\ Cardinality(ckpts) < MaxCkpt /\ conf > 0
              /\ ckpts' = ckpts \cup {[at |-> conf, recs |-> recs, dead |-> dead]}
              /\ UNCHANGED <<log, conf, recs, dead, gone, list, leads, restores, lost>>
DropCkpt == /\ \E c \in ckpts : ckpts' = ckpts \ {c} /\ (Bug = "drop_any_checkpoint" \/ \A d \in ckpts : c.at <= d.at)   \* oldest first
            /\ UNCHANGED <<log, conf, recs, dead, gone, list, leads, restores, lost>>
Held(b) == Bug # "ignore_checkpoints" /\ \E c \in ckpts : b \in Live(c.recs)
Delete == /\ \E b \in dead \ gone : ~Held(b) /\ gone' = gone \cup {b}
          /\ UNCHANGED <<log, conf, recs, dead, list, ckpts, leads, restores, lost>>
(* Metadata is lost and rebuilt: a checkpoint, then every confirmed entry after it (the log end survived) *)
Restore == /\ restores < MaxRestore /\ restores' = restores + 1
           /\ \E c \in ckpts : recs' = c.recs \cup ((c.at + 1)..conf) /\ dead' = c.dead
           /\ log' = SubSeq(log, 1, conf) /\ list' = {}
           /\ UNCHANGED <<conf, gone, ckpts, leads, lost>>
Next == \/ \E k \in {"put", "del"} : Append1(k)
        \/ Confirm \/ Lead \/ Sweep \/ Compact \/ Checkpoint \/ DropCkpt \/ Delete \/ Restore
Spec == Init /\ [][Next]_vars /\ WF_vars(Compact) /\ WF_vars(Delete) /\ WF_vars(DropCkpt) /\ WF_vars(Confirm)

LiveBytes == Live(recs) \cap gone = {}                          \* the object clients see is there
RightObject == recs # {} => Newest(recs) = conf                 \* restore and compaction keep the newest record
CheckpointWhole == \A c \in ckpts : Live(c.recs) \cap gone = {}  \* every kept checkpoint can be read back
AllFreed == <>[](\A i \in 1..conf : (Blob(i) /\ i \notin Live(recs)) => i \in gone)
Never_SweptThenLeaderLost == ~(leads > 0 /\ gone # {} /\ conf >= 3)
=============================================================================
