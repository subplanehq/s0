------------------------------- MODULE Space -------------------------------
(* Rule 7. A cluster filled to the brim must still be able to delete.
   Sizes are units. A PUT or a DELETE takes one unit of log until the next flush.
   A flush writes one table as large as the log it covers. Compacting a table
   writes its live part first and frees the old one after.                       *)
EXTENDS Naturals, Sequences
CONSTANTS LogCap, BlobCap, KeepLog, KeepBlob
VARIABLES puts, dels, tabs, new, stop
vars == <<puts, dels, tabs, new, stop>>
RECURSIVE Size(_)
Size(q) == IF q = <<>> THEN 0 ELSE Head(q).size + Size(Tail(q))
RECURSIVE Live(_)
Live(q) == IF q = <<>> THEN 0 ELSE Head(q).live + Live(Tail(q))
Used == Size(tabs) + new
Init == puts = 0 /\ dels = 0 /\ tabs = <<>> /\ new = 0 /\ stop = FALSE
Put == /\ ~stop /\ puts + dels + 1 <= LogCap - KeepLog
       /\ Used + puts + dels + 1 <= BlobCap - KeepBlob        \* its flush must fit as well
       /\ puts' = puts + 1 /\ UNCHANGED <<dels, tabs, new, stop>>
Stop == ~stop /\ stop' = TRUE /\ UNCHANGED <<puts, dels, tabs, new>>
Del == /\ puts + dels + 1 <= LogCap
       /\ \/ puts > 0 /\ puts' = puts - 1 /\ dels' = dels + 2 /\ puts + dels + 1 <= LogCap /\ tabs' = tabs    \* the PUT's log unit stays used
          \/ \E i \in 1..Len(tabs) : tabs[i].live > 0 /\ tabs' = [tabs EXCEPT ![i].live = @ - 1] /\ dels' = dels + 1 /\ puts' = puts
       /\ UNCHANGED <<new, stop>>
Flush == /\ puts + dels > 0 /\ Used + puts + dels <= BlobCap /\ new = 0
         /\ tabs' = Append(tabs, [live |-> puts, size |-> puts + dels]) /\ puts' = 0 /\ dels' = 0 /\ UNCHANGED <<new, stop>>
Compact == /\ new = 0 /\ \E i \in 1..Len(tabs) : tabs[i].live < tabs[i].size /\ Used + tabs[i].live <= BlobCap
              /\ tabs' = SubSeq(tabs, 1, i - 1) \o (IF tabs[i].live = 0 THEN <<>> ELSE <<[live |-> tabs[i].live, size |-> tabs[i].live]>>) \o SubSeq(tabs, i + 1, Len(tabs))
           /\ UNCHANGED <<puts, dels, new, stop>>
Next == Put \/ Stop \/ Del \/ Flush \/ Compact
Spec == Init /\ [][Next]_vars
Things == puts + Live(tabs)
NotStuck == Things > 0 => ENABLED (Del \/ Flush \/ Compact)      \* something can always move
CanDelete == (Things > 0 /\ puts + dels = LogCap) => ENABLED (Flush \/ Compact)
Never_Full == ~(Things > 0 /\ ~ENABLED Put /\ ~stop)
Drains == [](stop => <>(Things = 0 /\ Used = 0))
Fair == Spec /\ SF_vars(Del) /\ SF_vars(Flush) /\ SF_vars(Compact)
=============================================================================
