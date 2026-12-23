-------------------------------- MODULE Raft --------------------------------
(* What the other models assume about the log: 3 voters, elections, a damaged
   log entry, an old disk put back, a full power cut, and when a read may be
   released. Messages between two voters are single steps that may happen late
   or never. Log entries are [tm, v]; v = 0 is a leader's own first entry.
   bad[n] is the index of a damaged entry in n's log, or 0.                    *)
EXTENDS Naturals, Sequences, FiniteSets
CONSTANTS MaxTerm, MaxLog, MaxBad, MaxOld, MaxDown, MaxReads, MaxAppend, Bug
VARIABLES tm, vote, log, role, votes, match, com, done, bad, nbad, saved, nold, gate, down, rd, apps, cuts
vars == <<tm, vote, log, role, votes, match, com, done, bad, nbad, saved, nold, gate, down, rd, apps, cuts>>
V == 1..3
Quorum(s) == Cardinality(s) >= 2
LastT(l) == IF l = <<>> THEN 0 ELSE l[Len(l)].tm
Min(a, b) == IF a < b THEN a ELSE b
NoRead == [st |-> "idle", by |-> 0, need |-> 0, acks |-> {}, fresh |-> FALSE, got |-> 0]
Init ==
   /\ tm = [n \in V |-> 0] /\ vote = [n \in V |-> 0] /\ log = [n \in V |-> <<>>]
   /\ role = [n \in V |-> "f"] /\ votes = [n \in V |-> {}] /\ match = [n \in V |-> [k \in V |-> 0]]
   /\ com = [n \in V |-> 0] /\ done = <<>> /\ bad = [n \in V |-> 0] /\ nbad = 0
   /\ saved = [n \in V |-> [tm |-> 0, vote |-> 0, log |-> <<>>]] /\ nold = 0
   /\ gate = [n \in V |-> "open"] /\ down = {} /\ rd = NoRead /\ apps = 0
   /\ cuts = 0
Up(n) == n \notin down /\ gate[n] = "open"
Sound(n) == bad[n] = 0                  \* a damaged entry means "unknown": no vote, no candidacy, until repaired

Timeout(n) ==
   /\ Up(n) /\ Sound(n) /\ role[n] # "l" /\ tm[n] < MaxTerm
   /\ tm' = [tm EXCEPT ![n] = @ + 1] /\ vote' = [vote EXCEPT ![n] = n] /\ role' = [role EXCEPT ![n] = "c"] /\ votes' = [votes EXCEPT ![n] = {n}]
   /\ UNCHANGED <<log, match, com, done, bad, nbad, saved, nold, gate, down, rd, apps, cuts>>
Grant(n, c) ==                          \* voter n answers candidate c
   /\ n # c /\ Up(n) /\ Up(c) /\ Sound(n) /\ role[c] = "c"
   /\ tm[c] > tm[n] \/ (tm[c] = tm[n] /\ vote[n] = 0)
   /\ LastT(log[c]) > LastT(log[n]) \/ (LastT(log[c]) = LastT(log[n]) /\ Len(log[c]) >= Len(log[n]))
   /\ tm' = [tm EXCEPT ![n] = tm[c]] /\ vote' = [vote EXCEPT ![n] = c] /\ role' = [role EXCEPT ![n] = "f"]
   /\ votes' = [votes EXCEPT ![c] = @ \cup {n}, ![n] = {}]
   /\ UNCHANGED <<log, match, com, done, bad, nbad, saved, nold, gate, down, rd, apps, cuts>>
Win(n) ==
   /\ Up(n) /\ role[n] = "c" /\ Quorum(votes[n]) /\ Len(log[n]) < MaxLog
   /\ role' = [role EXCEPT ![n] = "l"] /\ log' = [log EXCEPT ![n] = Append(@, [tm |-> tm[n], v |-> 0])]
   /\ match' = [match EXCEPT ![n] = [k \in V |-> IF k = n THEN Len(log[n]) + 1 ELSE 0]]
   /\ UNCHANGED <<tm, vote, votes, com, done, bad, nbad, saved, nold, gate, down, rd, apps, cuts>>
Write(n) ==
   /\ Up(n) /\ role[n] = "l" /\ Sound(n) /\ Len(log[n]) < MaxLog /\ apps < MaxAppend /\ apps' = apps + 1
   /\ log' = [log EXCEPT ![n] = Append(@, [tm |-> tm[n], v |-> apps + 1])] /\ match' = [match EXCEPT ![n][n] = Len(log[n]) + 1]
   /\ UNCHANGED <<tm, vote, role, votes, com, done, bad, nbad, saved, nold, gate, down, rd, cuts>>
Copy(l, n) ==                           \* n synced a prefix of the leader's log; it also repairs damage
   /\ l # n /\ Up(l) /\ Up(n) /\ role[l] = "l" /\ Sound(l) /\ tm[l] >= tm[n]
   /\ \E k \in 1..Len(log[l]) :
        LET new == SubSeq(log[l], 1, k)
            keep == Len(log[n]) >= k /\ SubSeq(log[n], 1, k) = new IN
        /\ log' = [log EXCEPT ![n] = IF keep THEN @ ELSE new]
        /\ bad' = [bad EXCEPT ![n] = IF @ > 0 /\ @ <= k THEN 0 ELSE IF keep THEN @ ELSE 0]
        /\ match' = [match EXCEPT ![l][n] = IF @ > k THEN @ ELSE k]
        /\ com' = [com EXCEPT ![n] = IF Min(com[l], k) > @ THEN Min(com[l], k) ELSE @]
   /\ tm' = [tm EXCEPT ![n] = tm[l]] /\ vote' = [vote EXCEPT ![n] = IF tm[n] = tm[l] THEN @ ELSE 0]
   /\ role' = [role EXCEPT ![n] = "f"] /\ votes' = [votes EXCEPT ![n] = {}]
   /\ UNCHANGED <<done, nbad, saved, nold, gate, down, rd, apps, cuts>>
Advance(l) ==
   /\ Up(l) /\ role[l] = "l"
   /\ \E k \in (com[l] + 1)..Len(log[l]) :
        /\ log[l][k].tm = tm[l] /\ Quorum({n \in V : match[l][n] >= k})
        /\ com' = [com EXCEPT ![l] = k]
        /\ done' = IF k > Len(done) THEN SubSeq(log[l], 1, k) ELSE done      \* clients may have been told 200
   /\ UNCHANGED <<tm, vote, log, role, votes, match, bad, nbad, saved, nold, gate, down, rd, apps, cuts>>

(* ---- faults. At most one disk goes wrong, and voters are alike, so it is voter 1's ---- *)
Reset(n) == /\ role' = [role EXCEPT ![n] = "f"] /\ votes' = [votes EXCEPT ![n] = {}] /\ com' = [com EXCEPT ![n] = 0]
Damage(n) ==                            \* found at restart; the bug drops the entry and what follows
   /\ n = 1 /\ nbad < MaxBad /\ nbad' = nbad + 1 /\ \E i \in 1..Len(log[n]) :
        IF Bug = "corrupt_means_absent" THEN log' = [log EXCEPT ![n] = SubSeq(@, 1, i - 1)] /\ bad' = bad
        ELSE bad' = [bad EXCEPT ![n] = i] /\ log' = log
   /\ Reset(n) /\ UNCHANGED <<tm, vote, match, done, saved, nold, gate, down, rd, apps, cuts>>
Die(n) == /\ Cardinality(down) < MaxDown /\ n \notin down /\ down' = down \cup {n}    \* gone or cut off
          /\ UNCHANGED <<tm, vote, log, role, votes, match, com, done, bad, nbad, saved, nold, gate, rd, apps, cuts>>
Return(n) == /\ n \in down /\ down' = down \ {n}
             /\ UNCHANGED <<tm, vote, log, role, votes, match, com, done, bad, nbad, saved, nold, gate, rd, apps, cuts>>
Copied(n) == /\ n = 1 /\ MaxOld > 0 /\ nold = 0 /\ saved[n].log = <<>> /\ log[n] # saved[n].log                 \* the state of the disk that will come back
             /\ saved' = [saved EXCEPT ![n] = [tm |-> tm[n], vote |-> vote[n], log |-> log[n]]]
             /\ UNCHANGED <<tm, vote, log, role, votes, match, com, done, bad, nbad, nold, gate, down, rd, apps, cuts>>
(* May a voter whose disk could be old take part again?
   report 07, B14 : yes, unless a peer it can reach has seen something newer
   here           : only after every other voter has answered and none has seen anything newer
   report 04      : every boot needs a number from the control group, which itself needs voters *)
OldDisk(n) == /\ n = 1 /\ nold < MaxOld /\ nold' = nold + 1 /\ (saved[n].tm # tm[n] \/ saved[n].log # log[n])
              /\ tm' = [tm EXCEPT ![n] = saved[n].tm] /\ vote' = [vote EXCEPT ![n] = saved[n].vote]
              /\ log' = [log EXCEPT ![n] = saved[n].log]
              /\ gate' = [gate EXCEPT ![n] = IF Bug = "old_disk_trusted" THEN "open" ELSE "asking"] /\ bad' = [bad EXCEPT ![n] = 0]
              /\ Reset(n) /\ UNCHANGED <<match, done, nbad, saved, down, rd, apps, cuts>>
PeerSaysOld(k, n) == tm[k] > tm[n] \/ Len(log[k]) > Len(log[n])
Admit(n) ==
   /\ gate[n] = "asking" /\ n \notin down
   /\ LET ask == IF Bug = "ask_reachable_peers" THEN V \ ({n} \cup down) ELSE V \ {n} IN
      /\ ask \cap down = {}
      /\ gate' = [gate EXCEPT ![n] = IF \E k \in ask : PeerSaysOld(k, n) THEN "refused" ELSE "open"]
   /\ UNCHANGED <<tm, vote, log, role, votes, match, com, done, bad, nbad, saved, nold, down, rd, apps, cuts>>
PowerCut ==                             \* everything restarts at once from synced state
   /\ cuts = 0 /\ Bug \in {"boot_needs_control", "boot_needs_control_fixed"} /\ cuts' = 1
   /\ role' = [n \in V |-> "f"] /\ votes' = [n \in V |-> {}] /\ com' = [n \in V |-> 0]
   /\ gate' = [n \in V |-> IF Bug = "boot_needs_control" THEN "control" ELSE "open"]
   /\ UNCHANGED <<tm, vote, log, match, done, bad, nbad, saved, nold, down, rd, apps>>
ControlAdmits(n) == /\ gate[n] = "control" /\ \E l \in V : role[l] = "l" /\ gate[l] = "open"
                    /\ gate' = [gate EXCEPT ![n] = "open"]
                    /\ UNCHANGED <<tm, vote, log, role, votes, match, com, done, bad, nbad, saved, nold, down, rd, apps, cuts>>

(* ---- reads. need = confirmed length when the read arrived ---- *)
Round(l) == /\ rd.st # "done" /\ MaxReads > 0 /\ role[l] = "l" /\ Up(l) /\ rd.by \in {0, l}
            /\ rd' = [rd EXCEPT !.by = l, !.acks = {l}, !.fresh = rd.st = "wait"]
            /\ UNCHANGED <<tm, vote, log, role, votes, match, com, done, bad, nbad, saved, nold, gate, down, apps, cuts>>
Ack(n) == /\ rd.by # 0 /\ rd.st # "done" /\ n \notin rd.acks /\ Up(n) /\ role[rd.by] = "l" /\ tm[n] <= tm[rd.by]
          /\ rd' = [rd EXCEPT !.acks = @ \cup {n}]
          /\ tm' = [tm EXCEPT ![n] = tm[rd.by]] /\ vote' = [vote EXCEPT ![n] = IF tm[n] = tm[rd.by] THEN @ ELSE 0]
          /\ role' = [role EXCEPT ![n] = "f"] /\ votes' = [votes EXCEPT ![n] = {}]
          /\ UNCHANGED <<log, match, com, done, bad, nbad, saved, nold, gate, down, apps, cuts>>
Arrive(l) == /\ rd.st = "idle" /\ MaxReads > 0 /\ role[l] = "l" /\ rd.by \in {0, l}
             /\ rd' = [rd EXCEPT !.st = "wait", !.by = l, !.need = Len(done), !.fresh = FALSE]
             /\ UNCHANGED <<tm, vote, log, role, votes, match, com, done, bad, nbad, saved, nold, gate, down, apps, cuts>>
Release ==
   /\ rd.st = "wait" /\ LET l == rd.by IN
      /\ role[l] = "l" /\ Quorum(rd.acks) /\ (rd.fresh \/ Bug = "round_before_read")
      /\ Bug = "read_before_own_entry" \/ (com[l] > 0 /\ log[l][com[l]].tm = tm[l])
      /\ rd' = [rd EXCEPT !.st = "done", !.got = IF Bug = "read_uncommitted" THEN Len(log[l]) ELSE com[l]]
   /\ UNCHANGED <<tm, vote, log, role, votes, match, com, done, bad, nbad, saved, nold, gate, down, apps, cuts>>

Next == \/ PowerCut \/ Release
        \/ \E n \in V : \/ Timeout(n) \/ Win(n) \/ Write(n) \/ Advance(n) \/ Damage(n) \/ Die(n) \/ Return(n) \/ Copied(n)
                        \/ OldDisk(n) \/ Admit(n) \/ ControlAdmits(n) \/ Round(n) \/ Ack(n) \/ Arrive(n)
                        \/ \E k \in V : Grant(n, k) \/ Copy(n, k)
Spec == Init /\ [][Next]_vars

(* ---- promises ---- *)
IsPrefix(a, b) == Len(a) <= Len(b) /\ SubSeq(b, 1, Len(a)) = a
Agreed(n) == role[n] = "l" /\ com[n] > 0 /\ log[n][com[n]].tm = tm[n]
NoLostEntry == \A n \in V : Agreed(n) => \/ IsPrefix(SubSeq(log[n], 1, com[n]), done) \/ IsPrefix(done, SubSeq(log[n], 1, com[n]))
Kept == \A n \in V : (Agreed(n) /\ \A k \in V : tm[k] <= tm[n]) => IsPrefix(done, log[n])
ReadCurrent == rd.st = "done" => rd.got >= rd.need
ReadStays == rd.st = "done" => rd.got <= Len(done)                      \* nobody sees a value that can vanish
CanBoot == ~(\A n \in V : gate[n] = "control")                           \* B14: everyone waits for a leader nobody can elect
Never_Repaired == ~(nbad > 0 /\ \A n \in V : bad[n] = 0 /\ Len(done) >= 2)
Never_OldRefused == ~(\E n \in V : gate[n] = "refused")
Never_ReadAcrossTerms == ~(rd.st = "done" /\ rd.need > 0 /\ tm[rd.by] > 1)
=============================================================================
